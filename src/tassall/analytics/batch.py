"""Batch-level analytics derived across a complete run population."""

from __future__ import annotations

import math

import pandas as pd

from tassall.contracts import RunSummaryRecord


def _finite_metric(record: RunSummaryRecord, value: float | None) -> float:
    """Return a rankable metric value, or NaN when the row cannot contribute."""
    if record.failed or value is None or not math.isfinite(value):
        return float("nan")
    return value


def compute_batch_scores(records: list[RunSummaryRecord]) -> list[float | None]:
    """Return batch-scoped composite ranks aligned with ``records``.

    CAGR, Sortino, and UPI are ranked independently in descending order using
    competition ranking. Failed and non-finite values are omitted from their
    metric population. A row receives a Score only when all three ranks exist;
    its other finite metrics still participate when one metric is missing.

    The returned Scores are valid only for this exact record population.
    Changing batch membership requires recomputation.
    """
    metrics = pd.DataFrame(
        {
            "cagr": [_finite_metric(record, record.cagr) for record in records],
            "sortino": [_finite_metric(record, record.sortino) for record in records],
            "upi": [_finite_metric(record, record.upi) for record in records],
        },
        dtype="float64",
    )
    ranks = metrics.rank(method="min", ascending=False, na_option="keep")
    scores = ranks.sum(axis="columns", min_count=3)
    return [None if pd.isna(score) else float(score) for score in scores]
