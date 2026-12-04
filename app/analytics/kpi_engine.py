"""Departmental KPIs, monthly spend trends, and vendor concentration analytics."""

from __future__ import annotations

import pandas as pd

from app.analytics.anomaly_detector import detect_anomalies
from app.schemas import (
    AnomalyFinding,
    DepartmentKPI,
    MonthlyTrendPoint,
    OverviewAnalyticsResponse,
    VendorConcentrationItem,
)


def compute_overview(
    df: pd.DataFrame,
    findings: list[AnomalyFinding] | None = None,
) -> OverviewAnalyticsResponse:
    """Compute executive KPIs, monthly trends, and vendor concentration metrics."""
    if df.empty:
        return OverviewAnalyticsResponse(
            total_transactions=0,
            total_spend=0.0,
            flagged_transactions=0,
            flagged_spend=0.0,
            high_severity_count=0,
            anomaly_rate_pct=0.0,
            top_risk_department="N/A",
            department_kpis=[],
            monthly_trends=[],
            top_vendors=[],
        )

    anomalies = findings if findings is not None else detect_anomalies(df)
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

    # Department KPIs
    dept_kpis: list[DepartmentKPI] = []
    for dept, grp in work.groupby("department"):
        d_spend = float(grp["amount"].sum())
        d_count = len(grp)
        d_flagged_grp = grp[grp["is_flagged"]]
        d_flagged_count = len(d_flagged_grp)
        d_flagged_spend = float(d_flagged_grp["amount"].sum())
        dept_kpis.append(
            DepartmentKPI(
                department=str(dept),
                total_spend=round(d_spend, 2),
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

    # Top vendors by total spend share
    vendor_items: list[VendorConcentrationItem] = []
    for (vid, vname, dept), grp in work.groupby(["vendor_id", "vendor_name", "department"]):
        v_spend = float(grp["amount"].sum())
        vendor_items.append(
            VendorConcentrationItem(
                vendor_id=str(vid),
                vendor_name=str(vname),
                department=str(dept),
                total_spend=round(v_spend, 2),
                tx_count=len(grp),
                share_pct=round((v_spend / total_spend * 100) if total_spend else 0.0, 2),
            )
        )
    vendor_items.sort(key=lambda v: -v.total_spend)

    top_risk_dept = dept_kpis[0].department if dept_kpis else "N/A"
    return OverviewAnalyticsResponse(
        total_transactions=total_tx,
        total_spend=round(total_spend, 2),
        flagged_transactions=flagged_count,
        flagged_spend=round(flagged_spend, 2),
        high_severity_count=high_sev,
        anomaly_rate_pct=round((flagged_count / total_tx * 100) if total_tx else 0.0, 2),
        top_risk_department=top_risk_dept,
        department_kpis=dept_kpis,
        monthly_trends=monthly_trends,
        top_vendors=vendor_items[:8],
    )
