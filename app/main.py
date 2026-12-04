"""FastAPI application entrypoint and REST endpoints for FinAudit AI."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from app.agent.audit_agent import investigate
from app.agent.text_to_sql import run_natural_language_sql
from app.analytics.anomaly_detector import detect_anomalies
from app.analytics.benford import analyze_benford
from app.analytics.excel_export import build_audit_excel
from app.analytics.kpi_engine import compute_overview
from app.config import settings
from app.database import (
    SQLSandboxError,
    execute_readonly_sql,
    get_all_cases,
    get_department_budgets,
    ingest_budget_csv_bytes,
    ingest_csv_bytes,
    init_db,
    load_dataframe,
    upsert_case,
)
from app.rag.policy_retriever import (
    get_active_retriever,
    reset_active_policy,
    update_active_policy,
)
from app.sample_data import generate_sample_ledger
from app.schemas import (
    AgentInvestigateRequest,
    AgentInvestigateResponse,
    AnomalyFinding,
    BenfordAnalysisResponse,
    CaseUpdateRequest,
    CaseUpdateResponse,
    IngestResponse,
    NLSQLRequest,
    NLSQLResponse,
    OverviewAnalyticsResponse,
    PolicyCitation,
    PolicyUploadResponse,
    SQLQueryRequest,
    SQLQueryResponse,
    ThresholdSettingsPayload,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


def ensure_sample_data_seeded(db_path: Path | None = None) -> None:
    """Ensure sample CSV exists and SQLite ledger is populated if empty."""
    target_db = db_path or settings.db_path
    init_db(target_db)
    df = load_dataframe(target_db)
    if df.empty:
        if not settings.sample_csv_path.exists():
            generate_sample_ledger(settings.sample_csv_path)
        ingest_csv_bytes(settings.sample_csv_path.read_bytes(), db_path=target_db)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Seed sample corporate audit ledger on startup when database is empty."""
    ensure_sample_data_seeded()
    yield


