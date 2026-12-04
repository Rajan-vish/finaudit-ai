"""Unit tests for forensic anomaly detection, Benford's Law, and KPI analytics."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.analytics.anomaly_detector import detect_anomalies
from app.analytics.benford import analyze_benford
from app.analytics.kpi_engine import compute_overview
from app.sample_data import generate_sample_ledger


def test_sample_ledger_detects_all_planted_control_rules(tmp_path: Path) -> None:
    csv_path = generate_sample_ledger(tmp_path / "sample.csv", seed=42)
    df = pd.read_csv(csv_path)
    findings = detect_anomalies(df)
    assert len(findings) >= 12

    triggered = {rule for f in findings for rule in f.triggered_rules}
    assert "SPLIT_INVOICE_BYPASS" in triggered
    assert "DUPLICATE_INVOICE" in triggered
    assert "SELF_APPROVAL_BREACH" in triggered
    assert "OFF_HOURS_WEEKEND_POSTING" in triggered
    assert "STATISTICAL_OUTLIER_ZSCORE" in triggered
    assert "ML_ISOLATION_FOREST" in triggered


def test_split_invoice_specifically_flags_apex_advisory(tmp_path: Path) -> None:
    csv_path = generate_sample_ledger(tmp_path / "sample.csv", seed=42)
    df = pd.read_csv(csv_path)
    findings = detect_anomalies(df)
    split_vendors = {f.vendor_name for f in findings if "SPLIT_INVOICE_BYPASS" in f.triggered_rules}
    assert "Apex Advisory LLP" in split_vendors


def test_benford_analysis_metrics_and_sum(tmp_path: Path) -> None:
    csv_path = generate_sample_ledger(tmp_path / "sample.csv", seed=42)
    df = pd.read_csv(csv_path)
    benford = analyze_benford(df)
    assert benford.sample_size == len(df)
    assert len(benford.digits) == 9
    assert sum(d.actual_count for d in benford.digits) == len(df)
    assert benford.mean_absolute_deviation >= 0.0
    assert benford.chi_square >= 0.0


def test_kpi_overview_totals_match_dataframe(tmp_path: Path) -> None:
    csv_path = generate_sample_ledger(tmp_path / "sample.csv", seed=42)
    df = pd.read_csv(csv_path)
    overview = compute_overview(df)
    assert overview.total_transactions == len(df)
    assert round(overview.total_spend, 2) == round(float(df["amount"].sum()), 2)
    assert overview.flagged_transactions > 0
    assert len(overview.department_kpis) == 5
    assert len(overview.top_vendors) > 0
