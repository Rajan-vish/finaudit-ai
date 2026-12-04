"""Tests for read-only SQL sandbox security and Policy RAG clause retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.database import SQLSandboxError, execute_readonly_sql, ingest_csv_bytes
from app.rag.policy_retriever import PolicyRetriever
from app.sample_data import generate_sample_ledger


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    csv_path = generate_sample_ledger(tmp_path / "sample.csv", seed=42)
    db_path = tmp_path / "test.db"
    ingest_csv_bytes(csv_path.read_bytes(), db_path=db_path)
    return db_path


@pytest.mark.parametrize(
    "unsafe_sql",
    [
        "DROP TABLE transactions",
        "DELETE FROM transactions WHERE amount > 0",
        "UPDATE transactions SET amount = 1",
        "INSERT INTO transactions VALUES ('1','2',1,'d','c','v','vn','a','s',1,'INR','i','m','d')",
        "SELECT * FROM transactions; DROP TABLE transactions",
        "PRAGMA table_info(transactions)",
        "SELECT * FROM transactions -- comment",
    ],
)
def test_sql_sandbox_blocks_unsafe_queries(seeded_db: Path, unsafe_sql: str) -> None:
    with pytest.raises(SQLSandboxError):
        execute_readonly_sql(unsafe_sql, db_path=seeded_db)


def test_sql_sandbox_allows_safe_select_and_cte(seeded_db: Path) -> None:
    cols, rows, truncated = execute_readonly_sql(
        "SELECT department, COUNT(*) AS cnt FROM transactions GROUP BY department ORDER BY cnt DESC",
        db_path=seeded_db,
    )
    assert cols == ["department", "cnt"]
    assert len(rows) == 5
    assert truncated is False


def test_policy_rag_retrieves_split_invoice_clause() -> None:
    retriever = PolicyRetriever()
    citations = retriever.search("split invoicing structuring below 400000 VP approval threshold", top_k=2)
    assert len(citations) >= 1
    assert citations[0].clause_id == "Clause 1.2"


def test_policy_rag_retrieves_duplicate_invoice_clause() -> None:
    retriever = PolicyRetriever()
    citations = retriever.search("duplicate invoice payment recovery within 5 days", top_k=2)
    assert any(c.clause_id == "Clause 2.1" for c in citations)
