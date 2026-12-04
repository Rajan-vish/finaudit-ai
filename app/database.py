"""SQLite storage, CSV ingestion, and strictly sandboxed read-only SQL execution."""

from __future__ import annotations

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


class SQLSandboxError(ValueError):
    """Raised when an unsafe or malformed SQL query is submitted."""


def init_db(db_path: Path | None = None) -> None:
    """Create the transactions table and analytical indices if missing."""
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

    # Ensure deterministic column order matching table schema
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
        df.to_sql("transactions", conn, if_exists="append", index=False)
        conn.commit()
    return df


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
