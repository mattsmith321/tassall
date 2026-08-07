"""Tests for batch-level composite Score analytics."""

from __future__ import annotations

import math

import pytest

from tassall.analytics import compute_batch_scores
from tassall.contracts import RunSummaryRecord


def _record(
    name: str,
    *,
    cagr: float = 0.10,
    sortino: float | None = 1.0,
    upi: float = 2.0,
    failed: bool = False,
    status: str = "",
) -> RunSummaryRecord:
    return RunSummaryRecord(
        model_name=name,
        variant="",
        start_date="2000-01-01",
        end_date="2020-12-31",
        start_balance=10_000.0,
        end_balance=50_000.0,
        cagr=cagr,
        stdev=0.10,
        best_year=0.25,
        worst_year=-0.15,
        max_drawdown=-0.20,
        sharpe=0.75,
        sortino=sortino,  # type: ignore[arg-type]
        market_corr=0.70,
        ulcer_index=0.05,
        upi=upi,
        status=status,
        failed=failed,
    )


def test_competition_ranks_and_composite_scores() -> None:
    records = [
        _record("A", cagr=10.0, sortino=4.0, upi=1.0),
        _record("B", cagr=8.0, sortino=3.0, upi=4.0),
        _record("C", cagr=8.0, sortino=2.0, upi=3.0),
        _record("D", cagr=5.0, sortino=1.0, upi=2.0),
    ]

    # CAGR competition ranks are 1, 2, 2, 4; the other two metrics make the
    # full expected composite independently checkable.
    assert compute_batch_scores(records) == [6.0, 5.0, 7.0, 11.0]


def test_balanced_record_beats_overfit_spike() -> None:
    records = [
        _record("Spike", cagr=0.30, sortino=3.0, upi=0.1),
        _record("Balanced", cagr=0.20, sortino=2.0, upi=3.0),
        _record("Third", cagr=0.15, sortino=1.0, upi=2.0),
        _record("Fourth", cagr=0.10, sortino=0.5, upi=1.0),
    ]

    scores = compute_batch_scores(records)

    assert scores == [6.0, 5.0, 8.0, 11.0]
    assert scores[1] == min(score for score in scores if score is not None)


def test_failed_zero_placeholders_are_masked() -> None:
    records = [
        _record("Better", cagr=-0.10, sortino=-1.0, upi=-2.0),
        _record("Worse", cagr=-0.20, sortino=-2.0, upi=-3.0),
        _record("Failed", cagr=0.0, sortino=0.0, upi=0.0, failed=True),
    ]

    assert compute_batch_scores(records) == [3.0, 6.0, None]


@pytest.mark.parametrize("missing", [None, math.nan, math.inf, -math.inf])
def test_partial_row_keeps_finite_metrics_in_other_populations(
    missing: float | None,
) -> None:
    records = [
        _record("High", cagr=10.0, sortino=10.0, upi=10.0),
        _record("Low", cagr=5.0, sortino=5.0, upi=5.0),
        _record("Partial", cagr=7.0, sortino=missing, upi=7.0),
    ]

    # Partial ranks second on CAGR and UPI, pushing Low to rank 3 on both.
    assert compute_batch_scores(records) == [3.0, 8.0, None]


def test_status_rows_are_included() -> None:
    records = [
        _record("Normal", cagr=3.0, sortino=3.0, upi=3.0),
        _record("Excluded", cagr=2.0, sortino=2.0, upi=2.0, status="excluded"),
        _record("Benchmark", cagr=1.0, sortino=1.0, upi=1.0, status="benchmark"),
    ]

    assert compute_batch_scores(records) == [3.0, 6.0, 9.0]


def test_empty_batch_returns_empty_scores() -> None:
    assert compute_batch_scores([]) == []
