"""Natural-language Text-to-SQL translator backed by the read-only SQLite sandbox."""

from __future__ import annotations

from pathlib import Path
import re

from app.agent.audit_agent import _build_llm_client
from app.database import execute_readonly_sql
from app.schemas import ChartHint, NLSQLResponse

SCHEMA_DESCRIPTION = (
    "SQLite table `transactions` columns: "
    "tx_id (TEXT), tx_date (TEXT YYYY-MM-DD), posting_hour (INTEGER 0-23), "
    "department (TEXT), category (TEXT), vendor_id (TEXT), vendor_name (TEXT), "
    "approver_id (TEXT), submitter_id (TEXT), amount (REAL INR), currency (TEXT), "
    "invoice_no (TEXT), payment_method (TEXT), description (TEXT)."
)


def _deterministic_sql_for_question(question: str) -> str:
    """Fallback analytical SQL template mapper when LLM is unavailable."""
    q = question.lower()
    if "weekend" in q or "off-hour" in q or "night" in q:
        return (
            "SELECT vendor_name, department, COUNT(*) AS off_hours_tx, ROUND(SUM(amount), 2) AS total_spend "
            "FROM transactions WHERE posting_hour < 8 OR posting_hour >= 20 "
            "OR CAST(strftime('%w', tx_date) AS INTEGER) IN (0, 6) "
            "GROUP BY vendor_name, department ORDER BY total_spend DESC LIMIT 10"
        )
    if "self" in q or "approv" in q:
        return (
            "SELECT tx_id, tx_date, vendor_name, department, submitter_id, approver_id, ROUND(amount, 2) AS amount "
            "FROM transactions WHERE submitter_id = approver_id ORDER BY amount DESC LIMIT 20"
        )
    if "month" in q or "trend" in q:
        return (
            "SELECT substr(tx_date, 1, 7) AS month, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_spend "
            "FROM transactions GROUP BY month ORDER BY month ASC"
        )
    if "vendor" in q or "supplier" in q:
        return (
            "SELECT vendor_name, department, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_spend "
            "FROM transactions GROUP BY vendor_name, department ORDER BY total_spend DESC LIMIT 10"
        )
    if "department" in q or "dept" in q:
        return (
            "SELECT department, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_spend, "
            "ROUND(AVG(amount), 2) AS avg_ticket FROM transactions GROUP BY department ORDER BY total_spend DESC"
        )
    return (
        "SELECT department, COUNT(*) AS tx_count, ROUND(SUM(amount), 2) AS total_spend "
        "FROM transactions GROUP BY department ORDER BY total_spend DESC LIMIT 10"
    )


def _generate_sql_with_llm(question: str) -> str | None:
    """Use configured Gemini/OpenAI model to translate natural language to SQLite SELECT."""
    client_info = _build_llm_client()
    if not client_info:
        return None
    client, model_name = client_info

    prompt = (
        f"{SCHEMA_DESCRIPTION}\n"
        "Generate ONE valid SQLite SELECT query to answer the user's audit question. "
        "Return ONLY raw SQL with no markdown fences, no comments, and no explanation. "
        "Include a LIMIT <= 50 when listing rows.\n\n"
        f"Question: {question}"
    )
    try:
        resp = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
        )
        raw = (resp.choices[0].message.content or "").strip()
        raw = re.sub(r"^```(?:sql)?\s*|\s*```$", "", raw, flags=re.IGNORECASE | re.DOTALL).strip()
        return raw.rstrip(";")
    except Exception:
        return None


def _infer_chart_hint(columns: list[str], rows: list[dict[str, object]]) -> ChartHint | None:
    """Detect a clean (label_col, value_col) pair for automatic dashboard charting."""
    if not rows or len(columns) < 2:
        return None
    sample = rows[0]
    label_col = next((c for c in columns if isinstance(sample.get(c), str)), None)
    numeric_cols = [c for c in columns if isinstance(sample.get(c), (int, float)) and not isinstance(sample.get(c), bool)]
    if not label_col or not numeric_cols:
        return None
    preferred = next((c for c in numeric_cols if "spend" in c.lower() or "amount" in c.lower() or "total" in c.lower()), numeric_cols[0])
    return ChartHint(label_col=label_col, value_col=preferred)


def run_natural_language_sql(question: str, db_path: Path | None = None) -> NLSQLResponse:
    """Translate an audit question into SQL, execute safely in sandbox, and return chart hints."""
    llm_sql = _generate_sql_with_llm(question)
    engine_mode = "llm_text_to_sql" if llm_sql else "deterministic_sql_templates"
    sql_to_run = llm_sql or _deterministic_sql_for_question(question)

    try:
        cols, rows, truncated = execute_readonly_sql(sql_to_run, db_path=db_path)
    except Exception:
        # Safe fallback if LLM emitted invalid syntax or disallowed clause
        sql_to_run = _deterministic_sql_for_question(question)
        engine_mode = "deterministic_sql_templates"
        cols, rows, truncated = execute_readonly_sql(sql_to_run, db_path=db_path)

    return NLSQLResponse(
        question=question,
        generated_sql=sql_to_run,
        columns=cols,
        rows=rows,
        row_count=len(rows),
        truncated=truncated,
        engine_mode=engine_mode,  # type: ignore[arg-type]
        chart_hint=_infer_chart_hint(cols, rows),
    )
