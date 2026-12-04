"""Deterministic sandboxed tools exposed to the AI Audit Investigation Agent."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.analytics.anomaly_detector import detect_anomalies
from app.analytics.benford import analyze_benford
from app.database import SQLSandboxError, execute_readonly_sql, load_dataframe
from app.rag.policy_retriever import get_active_retriever

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_ledger_sql",
            "description": "Execute a read-only SQLite SELECT query against the 'transactions' table (columns: tx_id, tx_date, posting_hour, department, category, vendor_id, vendor_name, approver_id, submitter_id, amount, currency, invoice_no, payment_method, description).",
            "parameters": {
                "type": "object",
                "properties": {"sql": {"type": "string", "description": "Valid read-only SELECT query."}},
                "required": ["sql"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_transaction_risk",
            "description": "Retrieve full ML/statistical/rule-based anomaly flags and Z-score for a specific transaction ID.",
            "parameters": {
                "type": "object",
                "properties": {"tx_id": {"type": "string", "description": "Transaction ID such as TX-1341."}},
                "required": ["tx_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_vendor_profile",
            "description": "Analyze spend history, transaction frequency, and anomaly rate for a vendor ID or partial vendor name.",
            "parameters": {
                "type": "object",
                "properties": {"vendor_query": {"type": "string", "description": "Vendor ID (e.g. VND-201) or vendor name."}},
                "required": ["vendor_query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_audit_policy",
            "description": "Search the Corporate Internal Audit & Expense Compliance Policy for relevant clauses and remediation rules.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "Compliance topic or triggered rule keywords."}},
                "required": ["query"],
            },
        },
    },
]


class AuditToolkit:
    """Stateful execution wrapper over deterministic SQL, ML, and Policy RAG tools."""

    def __init__(self, db_path: Path | None = None, policy_path: Path | None = None) -> None:
        self.db_path = db_path
        self.policy_path = policy_path

    @property
    def retriever(self):
        return get_active_retriever(policy_path=self.policy_path)

    def query_ledger_sql(self, sql: str) -> dict[str, Any]:
        """Run a sandboxed read-only SQL query and return bounded rows."""
        try:
            cols, rows, truncated = execute_readonly_sql(sql, db_path=self.db_path)
            return {"columns": cols, "rows": rows[:25], "row_count": len(rows), "truncated": truncated}
        except SQLSandboxError as exc:
            return {"error": str(exc)}
        except Exception as exc:
            return {"error": f"SQL execution error: {exc}"}

    def inspect_transaction_risk(self, tx_id: str) -> dict[str, Any]:
        """Inspect risk score, triggered rules, and peer baseline for one transaction."""
        df = load_dataframe(self.db_path)
        row_df = df[df["tx_id"] == tx_id]
        if row_df.empty:
            return {"error": f"Transaction {tx_id} not found."}

        record = row_df.iloc[0].to_dict()
        findings = {f.tx_id: f for f in detect_anomalies(df)}
        finding = findings.get(tx_id)
        dept_avg = float(df[df["department"] == record["department"]]["amount"].mean())

        return {
            "transaction": record,
            "department_avg_amount": round(dept_avg, 2),
            "anomaly": finding.model_dump() if finding else None,
        }

    def inspect_vendor_profile(self, vendor_query: str) -> dict[str, Any]:
        """Summarize vendor spend, approval patterns, and flagged transactions."""
        df = load_dataframe(self.db_path)
        mask = df["vendor_id"].str.contains(vendor_query, case=False, na=False) | df["vendor_name"].str.contains(
            vendor_query, case=False, na=False
        )
        v_df = df[mask]
        if v_df.empty:
            return {"error": f"No vendor matched '{vendor_query}'."}

        findings = [f for f in detect_anomalies(df) if f.tx_id in set(v_df["tx_id"])]
        total_ledger_spend = float(df["amount"].sum()) or 1.0
        v_spend = float(v_df["amount"].sum())
        return {
            "vendor_id": str(v_df.iloc[0]["vendor_id"]),
            "vendor_name": str(v_df.iloc[0]["vendor_name"]),
            "tx_count": len(v_df),
            "total_spend": round(v_spend, 2),
            "share_of_total_spend_pct": round(v_spend / total_ledger_spend * 100, 2),
            "flagged_tx_count": len(findings),
            "flagged_spend": round(sum(f.amount for f in findings), 2),
            "recent_transactions": v_df.tail(6)[["tx_id", "tx_date", "amount", "approver_id", "invoice_no"]].to_dict(
                orient="records"
            ),
        }

    def search_audit_policy(self, query: str) -> dict[str, Any]:
        """Return top policy citations matching the audit scenario."""
        citations = self.retriever.search(query, top_k=3)
        return {"citations": [c.model_dump() for c in citations]}

    def benford_summary(self) -> dict[str, Any]:
        """Return Benford conformity statistics for agent context."""
        df = load_dataframe(self.db_path)
        return analyze_benford(df).model_dump()

    def execute_tool(self, name: str, raw_args: str | dict[str, Any]) -> dict[str, Any]:
        """Dispatch a tool call by name with parsed arguments."""
        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
        dispatch = {
            "query_ledger_sql": lambda: self.query_ledger_sql(str(args.get("sql", ""))),
            "inspect_transaction_risk": lambda: self.inspect_transaction_risk(str(args.get("tx_id", ""))),
            "inspect_vendor_profile": lambda: self.inspect_vendor_profile(str(args.get("vendor_query", ""))),
            "search_audit_policy": lambda: self.search_audit_policy(str(args.get("query", ""))),
        }
        handler = dispatch.get(name)
        if not handler:
            return {"error": f"Unknown tool: {name}"}
        return handler()
