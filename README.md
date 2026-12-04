# FinAudit AI — Autonomous Internal Audit & Financial Anomaly Copilot

FinAudit AI is an end-to-end **Data Analytics & Agentic AI** platform built for **Finance, Internal Audit & Advisory** workflows. It ingests corporate ledger/expense datasets, detects statistical and control anomalies using machine learning and forensic accounting algorithms, verifies findings against corporate audit policies via RAG, and produces traceable executive audit memos through a tool-calling AI Agent.

## Key Capabilities
- **Forensic & ML Anomaly Detection (`app/analytics/anomaly_detector.py`):**
  - Unsupervised **Isolation Forest** multivariate outlier detection
  - Department-normalized **Z-score** statistical outlier scoring
  - **Split-Invoice Structuring** detection (multiple invoices just below the VP Finance approval limit within a 7-day window)
  - **Duplicate Invoice** detection (identical vendor, category, and amount within 5 days)
  - **Off-Hours / Weekend Postings** & **Self-Approval Control Breach** checks
- **Benford's Law Conformity Engine (`app/analytics/benford.py`):**
  - Computes first-digit actual vs. expected frequencies, Chi-Square statistic, and Nigrini Mean Absolute Deviation (MAD) conformity classification.
- **Read-Only Sandboxed SQL Engine (`app/database.py`):**
  - Enforces single-statement `SELECT`/`WITH` validation, blocks `DROP`/`DELETE`/`UPDATE`/`PRAGMA`/`ATTACH`, and connects in SQLite `mode=ro` + `PRAGMA query_only = ON`.
- **Policy Compliance RAG & Tool-Calling Audit Agent (`app/rag/`, `app/agent/`):**
  - Hybrid TF-IDF + keyword retriever over `data/audit_policy.md`.
  - Multi-step Audit Agent executing `inspect_transaction_risk`, `inspect_vendor_profile`, `query_ledger_sql`, and `search_audit_policy` (supports OpenAI / Gemini APIs with a deterministic analytical playbook fallback).
- **Executive Dashboard & REST API (`app/main.py`, `app/static/`):**
  - Interactive Tailwind + Chart.js dashboard, CSV ingestion, read-only SQL explorer, and downloadable Markdown Executive Audit Report (`/api/reports/export`).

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
