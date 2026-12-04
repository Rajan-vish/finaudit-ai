"""Pydantic v2 data contracts for FinAudit AI APIs, analytics, and agent traces."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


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
    """Spend and anomaly aggregation per department."""

    department: str
    total_spend: float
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
    """Vendor spend share for Pareto / concentration monitoring."""

    vendor_id: str
    vendor_name: str
    department: str
    total_spend: float
    tx_count: int
    share_pct: float


class OverviewAnalyticsResponse(BaseModel):
    """Executive overview payload for the FinAudit dashboard."""

    total_transactions: int
    total_spend: float
    flagged_transactions: int
    flagged_spend: float
    high_severity_count: int
    anomaly_rate_pct: float
    top_risk_department: str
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
    """Risk-scored transaction anomaly with explainable signals."""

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


class SQLQueryRequest(BaseModel):
    """Read-only SQL exploration request."""

    sql: str = Field(min_length=6, max_length=2000)


class SQLQueryResponse(BaseModel):
    """Sanitized SQL query result."""

    columns: list[str]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool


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
