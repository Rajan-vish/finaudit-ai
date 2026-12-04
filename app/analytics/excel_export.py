"""Multi-sheet Excel (.xlsx) Executive Audit Pack generator."""

from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.schemas import AnomalyFinding, BenfordAnalysisResponse, OverviewAnalyticsResponse

HEADER_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
HEADER_FONT = Font(color="FFFFFF", bold=True)


def _style_header(ws) -> None:
    """Apply executive dark-slate header styling and freeze top row."""
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
    ws.freeze_panes = "A2"


def _autofit_columns(ws) -> None:
    """Fit column widths gracefully based on cell lengths."""
    for col in ws.columns:
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 48)


def build_audit_excel(
    overview: OverviewAnalyticsResponse,
    findings: list[AnomalyFinding],
    benford: BenfordAnalysisResponse,
) -> bytes:
    """Generate a 4-sheet Executive Audit Report workbook in memory."""
    wb = Workbook()

    # Sheet 1: Executive Summary & Departmental Budget Variance
    ws1 = wb.active
    ws1.title = "Executive Summary"
    ws1.append(["FinAudit AI — Executive Audit Summary", "Value"])
    _style_header(ws1)
    summary_rows = [
        ("Total Transactions", overview.total_transactions),
        ("Total Spend (INR)", overview.total_spend),
        ("Total Department Budget (INR)", overview.total_budget),
        ("Flagged Transactions", overview.flagged_transactions),
        ("Exposure at Risk (INR)", overview.flagged_spend),
        ("High-Severity Findings", overview.high_severity_count),
        ("Recovered Spend (INR)", overview.case_summary.recovered_spend),
        ("False Positive Rate (%)", overview.case_summary.false_positive_rate_pct),
        ("Benford Conformity", benford.conformity_level),
        ("Benford MAD / Chi-Square", f"{benford.mean_absolute_deviation} / {benford.chi_square}"),
    ]
    for label, val in summary_rows:
        ws1.append([label, val])

    ws1.append([])
    ws1.append(["Department", "Transactions", "Actual Spend (INR)", "Budget (INR)", "Variance (INR)", "Variance %", "Flagged Exposure (INR)"])
    for cell in ws1[ws1.max_row]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
    for d in overview.department_kpis:
        ws1.append([d.department, d.tx_count, d.total_spend, d.budget_amount, d.variance_amount, d.variance_pct, d.flagged_spend])
    _autofit_columns(ws1)

    # Sheet 2: Flagged Anomalies & Case Status
    ws2 = wb.create_sheet("Flagged Anomalies")
    ws2.append(
        [
            "TX ID",
            "Date",
            "Hour",
            "Department",
            "Vendor",
            "Amount (INR)",
            "Risk Score",
            "Severity",
            "Case Status",
            "Auditor Note",
            "Z-Score",
            "Triggered Rules",
            "Explanation",
        ]
    )
    _style_header(ws2)
    for f in findings:
        ws2.append(
            [
                f.tx_id,
                f.tx_date,
                f.posting_hour,
                f.department,
                f.vendor_name,
                f.amount,
                f.risk_score,
                f.severity,
                f.case_status,
                f.auditor_note,
                f.z_score,
                ", ".join(f.triggered_rules),
                f.explanation,
            ]
        )
    _autofit_columns(ws2)

    # Sheet 3: Benford Analysis
    ws3 = wb.create_sheet("Benford Analysis")
    ws3.append(["Leading Digit", "Actual Count", "Actual %", "Expected %", "Deviation %"])
    _style_header(ws3)
    for b in benford.digits:
        ws3.append([b.digit, b.actual_count, b.actual_pct, b.expected_pct, b.deviation_pct])
    _autofit_columns(ws3)

    # Sheet 4: Vendor Concentration (Clause 2.2)
    ws4 = wb.create_sheet("Vendor Concentration")
    ws4.append(["Vendor ID", "Vendor Name", "Department", "Transactions", "Total Spend (INR)", "Global Share %", "Dept Share %", "Exceeds 25% Limit"])
    _style_header(ws4)
    for v in overview.top_vendors:
        ws4.append(
            [
                v.vendor_id,
                v.vendor_name,
                v.department,
                v.tx_count,
                v.total_spend,
                v.share_pct,
                v.dept_share_pct,
                "YES" if v.exceeds_concentration_limit else "NO",
            ]
        )
    _autofit_columns(ws4)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
