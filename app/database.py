"""SQLite storage, CSV ingestion, case workflow, budgets, and read-only SQL sandbox."""

from __future__ import annotations

from datetime import datetime, timezone
import io
import re
import sqlite3
from pathlib import Path

import pandas as pd

from app.config import settings

REQUIRED_COLUMNS = {
    "tx_id",
    "tx_date",
    "posting_hour",
    "department",
    "category",
    "vendor_id",
    "vendor_name",
    "approver_id",
    "submitter_id",
    "amount",
    "currency",
    "invoice_no",
    "payment_method",
    "description",
}

FORBIDDEN_SQL_PATTERN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|TRUNCATE|ATTACH|DETACH|PRAGMA|VACUUM|REINDEX|INTO)\b",
    re.IGNORECASE,
)

DEFAULT_DEPARTMENT_BUDGETS: dict[str, float] = {
    "IT & Cloud": 5_500_000.0,
    "Advisory & Consulting": 6_200_000.0,
    "Marketing": 4_200_000.0,
    "Operations": 4_000_000.0,
    "Finance & Legal": 5_000_000.0,
}


class SQLSandboxError(ValueError):
    """Raised when an unsafe or malformed SQL query is submitted."""


def init_db(db_path: Path | None = None) -> None:
    """Create ledger, case-management, and budget tables if missing."""
    path = db_path or settings.db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                tx_id TEXT PRIMARY KEY,
                tx_date TEXT NOT NULL,
                posting_hour INTEGER NOT NULL,
                department TEXT NOT NULL,
                category TEXT NOT NULL,
                vendor_id TEXT NOT NULL,
                vendor_name TEXT NOT NULL,
                approver_id TEXT NOT NULL,
                submitter_id TEXT NOT NULL,
                amount REAL NOT NULL,
                currency TEXT NOT NULL,
                invoice_no TEXT NOT NULL,
                payment_method TEXT NOT NULL,
                description TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_cases (
                tx_id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                auditor_note TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS department_budgets (
                department TEXT PRIMARY KEY,
                budget_amount REAL NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(tx_date)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_dept ON transactions(department)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_tx_vendor ON transactions(vendor_id)")
        conn.commit()


def load_dataframe(db_path: Path | None = None) -> pd.DataFrame:
    """Load all transactions from SQLite into a typed Pandas DataFrame."""
    path = db_path or settings.db_path
    init_db(path)
    with sqlite3.connect(path) as conn:
        df = pd.read_sql_query("SELECT * FROM transactions ORDER BY tx_date, posting_hour, tx_id", conn)
    if not df.empty:
        df["amount"] = df["amount"].astype(float)
        df["posting_hour"] = df["posting_hour"].astype(int)
    return df


def ingest_csv_bytes(raw_bytes: bytes, db_path: Path | None = None) -> pd.DataFrame:
    """Validate and replace ledger contents from uploaded CSV bytes."""
    path = db_path or settings.db_path
    init_db(path)

    df = pd.read_csv(io.BytesIO(raw_bytes))
    missing = REQUIRED_COLUMNS - set(df.columns)
    if missing:
        raise ValueError(f"CSV missing required columns: {sorted(missing)}")

    df = df[sorted(REQUIRED_COLUMNS)].copy()
    df["amount"] = pd.to_numeric(df["amount"], errors="raise")
    df["posting_hour"] = pd.to_numeric(df["posting_hour"], errors="raise").astype(int)
    if (df["amount"] <= 0).any():
        raise ValueError("All transaction amounts must be strictly positive.")

    ordered_cols = [
        "tx_id",
        "tx_date",
        "posting_hour",
        "department",
        "category",
        "vendor_id",
        "vendor_name",
        "approver_id",
        "submitter_id",
        "amount",
        "currency",
        "invoice_no",
        "payment_method",
        "description",
    ]
    df = df[ordered_cols]

    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM transactions")
        conn.execute("DELETE FROM audit_cases")
        df.to_sql("transactions", conn, if_exists="append", index=False)
        conn.commit()
    return df


def get_all_cases(db_path: Path | None = None) -> dict[str, tuple[str, str, str]]:
    """Return mapping of tx_id -> (status, auditor_note, updated_at)."""
    path = db_path or settings.db_path
    init_db(path)
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT tx_id, status, auditor_note, updated_at FROM audit_cases").fetchall()
    return {row[0]: (row[1], row[2], row[3]) for row in rows}


def upsert_case(
    tx_id: str,
    status: str,
    auditor_note: str = "",
    db_path: Path | None = None,
) -> tuple[str, str, str, str]:
    """Create or update an auditor case decision for an existing transaction."""
    path = db_path or settings.db_path
    init_db(path)
    updated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with sqlite3.connect(path) as conn:
        exists = conn.execute("SELECT 1 FROM transactions WHERE tx_id = ?", (tx_id,)).fetchone()
        if not exists:
            raise ValueError(f"Transaction {tx_id} not found.")
        conn.execute(
            """
            INSERT INTO audit_cases (tx_id, status, auditor_note, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(tx_id) DO UPDATE SET
                status = excluded.status,
                auditor_note = excluded.auditor_note,
                updated_at = excluded.updated_at
            """,
            (tx_id, status, auditor_note, updated_at),
        )
        conn.commit()
    return tx_id, status, auditor_note, updated_at


def get_department_budgets(db_path: Path | None = None) -> dict[str, float]:
    """Return custom department budgets merged with sensible defaults."""
    path = db_path or settings.db_path
    init_db(path)
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT department, budget_amount FROM department_budgets").fetchall()
    merged = dict(DEFAULT_DEPARTMENT_BUDGETS)
    for dept, amt in rows:
        merged[str(dept)] = float(amt)
    return merged


def ingest_budget_csv_bytes(raw_bytes: bytes, db_path: Path | None = None) -> dict[str, float]:
    """Load departmental budgets from CSV with columns: department, budget_amount."""
    path = db_path or settings.db_path
    init_db(path)
    df = pd.read_csv(io.BytesIO(raw_bytes))
    if not {"department", "budget_amount"}.issubset(df.columns):
        raise ValueError("Budget CSV must contain columns: department, budget_amount")
    df["budget_amount"] = pd.to_numeric(df["budget_amount"], errors="raise")
    if (df["budget_amount"] <= 0).any():
        raise ValueError("Budget amounts must be positive.")

    with sqlite3.connect(path) as conn:
        conn.execute("DELETE FROM department_budgets")
        for row in df.itertuples(index=False):
            conn.execute(
                "INSERT INTO department_budgets (department, budget_amount) VALUES (?, ?)",
                (str(row.department), float(row.budget_amount)),
            )
        conn.commit()
    return get_department_budgets(path)


def validate_readonly_sql(sql: str) -> str:
    """Strip trailing semicolons and enforce single-statement SELECT/WITH read-only rules."""
    cleaned = sql.strip()
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        raise SQLSandboxError("SQL query cannot be empty.")
    if ";" in cleaned or "--" in cleaned or "/*" in cleaned:
        raise SQLSandboxError("Multiple statements and SQL comments are disallowed in the sandbox.")
    upper = cleaned.upper()
    if not (upper.startswith("SELECT ") or upper.startswith("WITH ")):
        raise SQLSandboxError("Only SELECT or CTE (WITH) read-only queries are permitted.")
    if FORBIDDEN_SQL_PATTERN.search(cleaned):
        raise SQLSandboxError("Query contains forbidden write or administrative SQL keywords.")
    return cleaned


def execute_readonly_sql(
    sql: str,
    db_path: Path | None = None,
    max_rows: int = settings.max_sql_rows,
) -> tuple[list[str], list[dict[str, object]], bool]:
    """Execute a validated read-only SQL query against SQLite in query_only mode."""
    cleaned = validate_readonly_sql(sql)
    path = db_path or settings.db_path
    init_db(path)

    uri = f"file:{path.resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute("PRAGMA query_only = ON")
        cursor = conn.execute(cleaned)
        columns = [desc[0] for desc in (cursor.description or [])]
        fetched = cursor.fetchmany(max_rows + 1)
        truncated = len(fetched) > max_rows
        rows = [dict(zip(columns, row)) for row in fetched[:max_rows]]
        return columns, rows, truncated
    finally:
        conn.close()
