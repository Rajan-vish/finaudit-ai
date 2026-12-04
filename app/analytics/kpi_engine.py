"""Departmental KPIs, budget variance, vendor concentration, and case metrics."""

from __future__ import annotations

import pandas as pd

from app.analytics.anomaly_detector import detect_anomalies
from app.database import DEFAULT_DEPARTMENT_BUDGETS
from app.schemas import (
    AnomalyFinding,
    CaseMetricsSummary,
    DepartmentKPI,
    MonthlyTrendPoint,
    OverviewAnalyticsResponse,
    VendorConcentrationItem,
)


def compute_overview(
    df: pd.DataFrame,
    findings: list[AnomalyFinding] | None = None,
    budgets: dict[str, float] | None = None,
) -> OverviewAnalyticsResponse:
    """Compute executive KPIs, budget variance, monthly trends, and vendor concentration."""
    if df.empty:
        return OverviewAnalyticsResponse(
            total_transactions=0,
            total_spend=0.0,
            total_budget=0.0,
            flagged_transactions=0,
            flagged_spend=0.0,
            high_severity_count=0,
            anomaly_rate_pct=0.0,
            top_risk_department="N/A",
            case_summary=CaseMetricsSummary(),
            department_kpis=[],
            monthly_trends=[],
            top_vendors=[],
        )

    anomalies = findings if findings is not None else detect_anomalies(df)
    budget_map = budgets or DEFAULT_DEPARTMENT_BUDGETS
    flagged_ids = {f.tx_id for f in anomalies}
    work = df.copy()
    work["is_flagged"] = work["tx_id"].isin(flagged_ids)
    work["month"] = work["tx_date"].astype(str).str.slice(0, 7)

    total_spend = float(work["amount"].sum())
    total_tx = len(work)
    flagged_df = work[work["is_flagged"]]
    flagged_spend = float(flagged_df["amount"].sum())
    flagged_count = len(flagged_df)
    high_sev = sum(1 for f in anomalies if f.severity == "HIGH")

    # Department KPIs + Budget Variance
    dept_spend_map: dict[str, float] = {}
    dept_kpis: list[DepartmentKPI] = []
    total_budget = 0.0
    for dept, grp in work.groupby("department"):
        dept_name = str(dept)
        d_spend = float(grp["amount"].sum())
        dept_spend_map[dept_name] = d_spend
        d_count = len(grp)
        d_flagged_grp = grp[grp["is_flagged"]]
        d_flagged_count = len(d_flagged_grp)
        d_flagged_spend = float(d_flagged_grp["amount"].sum())
        d_budget = float(budget_map.get(dept_name, round(d_spend * 0.95, 2)))
        total_budget += d_budget
        variance_amt = d_spend - d_budget
        variance_pct = (variance_amt / d_budget * 100) if d_budget else 0.0

        dept_kpis.append(
            DepartmentKPI(
                department=dept_name,
                total_spend=round(d_spend, 2),
                budget_amount=round(d_budget, 2),
                variance_amount=round(variance_amt, 2),
                variance_pct=round(variance_pct, 2),
                tx_count=d_count,
                avg_ticket=round(d_spend / d_count, 2),
                flagged_count=d_flagged_count,
                flagged_spend=round(d_flagged_spend, 2),
                risk_rate_pct=round((d_flagged_spend / d_spend * 100) if d_spend else 0.0, 2),
            )
        )
    dept_kpis.sort(key=lambda d: (-d.flagged_spend, -d.total_spend))

    # Monthly trends
    monthly_trends: list[MonthlyTrendPoint] = []
    for month, grp in work.groupby("month"):
        monthly_trends.append(
            MonthlyTrendPoint(
                month=str(month),
                total_spend=round(float(grp["amount"].sum()), 2),
                tx_count=len(grp),
                flagged_count=int(grp["is_flagged"].sum()),
            )
        )
    monthly_trends.sort(key=lambda m: m.month)

    # Vendor concentration (global share + Clause 2.2 departmental share >25%)
    vendor_items: list[VendorConcentrationItem] = []
    for (vid, vname, dept), grp in work.groupby(["vendor_id", "vendor_name", "department"]):
        dept_name = str(dept)
        v_spend = float(grp["amount"].sum())
        d_total = dept_spend_map.get(dept_name, 0.0) or 1.0
        dept_share = round(v_spend / d_total * 100, 2)
        vendor_items.append(
            VendorConcentrationItem(
                vendor_id=str(vid),
                vendor_name=str(vname),
                department=dept_name,
                total_spend=round(v_spend, 2),
                tx_count=len(grp),
                share_pct=round((v_spend / total_spend * 100) if total_spend else 0.0, 2),
                dept_share_pct=dept_share,
                exceeds_concentration_limit=dept_share > 25.0,
            )
        )
    vendor_items.sort(key=lambda v: (-v.dept_share_pct, -v.total_spend))

    # Auditor case summary
    open_c = sum(1 for f in anomalies if f.case_status == "OPEN")
    review_c = sum(1 for f in anomalies if f.case_status == "UNDER_REVIEW")
    esc_c = sum(1 for f in anomalies if f.case_status == "ESCALATED")
    rec_items = [f for f in anomalies if f.case_status == "RECOVERED"]
    fp_c = sum(1 for f in anomalies if f.case_status == "FALSE_POSITIVE")
    reviewed_total = len(anomalies) - open_c
    fp_rate = round((fp_c / reviewed_total * 100) if reviewed_total else 0.0, 2)

    case_summary = CaseMetricsSummary(
        open_count=open_c,
        under_review_count=review_c,
        escalated_count=esc_c,
        recovered_count=len(rec_items),
        recovered_spend=round(sum(f.amount for f in rec_items), 2),
        false_positive_count=fp_c,
        false_positive_rate_pct=fp_rate,
    )

    top_risk_dept = dept_kpis[0].department if dept_kpis else "N/A"
    return OverviewAnalyticsResponse(
        total_transactions=total_tx,
        total_spend=round(total_spend, 2),
        total_budget=round(total_budget, 2),
        flagged_transactions=flagged_count,
        flagged_spend=round(flagged_spend, 2),
        high_severity_count=high_sev,
        anomaly_rate_pct=round((flagged_count / total_tx * 100) if total_tx else 0.0, 2),
        top_risk_department=top_risk_dept,
        case_summary=case_summary,
        department_kpis=dept_kpis,
        monthly_trends=monthly_trends,
        top_vendors=vendor_items[:8],
    )
