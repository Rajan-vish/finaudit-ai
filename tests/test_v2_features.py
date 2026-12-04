"""Integration tests for Case Workflow, Text-to-SQL, Custom Policy Upload, Thresholds, Budget Variance, and Excel Export."""

from __future__ import annotations

import io
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.config import settings
from app.main import app, ensure_sample_data_seeded
from app.rag.policy_retriever import reset_active_policy


def test_v2_enterprise_features_end_to_end(tmp_path: Path, monkeypatch) -> None:
    db_file = tmp_path / "v2_test.db"
    monkeypatch.setattr(settings, "db_path", db_file)
    monkeypatch.setattr(settings, "gemini_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    monkeypatch.setattr(settings, "approval_limit", 400000.0)
    monkeypatch.setattr(settings, "zscore_threshold", 2.75)
    ensure_sample_data_seeded(db_file)

    try:
        with TestClient(app) as client:
            # 1. Case Management Workflow
            anoms = client.get("/api/analytics/anomalies?severity=HIGH").json()
            assert len(anoms) >= 2
            tx_recovered = anoms[0]["tx_id"]
            tx_fp = anoms[1]["tx_id"]

            r1 = client.patch(f"/api/cases/{tx_recovered}", json={"status": "RECOVERED", "auditor_note": "Clawed back"})
            assert r1.status_code == 200
            assert r1.json()["status"] == "RECOVERED"

            r2 = client.patch(f"/api/cases/{tx_fp}", json={"status": "FALSE_POSITIVE", "auditor_note": "Approved SOW"})
            assert r2.status_code == 200

            ov = client.get("/api/analytics/overview").json()
            assert ov["case_summary"]["recovered_count"] == 1
            assert ov["case_summary"]["recovered_spend"] > 0
            assert ov["case_summary"]["false_positive_count"] == 1
            assert ov["case_summary"]["false_positive_rate_pct"] == 50.0

            # 2. Vendor Concentration (Clause 2.2) & Budget Variance
            assert ov["total_budget"] > 0
            assert any("dept_share_pct" in v for v in ov["top_vendors"])
            assert any(d["budget_amount"] > 0 for d in ov["department_kpis"])

            budget_csv = b"department,budget_amount\nIT & Cloud,1000000\nMarketing,1000000\n"
            bud_res = client.post("/api/budget/ingest", files={"file": ("budgets.csv", budget_csv, "text/csv")})
            assert bud_res.status_code == 200
            assert bud_res.json()["budgets"]["IT & Cloud"] == 1000000.0

            # 3. Natural-Language Text-to-SQL + Chart Hint
            nlsql = client.post("/api/sql/nl-query", json={"question": "Show top 5 vendors by total spend"})
            assert nlsql.status_code == 200
            nl_body = nlsql.json()
            assert nl_body["row_count"] > 0
            assert nl_body["chart_hint"] is not None

            # 4. Dynamic Thresholds
            thr_res = client.put("/api/settings/thresholds", json={"approval_limit": 250000, "zscore_threshold": 2.0})
            assert thr_res.status_code == 200
            assert client.get("/api/settings/thresholds").json()["approval_limit"] == 250000

            # 5. Custom Policy Upload (.md)
            custom_md = (
                "### Clause 9.1: Strict Crypto & Gift Prohibition\n"
                "All cryptocurrency payouts and executive gifts exceeding INR 5,000 are strictly forbidden.\n\n"
                "### Clause 9.2: Mandatory Dual Sign-Off\n"
                "Any advisory engagement above INR 200,000 requires dual controller sign-off.\n"
            ).encode("utf-8")
            pol_res = client.post("/api/policy/upload", files={"file": ("corp_policy.md", custom_md, "text/markdown")})
            assert pol_res.status_code == 200
            assert pol_res.json()["clauses_indexed"] == 2
            assert len(client.get("/api/policy/clauses").json()) == 2

            # 6. Multi-Sheet Excel (.xlsx) Export
            xlsx_res = client.get("/api/reports/export-xlsx")
            assert xlsx_res.status_code == 200
            wb = load_workbook(io.BytesIO(xlsx_res.content))
            assert wb.sheetnames == [
                "Executive Summary",
                "Flagged Anomalies",
                "Benford Analysis",
                "Vendor Concentration",
            ]
    finally:
        reset_active_policy()