app = FastAPI(
    title="FinAudit AI — Internal Audit & Financial Analytics Copilot",
    description="Data analytics, forensic anomaly detection, Policy RAG, Text-to-SQL, Case Workflow, and tool-calling Audit Agent API.",
    version="2.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard() -> FileResponse:
    """Serve the single-page FinAudit executive dashboard."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": "FinAudit AI"}


@app.post("/api/ingest", response_model=IngestResponse)
async def ingest_ledger(file: UploadFile = File(...)) -> IngestResponse:
    """Ingest a financial ledger CSV file and recompute audit anomalies."""
    raw = await file.read()
    try:
        df = ingest_csv_bytes(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid ledger CSV: {exc}") from exc

    anomalies = detect_anomalies(df, cases_map=get_all_cases())
    return IngestResponse(
        rows_ingested=len(df),
        total_spend=round(float(df["amount"].sum()), 2),
        date_range=(str(df["tx_date"].min()), str(df["tx_date"].max())),
        anomalies_detected=len(anomalies),
        message=f"Successfully ingested {len(df)} transactions and flagged {len(anomalies)} anomalies.",
    )


@app.post("/api/budget/ingest")
async def ingest_budgets(file: UploadFile = File(...)) -> dict[str, object]:
    """Upload department budgets CSV (columns: department, budget_amount)."""
    raw = await file.read()
    try:
        budgets = ingest_budget_csv_bytes(raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid budget CSV: {exc}") from exc
    return {"departments_configured": len(budgets), "budgets": budgets}


@app.post("/api/reset-sample", response_model=IngestResponse)
def reset_sample_ledger() -> IngestResponse:
    """Restore the built-in 355-row corporate audit sample dataset and default policy."""
    if not settings.sample_csv_path.exists():
        generate_sample_ledger(settings.sample_csv_path)
    df = ingest_csv_bytes(settings.sample_csv_path.read_bytes())
    reset_active_policy()
    anomalies = detect_anomalies(df, cases_map=get_all_cases())
    return IngestResponse(
        rows_ingested=len(df),
        total_spend=round(float(df["amount"].sum()), 2),
        date_range=(str(df["tx_date"].min()), str(df["tx_date"].max())),
        anomalies_detected=len(anomalies),
        message=f"Sample ledger restored ({len(df)} rows, {len(anomalies)} anomalies flagged).",
    )


@app.get("/api/analytics/overview", response_model=OverviewAnalyticsResponse)
def get_overview() -> OverviewAnalyticsResponse:
    """Return KPI summaries, budget variance, vendor concentration, and case metrics."""
    df = load_dataframe()
    cases = get_all_cases()
    findings = detect_anomalies(df, cases_map=cases)
    budgets = get_department_budgets()
    return compute_overview(df, findings=findings, budgets=budgets)


@app.get("/api/analytics/benford", response_model=BenfordAnalysisResponse)
def get_benford() -> BenfordAnalysisResponse:
    """Return Benford's Law first-digit conformity statistics across the ledger."""
    df = load_dataframe()
    return analyze_benford(df)


@app.get("/api/analytics/anomalies", response_model=list[AnomalyFinding])
def get_anomalies(
    severity: str | None = Query(default=None, description="Filter by HIGH, MEDIUM, or LOW"),
    department: str | None = Query(default=None),
    rule: str | None = Query(default=None),
    case_status: str | None = Query(default=None),
) -> list[AnomalyFinding]:
    """Return risk-scored forensic anomalies with case statuses and optional filters."""
    df = load_dataframe()
    findings = detect_anomalies(df, cases_map=get_all_cases())
    if severity:
        findings = [f for f in findings if f.severity == severity.upper()]
    if department:
        findings = [f for f in findings if f.department.lower() == department.lower()]
    if rule:
        findings = [f for f in findings if rule.upper() in f.triggered_rules]
    if case_status:
        findings = [f for f in findings if f.case_status == case_status.upper()]
    return findings


@app.patch("/api/cases/{tx_id}", response_model=CaseUpdateResponse)
def update_audit_case(tx_id: str, payload: CaseUpdateRequest) -> CaseUpdateResponse:
    """Persist auditor case decision (OPEN, UNDER_REVIEW, ESCALATED, RECOVERED, FALSE_POSITIVE)."""
    try:
        tid, status, note, updated_at = upsert_case(tx_id, payload.status, payload.auditor_note)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return CaseUpdateResponse(tx_id=tid, status=status, auditor_note=note, updated_at=updated_at)  # type: ignore[arg-type]


@app.get("/api/settings/thresholds", response_model=ThresholdSettingsPayload)
def get_thresholds() -> ThresholdSettingsPayload:
    """Return active VP approval limit and Z-score anomaly threshold."""
    return ThresholdSettingsPayload(
        approval_limit=settings.approval_limit,
        zscore_threshold=settings.zscore_threshold,
    )


@app.put("/api/settings/thresholds", response_model=ThresholdSettingsPayload)
def update_thresholds(payload: ThresholdSettingsPayload) -> ThresholdSettingsPayload:
    """Dynamically update approval limit and Z-score thresholds for live risk scoring."""
    settings.approval_limit = payload.approval_limit
    settings.zscore_threshold = payload.zscore_threshold
    return payload


@app.post("/api/policy/upload", response_model=PolicyUploadResponse)
async def upload_policy_document(file: UploadFile = File(...)) -> PolicyUploadResponse:
    """Upload a custom Corporate Audit Policy (.pdf, .md, or .txt) for Policy RAG."""
    raw = await file.read()
    filename = file.filename or "custom_policy.md"
    try:
        retriever = update_active_policy(filename, raw)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to index policy document: {exc}") from exc
    clauses = retriever.list_clauses()
    return PolicyUploadResponse(filename=filename, clauses_indexed=len(clauses), clauses=clauses)


@app.get("/api/policy/clauses", response_model=list[PolicyCitation])
def list_active_policy_clauses() -> list[PolicyCitation]:
    """List all currently indexed compliance policy clauses."""
    return get_active_retriever().list_clauses()


@app.post("/api/sql/query", response_model=SQLQueryResponse)
def run_sql_query(payload: SQLQueryRequest) -> SQLQueryResponse:
    """Execute a read-only sandboxed SQL SELECT query against the transactions ledger."""
    try:
        cols, rows, truncated = execute_readonly_sql(payload.sql)
        return SQLQueryResponse(columns=cols, rows=rows, row_count=len(rows), truncated=truncated)
    except SQLSandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"SQL query failed: {exc}") from exc


