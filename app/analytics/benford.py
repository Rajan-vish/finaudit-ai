"""Benford's Law first-digit conformity testing for financial audit batches."""

from __future__ import annotations

import math

import pandas as pd

from app.schemas import BenfordAnalysisResponse, BenfordDigitStat

BENFORD_EXPECTED = {d: math.log10(1.0 + 1.0 / d) for d in range(1, 10)}


def _extract_leading_digit(value: float) -> int | None:
    """Return the first significant non-zero digit (1-9) of a positive number."""
    if value <= 0:
        return None
    s = f"{abs(value):.12g}".lstrip("0.")
    for ch in s:
        if ch.isdigit() and ch != "0":
            return int(ch)
    return None


def _classify_mad(mad: float) -> str:
    """Nigrini's standard Benford MAD conformity thresholds."""
    if mad <= 0.006:
        return "Close Conformity"
    if mad <= 0.012:
        return "Acceptable Conformity"
    if mad <= 0.015:
        return "Marginal Conformity"
    return "Nonconformity"


def analyze_benford(df: pd.DataFrame) -> BenfordAnalysisResponse:
    """Compute Benford's Law expected vs. actual distribution, Chi-Square, and MAD."""
    if df.empty:
        digits = [
            BenfordDigitStat(
                digit=d,
                actual_count=0,
                actual_pct=0.0,
                expected_pct=round(BENFORD_EXPECTED[d] * 100, 2),
                deviation_pct=round(-BENFORD_EXPECTED[d] * 100, 2),
            )
            for d in range(1, 10)
        ]
        return BenfordAnalysisResponse(
            sample_size=0,
            chi_square=0.0,
            mean_absolute_deviation=0.0,
            conformity_level="Close Conformity",
            flagged_digits=[],
            digits=digits,
        )

    leading_digits = [d for d in (_extract_leading_digit(float(a)) for a in df["amount"]) if d is not None]
    n = len(leading_digits)
    counts = {d: 0 for d in range(1, 10)}
    for d in leading_digits:
        counts[d] += 1

    chi_square = 0.0
    abs_devs: list[float] = []
    digit_stats: list[BenfordDigitStat] = []
    flagged_digits: list[int] = []

    for d in range(1, 10):
        expected_prob = BENFORD_EXPECTED[d]
        expected_count = expected_prob * n
        actual_count = counts[d]
        actual_prob = actual_count / n if n else 0.0
        deviation = actual_prob - expected_prob
        abs_devs.append(abs(deviation))
        if expected_count > 0:
            chi_square += ((actual_count - expected_count) ** 2) / expected_count
        if abs(deviation) >= 0.025:
            flagged_digits.append(d)

        digit_stats.append(
            BenfordDigitStat(
                digit=d,
                actual_count=actual_count,
                actual_pct=round(actual_prob * 100, 2),
                expected_pct=round(expected_prob * 100, 2),
                deviation_pct=round(deviation * 100, 2),
            )
        )

    mad = sum(abs_devs) / 9.0
    return BenfordAnalysisResponse(
        sample_size=n,
        chi_square=round(chi_square, 2),
        mean_absolute_deviation=round(mad, 4),
        conformity_level=_classify_mad(mad),  # type: ignore[arg-type]
        flagged_digits=flagged_digits,
        digits=digit_stats,
    )
