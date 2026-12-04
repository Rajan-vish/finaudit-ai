"""Pydantic v2 data contracts for FinAudit AI APIs, analytics, and agent traces."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

CaseStatus = Literal["OPEN", "UNDER_REVIEW", "ESCALATED", "RECOVERED", "FALSE_POSITIVE"]


class TransactionRecord(BaseModel):
    """Normalized financial ledger record."""

    tx_id: str
    tx_date: str
    posting_hour: int = Field(ge=0, le=23)
    department: str
    category: str
    vendor_id: str
    vendor_name: str
    approver_id: str
    submitter_id: str
    amount: float = Field(gt=0)
    currency: str = "INR"
    invoice_no: str
    payment_method: str
    description: str


class IngestResponse(BaseModel):
    """Result returned after ingesting a financial ledger CSV."""

    rows_ingested: int
    total_spend: float
    date_range: tuple[str, str]
    anomalies_detected: int
    message: str


class DepartmentKPI(BaseModel):
    """Spend, budget variance, and anomaly aggregation per department."""

    department: str
    total_spend: float
    budget_amount: float = 0.0
    variance_amount: float = 0.0
    variance_pct: float = 0.0
    tx_count: int
    avg_ticket: float
    flagged_count: int
    flagged_spend: float
    risk_rate_pct: float


class MonthlyTrendPoint(BaseModel):
    """Monthly spend and anomaly trend point."""

    month: str
    total_spend: float
    tx_count: int
    flagged_count: int


class VendorConcentrationItem(BaseModel):
    """Vendor spend share for Pareto / Clause 2.2 concentration monitoring."""

    vendor_id: str
    vendor_name: str
    department: str
    total_spend: float
    tx_count: int
    share_pct: float
    dept_share_pct: float = 0.0
    exceeds_concentration_limit: bool = False


class CaseMetricsSummary(BaseModel):
    """Auditor workflow summary metrics."""

    open_count: int = 0
    under_review_count: int = 0
    escalated_count: int = 0
    recovered_count: int = 0
    recovered_spend: float = 0.0
    false_positive_count: int = 0
    false_positive_rate_pct: float = 0.0


class OverviewAnalyticsResponse(BaseModel):
    """Executive overview payload for the FinAudit dashboard."""

    total_transactions: int
    total_spend: float
    total_budget: float = 0.0
    flagged_transactions: int
    flagged_spend: float
    high_severity_count: int
    anomaly_rate_pct: float
    top_risk_department: str
    case_summary: CaseMetricsSummary = Field(default_factory=CaseMetricsSummary)
    department_kpis: list[DepartmentKPI]
    monthly_trends: list[MonthlyTrendPoint]
    top_vendors: list[VendorConcentrationItem]


class BenfordDigitStat(BaseModel):
    """Expected vs. actual Benford's Law frequency for leading digit 1..9."""

    digit: int
    actual_count: int
    actual_pct: float
    expected_pct: float
    deviation_pct: float


class BenfordAnalysisResponse(BaseModel):
    """Complete Benford's Law conformity test output."""

    sample_size: int
    chi_square: float
    mean_absolute_deviation: float
    conformity_level: Literal["Close Conformity", "Acceptable Conformity", "Marginal Conformity", "Nonconformity"]
    flagged_digits: list[int]
    digits: list[BenfordDigitStat]


class AnomalyFinding(BaseModel):
    """Risk-scored transaction anomaly with explainable signals and case status."""

    tx_id: str
    tx_date: str
    posting_hour: int
    department: str
    category: str
    vendor_id: str
    vendor_name: str
    approver_id: str
    submitter_id: str
    amount: float
    invoice_no: str
    description: str
    risk_score: int = Field(ge=0, le=100)
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    z_score: float
    iso_forest_anomaly: bool
    triggered_rules: list[str]
    explanation: str
    case_status: CaseStatus = "OPEN"
    auditor_note: str = ""


class CaseUpdateRequest(BaseModel):
    """Auditor workflow update for a flagged transaction."""

    status: CaseStatus
    auditor_note: str = Field(default="", max_length=500)


class CaseUpdateResponse(BaseModel):
    """Persisted audit case record."""

    tx_id: str
    status: CaseStatus
    auditor_note: str
    updated_at: str


class ThresholdSettingsPayload(BaseModel):
    """Live audit control thresholds."""

    approval_limit: float = Field(gt=0)
    zscore_threshold: float = Field(ge=1.0, le=10.0)


class SQLQueryRequest(BaseModel):
    """Read-only SQL exploration request."""

    sql: str = Field(min_length=6, max_length=2000)


class SQLQueryResponse(BaseModel):
    """Sanitized SQL query result."""

    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool


class NLSQLRequest(BaseModel):
    """Natural-language question translated into safe read-only SQL."""

    question: str = Field(min_length=4, max_length=500)


class ChartHint(BaseModel):
    """Suggested label/value columns for auto-rendering a bar chart."""

    label_col: str
    value_col: str


class NLSQLResponse(BaseModel):
    """Text-to-SQL result with generated SQL, rows, and optional chart metadata."""

    question: str
    generated_sql: str
    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool
    engine_mode: Literal["llm_text_to_sql", "deterministic_sql_templates"]
    chart_hint: ChartHint | None = None


class AgentToolStep(BaseModel):
    """Single logged step in the AI Audit Agent's tool-calling trace."""

    step: int
    tool_name: str
    tool_input: dict[str, Any]
    observation_summary: str


class PolicyCitation(BaseModel):
    """Retrieved clause from corporate Internal Audit policy."""

    clause_id: str
    title: str
    relevance_score: float
    excerpt: str


class PolicyUploadResponse(BaseModel):
    """Result after loading a custom audit policy document."""

    filename: str
    clauses_indexed: int
    clauses: list[PolicyCitation]


class AuditMemo(BaseModel):
    """Structured executive audit finding produced by the AI Audit Agent."""

    finding_title: str
    severity: Literal["HIGH", "MEDIUM", "LOW"]
    financial_exposure: float
    executive_summary: str
    evidence_points: list[str]
    violated_policies: list[PolicyCitation]
    recommended_actions: list[str]
    engine_mode: Literal["llm_tool_calling", "deterministic_agent_playbook"]


class AgentInvestigateRequest(BaseModel):
    """Request to run the Audit Investigation Agent on a transaction or freeform audit question."""

    tx_id: str | None = None
    question: str | None = None


class AgentInvestigateResponse(BaseModel):
    """Full response from the Audit Investigation Agent including traceable tool steps."""

    query: str
    memo: AuditMemo
    trace: list[AgentToolStep]
