# FinAudit AI — Autonomous Internal Audit & Financial Anomaly Copilot

FinAudit AI is an end-to-end **Data Analytics & Agentic AI** platform built for **Finance, Internal Audit & Advisory** workflows. It ingests corporate ledger/expense datasets, detects statistical and control anomalies using machine learning and forensic accounting algorithms, verifies findings against corporate audit policies via RAG, and produces traceable executive audit memos through a tool-calling AI Agent.

## Key Capabilities
- **Forensic & ML Anomaly Detection (`app/analytics/anomaly_detector.py`):**
  - Unsupervised **Isolation Forest** multivariate outlier detection
  - Department-normalized **Z-score** statistical outlier scoring & live tunable thresholds (`PUT /api/settings/thresholds`)
  - **Split-Invoice Structuring**, **Duplicate Invoice**, **Off-Hours/Weekend Postings**, and **Self-Approval Control Breach** checks
- **Benford's Law & Budget/Vendor Analytics (`app/analytics/benford.py`, `app/analytics/kpi_engine.py`):**
  - First-digit actual vs. expected distribution, Chi-Square statistic, and Nigrini MAD conformity classification
  - Department **Budget vs. Actual Variance** (`POST /api/budget/ingest`) and **Clause 2.2 Vendor Concentration (>25%)** monitoring
- **Human-in-the-Loop Case Management (`PATCH /api/cases/{tx_id}`):**
  - Track auditor decisions (`OPEN`, `UNDER_REVIEW`, `ESCALATED`, `RECOVERED`, `FALSE_POSITIVE`) with live Recovered Spend and False Positive Rate metrics
- **Natural-Language Text-to-SQL & Read-Only SQL Sandbox (`app/agent/text_to_sql.py`, `app/database.py`):**
  - Translate plain-English audit questions into validated read-only `SELECT` queries with automatic charting (`POST /api/sql/nl-query`)
  - Defense-in-depth SQLite `mode=ro` + `PRAGMA query_only = ON` sandbox
- **Custom Policy PDF/MD RAG & Tool-Calling Audit Agent (`app/rag/`, `app/agent/`):**
  - Upload custom corporate policy PDFs or Markdown (`POST /api/policy/upload`) indexed via hybrid TF-IDF + keyword scoring
  - Multi-step Audit Agent (Gemini 2.5 Flash / OpenAI tool calling with deterministic fallback)
- **Executive Reporting (`GET /api/reports/export`, `GET /api/reports/export-xlsx`):**
  - Downloadable Markdown report and 4-sheet styled **Excel (`.xlsx`) Audit Pack**

## Quickstart
```bash
cd finaudit-ai
pip install -r requirements.txt
uvicorn app.main:app --reload
```
Open `http://127.0.0.1:8000` for the dashboard or `http://127.0.0.1:8000/docs` for Swagger API docs.

## Run Tests
```bash
pytest -v
```
