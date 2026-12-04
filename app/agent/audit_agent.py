"""Multi-step tool-calling Audit Investigation Agent with deterministic fallback."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openai import OpenAI

from app.agent.tools import TOOL_SCHEMAS, AuditToolkit
from app.analytics.anomaly_detector import detect_anomalies
from app.config import settings
from app.database import load_dataframe
from app.schemas import (
    AgentInvestigateResponse,
    AgentToolStep,
    AuditMemo,
    PolicyCitation,
)

RULE_TO_POLICY_QUERY = {
    "SPLIT_INVOICE_BYPASS": "split invoicing structuring approval threshold 400000",
    "DUPLICATE_INVOICE": "duplicate invoice payment prevention 5 day window",
    "SELF_APPROVAL_BREACH": "self approval prohibition segregation of duties",
    "OFF_HOURS_WEEKEND_POSTING": "weekend off hours ledger postings secondary review",
    "STATISTICAL_OUTLIER_ZSCORE": "outlier statistical testing isolation forest benford",
    "ML_ISOLATION_FOREST": "multivariate anomaly scoring isolation forest escalation",
    "EXCEEDS_VP_THRESHOLD": "VP finance pre approval threshold 400000",
}

RULE_TO_ACTION = {
    "SPLIT_INVOICE_BYPASS": "Freeze pending disbursements to vendor and require retroactive VP Finance sign-off.",
    "DUPLICATE_INVOICE": "Issue AP debit memo and initiate duplicate payment recovery with vendor.",
    "SELF_APPROVAL_BREACH": "Revoke self-approval permissions and route batch to independent Finance Controller.",
    "OFF_HOURS_WEEKEND_POSTING": "Verify treasury audit log and obtain secondary manager sign-off.",
    "STATISTICAL_OUTLIER_ZSCORE": "Inspect supporting Purchase Order and contract SOW for budget variance.",
    "ML_ISOLATION_FOREST": "Include transaction in priority forensic sampling under Clause 4.1.",
    "EXCEEDS_VP_THRESHOLD": "Confirm VP Finance & Internal Audit pre-approval documentation on file.",
}


def _build_llm_client() -> tuple[OpenAI, str] | None:
    """Return an OpenAI-compatible client if OPENAI_API_KEY or GEMINI_API_KEY is set."""
    if settings.openai_api_key:
        return OpenAI(api_key=settings.openai_api_key), settings.openai_model
    if settings.gemini_api_key:
        return (
            OpenAI(
                api_key=settings.gemini_api_key,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            ),
            settings.gemini_model,
        )
    return None


def _run_llm_investigation(
    toolkit: AuditToolkit,
    user_query: str,
) -> tuple[AuditMemo, list[AgentToolStep]] | None:
    """Execute real LLM tool-calling loop and parse into a validated AuditMemo."""
    client_info = _build_llm_client()
    if not client_info:
        return None
    client, model_name = client_info

    system_prompt = (
        "You are FinAudit AI, a senior Internal Audit & Financial Risk Agent. "
        "Always call tools to inspect real ledger SQL data, vendor risk, and corporate audit policy "
        "before writing findings. Never invent figures not returned by tools. "
        "After gathering evidence, return ONLY valid JSON matching keys: "
        "finding_title, severity (HIGH|MEDIUM|LOW), financial_exposure (float), "
        "executive_summary (str), evidence_points (list[str]), "
        "violated_policies (list[{clause_id, title, relevance_score, excerpt}]), "
        "recommended_actions (list[str])."
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_query},
    ]
    trace: list[AgentToolStep] = []

    try:
        for _ in range(5):
            resp = client.chat.completions.create(
                model=model_name,
                messages=messages,
                tools=TOOL_SCHEMAS,
                temperature=0.1,
            )
            msg = resp.choices[0].message
            if msg.tool_calls:
                messages.append(
                    {
                        "role": "assistant",
                        "content": msg.content or "",
                        "tool_calls": [tc.model_dump() for tc in msg.tool_calls],
                    }
                )
                for tc in msg.tool_calls:
                    args = json.loads(tc.function.arguments or "{}")
                    result = toolkit.execute_tool(tc.function.name, args)
                    trace.append(
                        AgentToolStep(
                            step=len(trace) + 1,
                            tool_name=tc.function.name,
                            tool_input=args,
                            observation_summary=json.dumps(result)[:240],
                        )
                    )
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "content": json.dumps(result),
                        }
                    )
                continue

            raw_text = (msg.content or "").strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").removeprefix("json").strip()
            parsed = json.loads(raw_text)
            parsed["engine_mode"] = "llm_tool_calling"
            return AuditMemo(**parsed), trace
    except Exception:
        return None
    return None


def _investigate_transaction_playbook(toolkit: AuditToolkit, tx_id: str) -> tuple[AuditMemo, list[AgentToolStep]]:
    """Deterministic multi-tool audit playbook for investigating a flagged transaction."""
    trace: list[AgentToolStep] = []

    tx_data = toolkit.inspect_transaction_risk(tx_id)
    if "error" in tx_data:
        raise ValueError(tx_data["error"])

    tx = tx_data["transaction"]
    anomaly = tx_data.get("anomaly") or {}
    rules = anomaly.get("triggered_rules", [])
    trace.append(
        AgentToolStep(
            step=1,
            tool_name="inspect_transaction_risk",
            tool_input={"tx_id": tx_id},
            observation_summary=(
                f"Risk Score {anomaly.get('risk_score', 0)}/100 ({anomaly.get('severity', 'LOW')}); "
                f"Amount INR {tx['amount']:,.2f} vs dept avg INR {tx_data['department_avg_amount']:,.2f}"
            ),
        )
    )

    vendor_data = toolkit.inspect_vendor_profile(tx["vendor_id"])
    trace.append(
        AgentToolStep(
            step=2,
            tool_name="inspect_vendor_profile",
            tool_input={"vendor_query": tx["vendor_id"]},
            observation_summary=(
                f"{vendor_data['vendor_name']}: {vendor_data['tx_count']} txns totaling "
                f"INR {vendor_data['total_spend']:,.2f} ({vendor_data['flagged_tx_count']} flagged)"
            ),
        )
    )

    sql = (
        f"SELECT tx_id, tx_date, amount, approver_id, invoice_no "
        f"FROM transactions WHERE vendor_id = '{tx['vendor_id']}' ORDER BY tx_date DESC LIMIT 5"
    )
    sql_res = toolkit.query_ledger_sql(sql)
    trace.append(
        AgentToolStep(
            step=3,
            tool_name="query_ledger_sql",
            tool_input={"sql": sql},
            observation_summary=f"Retrieved {sql_res.get('row_count', 0)} recent ledger rows for vendor reconciliation.",
        )
    )

    policy_query = " ".join(RULE_TO_POLICY_QUERY.get(r, r) for r in rules) or tx["description"]
    policy_res = toolkit.search_audit_policy(policy_query)
    citations = [PolicyCitation(**c) for c in policy_res.get("citations", [])]
    trace.append(
        AgentToolStep(
            step=4,
            tool_name="search_audit_policy",
            tool_input={"query": policy_query[:120]},
            observation_summary=f"Matched {len(citations)} policy clauses ({', '.join(c.clause_id for c in citations)}).",
        )
    )

    severity = anomaly.get("severity", "LOW")
    exposure = float(vendor_data.get("flagged_spend") or tx["amount"])
    evidence = [
        f"Transaction {tx_id} ({tx['invoice_no']}) posted on {tx['tx_date']} at {tx['posting_hour']:02d}:00 for INR {tx['amount']:,.2f} in {tx['department']}.",
        f"Department average ticket is INR {tx_data['department_avg_amount']:,.2f} (Z-score: {anomaly.get('z_score', 0.0):.2f}).",
        f"Vendor {vendor_data['vendor_name']} has {vendor_data['flagged_tx_count']} flagged transactions totaling INR {vendor_data['flagged_spend']:,.2f} ({vendor_data['share_of_total_spend_pct']}% of total ledger spend).",
    ]
    if anomaly.get("explanation"):
        evidence.append(f"Detected control signals: {anomaly['explanation']}.")

    actions = [RULE_TO_ACTION[r] for r in rules if r in RULE_TO_ACTION]
    if not actions:
        actions = ["Retain transaction in standard periodic audit sampling log."]

    summary = (
        f"Audit investigation of {tx_id} ({tx['vendor_name']}) identified a {severity}-severity risk "
        f"(score {anomaly.get('risk_score', 0)}/100) with INR {exposure:,.2f} in total flagged vendor exposure. "
        f"Primary triggers: {', '.join(rules) if rules else 'Baseline monitoring'}."
    )
    memo = AuditMemo(
        finding_title=f"{severity} Risk Audit Finding: {tx_id} — {tx['vendor_name']}",
        severity=severity,
        financial_exposure=round(exposure, 2),
        executive_summary=summary,
        evidence_points=evidence,
        violated_policies=citations,
        recommended_actions=list(dict.fromkeys(actions)),
        engine_mode="deterministic_agent_playbook",
    )
    return memo, trace


def _investigate_question_playbook(toolkit: AuditToolkit, question: str) -> tuple[AuditMemo, list[AgentToolStep]]:
    """Deterministic multi-tool playbook for open-ended audit questions."""
    trace: list[AgentToolStep] = []
    df = load_dataframe(toolkit.db_path)
    findings = detect_anomalies(df)

    # Step 1: SQL aggregation across departments
    sql = (
        "SELECT department, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_spend "
        "FROM transactions GROUP BY department ORDER BY total_spend DESC LIMIT 10"
    )
    sql_res = toolkit.query_ledger_sql(sql)
    trace.append(
        AgentToolStep(
            step=1,
            tool_name="query_ledger_sql",
            tool_input={"sql": sql},
            observation_summary=f"Aggregated spend across {sql_res.get('row_count', 0)} departments.",
        )
    )

    q_lower = question.lower()
    filtered = findings
    if "split" in q_lower or "400" in q_lower or "threshold" in q_lower:
        filtered = [f for f in findings if "SPLIT_INVOICE_BYPASS" in f.triggered_rules] or findings
    elif "duplicate" in q_lower:
        filtered = [f for f in findings if "DUPLICATE_INVOICE" in f.triggered_rules] or findings
    elif "weekend" in q_lower or "off-hour" in q_lower or "night" in q_lower or "self" in q_lower:
        filtered = [
            f for f in findings
            if "OFF_HOURS_WEEKEND_POSTING" in f.triggered_rules or "SELF_APPROVAL_BREACH" in f.triggered_rules
        ] or findings

    top_finding = filtered[0] if filtered else None
    if top_finding:
        vendor_data = toolkit.inspect_vendor_profile(top_finding.vendor_id)
        trace.append(
            AgentToolStep(
                step=2,
                tool_name="inspect_vendor_profile",
                tool_input={"vendor_query": top_finding.vendor_id},
                observation_summary=(
                    f"Top matched vendor {vendor_data['vendor_name']} has {vendor_data['flagged_tx_count']} flagged items "
                    f"worth INR {vendor_data['flagged_spend']:,.2f}."
                ),
            )
        )

    benford = toolkit.benford_summary()
    trace.append(
        AgentToolStep(
            step=len(trace) + 1,
            tool_name="benford_conformity_check",
            tool_input={"sample_size": benford["sample_size"]},
            observation_summary=(
                f"Benford MAD={benford['mean_absolute_deviation']} ({benford['conformity_level']}); "
                f"flagged digits: {benford['flagged_digits'] or 'None'}"
            ),
        )
    )

    policy_res = toolkit.search_audit_policy(question)
    citations = [PolicyCitation(**c) for c in policy_res.get("citations", [])]
    trace.append(
        AgentToolStep(
            step=len(trace) + 1,
            tool_name="search_audit_policy",
            tool_input={"query": question},
            observation_summary=f"Retrieved {len(citations)} relevant compliance clauses.",
        )
    )

    exposure = round(sum(f.amount for f in filtered), 2)
    severity = "HIGH" if any(f.severity == "HIGH" for f in filtered) else ("MEDIUM" if filtered else "LOW")
    evidence = [
        f"Matched {len(filtered)} flagged ledger transactions totaling INR {exposure:,.2f} against query '{question}'.",
        f"Benford's Law ledger conformity: {benford['conformity_level']} (MAD = {benford['mean_absolute_deviation']}, Chi-Square = {benford['chi_square']}).",
    ]
    for f in filtered[:3]:
        evidence.append(f"{f.tx_id} | {f.vendor_name} | INR {f.amount:,.2f} | Rules: {', '.join(f.triggered_rules)}")

    actions = [
        "Escalate HIGH-severity transactions to the Finance & Internal Audit Committee within 48 hours (Clause 4.2).",
        "Place temporary AP payment hold on vendors with split-invoice or duplicate billing flags pending reconciliation.",
        "Enforce automated ERP blocks on self-approvals and weekend payouts exceeding INR 50,000.",
    ]

    memo = AuditMemo(
        finding_title=f"Audit Investigation Summary: {question[:68]}",
        severity=severity,  # type: ignore[arg-type]
        financial_exposure=exposure,
        executive_summary=(
            f"Across {len(df)} ledger transactions, FinAudit AI isolated {len(filtered)} relevant anomalies "
            f"representing INR {exposure:,.2f} in exposure. Highest-risk item: "
            f"{top_finding.tx_id + ' (' + top_finding.vendor_name + ')' if top_finding else 'None'}."
        ),
        evidence_points=evidence,
        violated_policies=citations,
        recommended_actions=actions,
        engine_mode="deterministic_agent_playbook",
    )
    return memo, trace


def investigate(
    tx_id: str | None = None,
    question: str | None = None,
    db_path: Path | None = None,
    policy_path: Path | None = None,
) -> AgentInvestigateResponse:
    """Run the Audit Investigation Agent for either a transaction ID or an audit question."""
    if not tx_id and not question:
        raise ValueError("Provide either 'tx_id' or 'question' to investigate.")

    toolkit = AuditToolkit(db_path=db_path, policy_path=policy_path)
    prompt_query = (
        f"Investigate transaction {tx_id} for potential audit control violations, vendor patterns, and policy breaches."
        if tx_id
        else str(question)
    )

    llm_result = _run_llm_investigation(toolkit, prompt_query)
    if llm_result is not None:
        memo, trace = llm_result
        return AgentInvestigateResponse(query=prompt_query, memo=memo, trace=trace)

    if tx_id:
        memo, trace = _investigate_transaction_playbook(toolkit, tx_id)
    else:
        memo, trace = _investigate_question_playbook(toolkit, str(question))
    return AgentInvestigateResponse(query=prompt_query, memo=memo, trace=trace)