@app.post("/api/sql/nl-query", response_model=NLSQLResponse)
def run_nl_sql_query(payload: NLSQLRequest) -> NLSQLResponse:
    """Translate a natural-language audit question into safe read-only SQL with chart hints."""
    try:
        return run_natural_language_sql(payload.question)
    except SQLSandboxError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/agent/investigate", response_model=AgentInvestigateResponse)
def run_agent_investigation(payload: AgentInvestigateRequest) -> AgentInvestigateResponse:
    """Invoke the multi-step Audit Investigation Agent on a transaction ID or audit question."""
    try:
        return investigate(tx_id=payload.tx_id, question=payload.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/reports/export", response_class=PlainTextResponse)
def export_audit_report() -> PlainTextResponse:
    """Generate a downloadable Markdown Executive Internal Audit Report."""
    df = load_dataframe()
    cases = get_all_cases()
    findings = detect_anomalies(df, cases_map=cases)
    overview = compute_overview(df, findings, budgets=get_department_budgets())
    benford = analyze_benford(df)

    lines = [
        "# FinAudit AI — Executive Internal Audit & Risk Report",
        "",
        "## 1. Executive Summary",
        f"- **Total Ledger Transactions:** {overview.total_transactions}",
        f"- **Total Spend Analyzed:** INR {overview.total_spend:,.2f} (Budget: INR {overview.total_budget:,.2f})",
        f"- **Flagged Transactions:** {overview.flagged_transactions} ({overview.anomaly_rate_pct}%)",
        f"- **Total Exposure at Risk:** INR {overview.flagged_spend:,.2f}",
        f"- **Recovered Spend:** INR {overview.case_summary.recovered_spend:,.2f} | **False Positive Rate:** {overview.case_summary.false_positive_rate_pct}%",
        f"- **High-Severity Findings:** {overview.high_severity_count}",
        f"- **Benford's Law Conformity:** {benford.conformity_level} (MAD: {benford.mean_absolute_deviation}, Chi-Square: {benford.chi_square})",
        "",
        "## 2. Department Risk & Budget Variance",
        "| Department | Transactions | Actual Spend (INR) | Budget (INR) | Variance % | Flagged Exposure (INR) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for d in overview.department_kpis:
        lines.append(
            f"| {d.department} | {d.tx_count} | {d.total_spend:,.2f} | {d.budget_amount:,.2f} | {d.variance_pct:+.2f}% | {d.flagged_spend:,.2f} |"
        )

    lines.extend(["", "## 3. Top Flagged Audit Findings"])
    for f in findings[:15]:
        lines.append(
            f"- **[{f.severity} | Score {f.risk_score} | {f.case_status}] {f.tx_id}** — {f.vendor_name} ({f.department}) | "
            f"INR {f.amount:,.2f} on {f.tx_date} | Rules: `{', '.join(f.triggered_rules)}` | {f.explanation}"
        )

    content = "\n".join(lines) + "\n"
    return PlainTextResponse(
        content=content,
        headers={"Content-Disposition": 'attachment; filename="finaudit_executive_report.md"'},
    )


@app.get("/api/reports/export-xlsx")
def export_audit_excel() -> Response:
    """Generate a downloadable 4-sheet Excel (.xlsx) Executive Audit Pack."""
    df = load_dataframe()
    cases = get_all_cases()
    findings = detect_anomalies(df, cases_map=cases)
    overview = compute_overview(df, findings, budgets=get_department_budgets())
    benford = analyze_benford(df)
    xlsx_bytes = build_audit_excel(overview, findings, benford)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="finaudit_executive_pack.xlsx"'},
    )
