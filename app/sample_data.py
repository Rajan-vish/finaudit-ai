"""Deterministic synthetic corporate ledger generator with planted audit anomalies."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path
import random


def generate_sample_ledger(output_path: Path, seed: int = 42) -> Path:
    """Create a realistic 360-row corporate financial ledger CSV with known audit anomalies."""
    rng = random.Random(seed)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    departments = {
        "IT & Cloud": (
            "Cloud Infrastructure",
            [("VND-101", "CloudScale India Pvt Ltd"), ("VND-102", "NetSecure Systems"), ("VND-103", "DataMesh Analytics")],
            (28000, 145000),
        ),
        "Advisory & Consulting": (
            "Advisory Fees",
            [("VND-201", "Apex Advisory LLP"), ("VND-202", "KPMG Tax Partners"), ("VND-203", "StratEdge Consultants")],
            (45000, 190000),
        ),
        "Marketing": (
            "Campaigns & Media",
            [("VND-301", "Pulse Digital Media"), ("VND-302", "BrandCraft Studio"), ("VND-303", "AdReach Network")],
            (18000, 115000),
        ),
        "Operations": (
            "Logistics & Facilities",
            [("VND-401", "Metro Fleet Services"), ("VND-402", "Prime Office Supplies"), ("VND-403", "GreenGrid Power")],
            (12000, 88000),
        ),
        "Finance & Legal": (
            "Audit & Legal Compliance",
            [("VND-501", "LexCorp Advocates"), ("VND-502", "Veritas Compliance Co"), ("VND-503", "FinServe Payroll")],
            (25000, 130000),
        ),
    }

    approvers = ["EMP-MGR-01", "EMP-MGR-02", "EMP-MGR-03", "EMP-SR-04"]
    submitters = ["EMP-SUB-11", "EMP-SUB-12", "EMP-SUB-13", "EMP-SUB-14", "EMP-SUB-15"]
    methods = ["NEFT", "RTGS", "Corporate Card", "ACH Wire"]

    start_date = datetime(2026, 6, 1)
    rows: list[dict[str, object]] = []
    tx_counter = 1001

    # 1. Generate 340 normal business-hour weekday transactions following organic distributions
    while len(rows) < 340:
        day_offset = rng.randint(0, 179)
        dt = start_date + timedelta(days=day_offset)
        if dt.weekday() >= 5:
            continue  # normal postings occur on Mon-Fri
        dept = rng.choice(list(departments.keys()))
        category, vendors, (low, high) = departments[dept]
        vendor_id, vendor_name = rng.choice(vendors)

        # Log-uniform distribution naturally conforms closely to Benford's Law
        amount = round(low * ((high / low) ** rng.random()), 2)
        submitter = rng.choice(submitters)
        approver = rng.choice(approvers)

        rows.append(
            {
                "tx_id": f"TX-{tx_counter}",
                "tx_date": dt.strftime("%Y-%m-%d"),
                "posting_hour": rng.randint(9, 18),
                "department": dept,
                "category": category,
                "vendor_id": vendor_id,
                "vendor_name": vendor_name,
                "approver_id": approver,
                "submitter_id": submitter,
                "amount": amount,
                "currency": "INR",
                "invoice_no": f"INV-{2026}-{tx_counter}",
                "payment_method": rng.choice(methods),
                "description": f"Monthly {category.lower()} settlement - {vendor_name}",
            }
        )
        tx_counter += 1

    # 2. Plant Anomaly Group A: Split-Invoice Structuring just under INR 400,000 VP limit
    split_dates = ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15"]
    split_amounts = [394500.00, 397200.00, 391800.00, 398900.00]
    for idx, (s_date, s_amt) in enumerate(zip(split_dates, split_amounts), start=1):
        rows.append(
            {
                "tx_id": f"TX-{tx_counter}",
                "tx_date": s_date,
                "posting_hour": 17,
                "department": "Advisory & Consulting",
                "category": "Advisory Fees",
                "vendor_id": "VND-201",
                "vendor_name": "Apex Advisory LLP",
                "approver_id": "EMP-SR-04",
                "submitter_id": "EMP-SUB-12",
                "amount": s_amt,
                "currency": "INR",
                "invoice_no": f"INV-APX-90{idx}",
                "payment_method": "RTGS",
                "description": f"Advisory phase milestone tranche {idx} (split billing)",
            }
        )
        tx_counter += 1

    # 3. Plant Anomaly Group B: Exact Duplicate Invoices within 2 days
    duplicate_pairs = [
        ("2026-09-18", "2026-09-19", "Marketing", "Campaigns & Media", "VND-301", "Pulse Digital Media", 112450.00, "EMP-MGR-02", "EMP-SUB-11"),
        ("2026-11-04", "2026-11-06", "IT & Cloud", "Cloud Infrastructure", "VND-102", "NetSecure Systems", 142800.00, "EMP-MGR-01", "EMP-SUB-14"),
    ]
    for d1, d2, dept, cat, vid, vname, amt, app, sub in duplicate_pairs:
        for offset_idx, d in enumerate([d1, d2], start=1):
            rows.append(
                {
                    "tx_id": f"TX-{tx_counter}",
                    "tx_date": d,
                    "posting_hour": 14,
                    "department": dept,
                    "category": cat,
                    "vendor_id": vid,
                    "vendor_name": vname,
                    "approver_id": app,
                    "submitter_id": sub,
                    "amount": amt,
                    "currency": "INR",
                    "invoice_no": f"INV-DUP-{tx_counter}-{offset_idx}",
                    "payment_method": "NEFT",
                    "description": f"Q3 retainer invoice for {cat.lower()}",
                }
            )
            tx_counter += 1

    # 4. Plant Anomaly Group C: Weekend / Off-hours High-Value Postings & Self-Approval
    offhours_cases = [
        ("2026-10-18", 23, "Operations", "Logistics & Facilities", "VND-401", "Metro Fleet Services", 285000.00, "EMP-SUB-13", "EMP-SUB-13", "Emergency weekend fleet disbursement"),
        ("2026-11-08", 22, "Finance & Legal", "Audit & Legal Compliance", "VND-501", "LexCorp Advocates", 465000.00, "EMP-MGR-03", "EMP-MGR-03", "Urgent Sunday litigation retainer"),
        ("2026-11-15", 2, "IT & Cloud", "Cloud Infrastructure", "VND-103", "DataMesh Analytics", 389000.00, "EMP-SR-04", "EMP-SUB-15", "Late-night data migration settlement"),
    ]
    for d, hr, dept, cat, vid, vname, amt, app, sub, desc in offhours_cases:
        rows.append(
            {
                "tx_id": f"TX-{tx_counter}",
                "tx_date": d,
                "posting_hour": hr,
                "department": dept,
                "category": cat,
                "vendor_id": vid,
                "vendor_name": vname,
                "approver_id": app,
                "submitter_id": sub,
                "amount": amt,
                "currency": "INR",
                "invoice_no": f"INV-OFF-{tx_counter}",
                "payment_method": "ACH Wire",
                "description": desc,
            }
        )
        tx_counter += 1

    # 5. Plant Anomaly Group D: Extreme Z-score & Isolation Forest Outliers (+ Benford digit-9 skew)
    outlier_cases = [
        ("2026-11-20", 15, "Marketing", "Campaigns & Media", "VND-303", "AdReach Network", 945000.00, "EMP-MGR-02", "EMP-SUB-11", "Unbudgeted annual media buy"),
        ("2026-11-22", 21, "Operations", "Logistics & Facilities", "VND-402", "Prime Office Supplies", 912000.00, "EMP-MGR-01", "EMP-SUB-14", "Bulk hardware & office procurement override"),
        ("2026-11-25", 16, "IT & Cloud", "Cloud Infrastructure", "VND-101", "CloudScale India Pvt Ltd", 978500.00, "EMP-SR-04", "EMP-SUB-15", "Unscheduled GPU cluster reservation"),
        ("2026-11-27", 11, "Finance & Legal", "Audit & Legal Compliance", "VND-502", "Veritas Compliance Co", 934000.00, "EMP-MGR-03", "EMP-SUB-12", "External regulatory penalty settlement"),
    ]
    for d, hr, dept, cat, vid, vname, amt, app, sub, desc in outlier_cases:
        rows.append(
            {
                "tx_id": f"TX-{tx_counter}",
                "tx_date": d,
                "posting_hour": hr,
                "department": dept,
                "category": cat,
                "vendor_id": vid,
                "vendor_name": vname,
                "approver_id": app,
                "submitter_id": sub,
                "amount": amt,
                "currency": "INR",
                "invoice_no": f"INV-OUT-{tx_counter}",
                "payment_method": "RTGS",
                "description": desc,
            }
        )
        tx_counter += 1

    # Sort chronologically for clean presentation
    rows.sort(key=lambda r: (str(r["tx_date"]), int(r["posting_hour"]), str(r["tx_id"])))

    fieldnames = [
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
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    return output_path
