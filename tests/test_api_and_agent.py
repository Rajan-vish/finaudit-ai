"""End-to-end FastAPI integration tests for APIs, CSV ingestion, and Audit Agent."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app, ensure_sample_data_seeded


def test_end_to_end_dashboard_apis_and_agent(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "api_test.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    ensure_sample_data_seeded(db_file)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/").status_code == 200

        ov = client.get("/api/analytics/overview")
        assert ov.status_code == 200
        assert ov.json()["total_transactions"] >= 350

        ben = client.get("/api/analytics/benford")
        assert ben.status_code == 200
        assert len(ben.json()["digits"]) == 9

        anom = client.get("/api/analytics/anomalies?severity=HIGH")
        assert anom.status_code == 200
        findings = anom.json()
        assert len(findings) > 0
        target_tx = findings[0]["tx_id"]

        # Investigate specific transaction via Agent
        inv_tx = client.post("/api/agent/investigate", json={"tx_id": target_tx})
        assert inv_tx.status_code == 200
        body = inv_tx.json()
        assert body["memo"]["severity"] == "HIGH"
        assert len(body["trace"]) >= 3
        assert len(body["memo"]["violated_policies"]) >= 1

        # Investigate freeform audit question via Agent
        inv_q = client.post(
            "/api/agent/investigate",
            json={"question": "Find split-invoice structuring near the 400000 approval limit"},
        )
        assert inv_q.status_code == 200
        assert "Apex Advisory LLP" in " ".join(inv_q.json()["memo"]["evidence_points"])

        # Sandboxed SQL endpoint rejects writes and accepts SELECT
        bad_sql = client.post("/api/sql/query", json={"sql": "DROP TABLE transactions"})
        assert bad_sql.status_code == 400
        good_sql = client.post("/api/sql/query", json={"sql": "SELECT COUNT(*) AS n FROM transactions"})
        assert good_sql.status_code == 200
        assert good_sql.json()["rows"][0]["n"] >= 350

        # Markdown report export
        rep = client.get("/api/reports/export")
        assert rep.status_code == 200
        assert "FinAudit AI — Executive Internal Audit & Risk Report" in rep.text

        # CSV ingest & reset sample endpoints
        reset = client.post("/api/reset-sample")
        assert reset.status_code == 200
        assert reset.json()["rows_ingested"] >= 350

        csv_bytes = settings.sample_csv_path.read_bytes()
        ing = client.post("/api/ingest", files={"file": ("ledger.csv", csv_bytes, "text/csv")})
        assert ing.status_code == 200
        assert ing.json()["anomalies_detected"] >= 10
