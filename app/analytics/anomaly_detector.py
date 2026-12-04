"""Multi-signal forensic anomaly detector combining ML, statistics, and audit controls."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from app.config import settings
from app.schemas import AnomalyFinding


def _detect_split_invoices(df: pd.DataFrame, approval_limit: float) -> set[str]:
    """Flag transactions structured into multiple near-threshold invoices within 7 days."""
    low_band = 0.85 * approval_limit
    candidates = df[(df["amount"] >= low_band) & (df["amount"] < approval_limit)].copy()
    if candidates.empty:
        return set()

    flagged: set[str] = set()
    candidates["_dt"] = pd.to_datetime(candidates["tx_date"])
    for _, group in candidates.groupby("vendor_id"):
        if len(group) < 2:
            continue
        group_sorted = group.sort_values("_dt")
        dates = group_sorted["_dt"].tolist()
        amounts = group_sorted["amount"].tolist()
        tx_ids = group_sorted["tx_id"].tolist()
        for i in range(len(group_sorted)):
            window_ids = [tx_ids[j] for j in range(len(group_sorted)) if abs((dates[j] - dates[i]).days) <= 7]
            window_sum = sum(amounts[j] for j in range(len(group_sorted)) if abs((dates[j] - dates[i]).days) <= 7)
            if len(window_ids) >= 2 and window_sum > approval_limit:
                flagged.update(window_ids)
    return flagged


def _detect_duplicates(df: pd.DataFrame) -> set[str]:
    """Flag identical vendor + amount + category postings within a 5-day rolling window."""
    if df.empty:
        return set()
    flagged: set[str] = set()
    work = df.copy()
    work["_dt"] = pd.to_datetime(work["tx_date"])
    for _, group in work.groupby(["vendor_id", "amount", "category"]):
        if len(group) < 2:
            continue
        group_sorted = group.sort_values("_dt")
        dates = group_sorted["_dt"].tolist()
        tx_ids = group_sorted["tx_id"].tolist()
        for i in range(len(group_sorted) - 1):
            if (dates[i + 1] - dates[i]).days <= 5:
                flagged.add(tx_ids[i])
                flagged.add(tx_ids[i + 1])
    return flagged


def detect_anomalies(
    df: pd.DataFrame,
    approval_limit: float | None = None,
    zscore_threshold: float | None = None,
    cases_map: dict[str, tuple[str, str, str]] | None = None,
) -> list[AnomalyFinding]:
    """Run all forensic, statistical, and ML checks and return risk-sorted AnomalyFindings."""
    if df.empty:
        return []

    eff_limit = approval_limit if approval_limit is not None else settings.approval_limit
    eff_z = zscore_threshold if zscore_threshold is not None else settings.zscore_threshold
    cases = cases_map or {}

    work = df.copy()
    work["_dt"] = pd.to_datetime(work["tx_date"])
    work["is_weekend"] = (work["_dt"].dt.weekday >= 5).astype(int)

    # Department-level Z-score
    dept_stats = work.groupby("department")["amount"].agg(["mean", "std"]).rename(
        columns={"mean": "dept_mean", "std": "dept_std"}
    )
    work = work.merge(dept_stats, on="department", how="left")
    work["dept_std"] = work["dept_std"].fillna(0.0)
    work["z_score"] = np.where(
        work["dept_std"] > 0,
        (work["amount"] - work["dept_mean"]) / work["dept_std"],
        0.0,
    )

    # Isolation Forest unsupervised outlier model
    vendor_counts = work["vendor_id"].value_counts()
    work["vendor_freq"] = work["vendor_id"].map(vendor_counts).astype(float)
    work["dept_ratio"] = work["amount"] / np.maximum(work["dept_mean"], 1.0)
    features = np.column_stack(
        [
            np.log1p(work["amount"].values),
            work["posting_hour"].values,
            work["is_weekend"].values,
            work["vendor_freq"].values,
            work["dept_ratio"].values,
        ]
    )
    if len(work) >= 12:
        iso = IsolationForest(contamination=0.05, random_state=42)
        iso_preds = iso.fit_predict(features)
        work["iso_anomaly"] = iso_preds == -1
    else:
        work["iso_anomaly"] = False

    split_ids = _detect_split_invoices(work, eff_limit)
    dup_ids = _detect_duplicates(work)

    findings: list[AnomalyFinding] = []
    for row in work.itertuples(index=False):
        rules: list[str] = []
        score = 0
        reasons: list[str] = []

        if row.tx_id in split_ids:
            rules.append("SPLIT_INVOICE_BYPASS")
            score += 45
            reasons.append(f"Structured just below INR {eff_limit:,.0f} VP approval limit within 7-day window")

        if row.tx_id in dup_ids:
            rules.append("DUPLICATE_INVOICE")
            score += 40
            reasons.append("Identical vendor, category, and amount billed within 5 days")

        if row.approver_id == row.submitter_id:
            rules.append("SELF_APPROVAL_BREACH")
            score += 35
            reasons.append(f"Self-approved by submitter ({row.submitter_id})")

        is_off_hours = row.is_weekend == 1 or row.posting_hour < 8 or row.posting_hour >= 20
        if is_off_hours and row.amount >= 50000:
            rules.append("OFF_HOURS_WEEKEND_POSTING")
            score += 28
            day_tag = "weekend" if row.is_weekend == 1 else f"{row.posting_hour:02d}:00 off-hours"
            reasons.append(f"High-value posting during {day_tag}")

        if row.z_score >= eff_z:
            rules.append("STATISTICAL_OUTLIER_ZSCORE")
            score += 32
            reasons.append(f"Department Z-score {row.z_score:.2f} exceeds {eff_z:.2f} threshold")

        if bool(row.iso_anomaly):
            rules.append("ML_ISOLATION_FOREST")
            score += 25
            reasons.append("Flagged by multivariate Isolation Forest outlier model")

        if row.amount > eff_limit:
            rules.append("EXCEEDS_VP_THRESHOLD")
            score += 15
            reasons.append(f"Amount exceeds INR {eff_limit:,.0f} VP Finance threshold")

        if not rules:
            continue

        risk_score = min(100, score)
        severity = "HIGH" if risk_score >= 70 else ("MEDIUM" if risk_score >= 40 else "LOW")
        case_status, auditor_note, _ = cases.get(row.tx_id, ("OPEN", "", ""))

        findings.append(
            AnomalyFinding(
                tx_id=row.tx_id,
                tx_date=row.tx_date,
                posting_hour=int(row.posting_hour),
                department=row.department,
                category=row.category,
                vendor_id=row.vendor_id,
                vendor_name=row.vendor_name,
                approver_id=row.approver_id,
                submitter_id=row.submitter_id,
                amount=round(float(row.amount), 2),
                invoice_no=row.invoice_no,
                description=row.description,
                risk_score=risk_score,
                severity=severity,  # type: ignore[arg-type]
                z_score=round(float(row.z_score), 2),
                iso_forest_anomaly=bool(row.iso_anomaly),
                triggered_rules=rules,
                explanation="; ".join(reasons),
                case_status=case_status,  # type: ignore[arg-type]
                auditor_note=auditor_note,
            )
        )

    findings.sort(key=lambda f: (-f.risk_score, -f.amount, f.tx_date))
    return findings
