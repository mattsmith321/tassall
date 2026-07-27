"""
tests/market_data/test_splice.py

Unit tests for tassall.market_data.splice.

splice() is a pure function with no I/O. It gets thorough coverage here
because the ratio-adjustment logic has real financial correctness requirements
and the edge cases (no overlap, zero backfill value, empty inputs) have
previously caused silent bugs.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tassall.market_data.splice import snap_month_end_to_business_day, splice
from tests.conftest import make_daily_prices

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def primary_df():
    """Primary series: 2020-01-02 → 2020-06-30, starts at 100."""
    return make_daily_prices("SPY", "2020-01-02", "2020-06-30", start_price=100.0)


@pytest.fixture
def backfill_df():
    """
    Backfill series: 2018-01-02 → 2020-03-31.
    Overlaps with primary from 2020-01-02 → 2020-03-31.
    Starts at 60 to produce a clear, verifiable ratio.
    """
    return make_daily_prices("VFINX", "2018-01-02", "2020-03-31", start_price=60.0)


# ---------------------------------------------------------------------------
# Monthly index normalization for daily chains
# ---------------------------------------------------------------------------


class TestSnapMonthEndToBusinessDay:
    def test_weekend_month_end_moves_and_weekday_month_end_stays(self):
        original = pd.DataFrame(
            {"adj_close": [100.0, 101.0]},
            index=pd.DatetimeIndex(
                ["1952-05-31", "1952-06-30"],
                name="date",
            ),
        )

        result = snap_month_end_to_business_day(original)

        expected_index = pd.DatetimeIndex(
            ["1952-05-30", "1952-06-30"],
            name="date",
        )
        pd.testing.assert_index_equal(result.index, expected_index)
        assert len(result) == len(original)
        assert result.index.to_period("M").is_unique
        pd.testing.assert_index_equal(
            original.index,
            pd.DatetimeIndex(["1952-05-31", "1952-06-30"], name="date"),
        )


# ---------------------------------------------------------------------------
# Normal case: overlap exists
# ---------------------------------------------------------------------------


class TestSpliceWithOverlap:
    def test_result_starts_before_primary(self, primary_df, backfill_df):
        result = splice(primary_df, backfill_df)
        assert result.index.min() < primary_df.index.min()

    def test_primary_dates_unchanged(self, primary_df, backfill_df):
        result = splice(primary_df, backfill_df)
        primary_dates = set(primary_df.index)
        result_primary_dates = set(result.index[result.index >= primary_df.index.min()])
        assert primary_dates == result_primary_dates

    def test_primary_adj_close_values_unchanged(self, primary_df, backfill_df):
        result = splice(primary_df, backfill_df)
        primary_slice = result.loc[result.index >= primary_df.index.min(), "adj_close"]
        pd.testing.assert_series_equal(
            primary_slice,
            primary_df["adj_close"],
            check_names=False,
        )

    def test_ratio_applied_to_backfill(self, primary_df, backfill_df):
        """
        At the splice point, the backfill adj_close should equal the
        primary adj_close after ratio adjustment.
        """
        result = splice(primary_df, backfill_df)
        splice_point = backfill_df.index.intersection(primary_df.index)[0]
        primary_val = primary_df.loc[splice_point, "adj_close"]
        result_val = result.loc[splice_point, "adj_close"]
        assert result_val == pytest.approx(primary_val)

    def test_no_duplicate_dates(self, primary_df, backfill_df):
        result = splice(primary_df, backfill_df)
        assert result.index.is_unique

    def test_result_sorted_ascending(self, primary_df, backfill_df):
        result = splice(primary_df, backfill_df)
        assert result.index.is_monotonic_increasing

    def test_no_pct_change_column_leak(self, primary_df, backfill_df):
        """splice() must not leave a 'pct_change' column in the output."""
        result = splice(primary_df, backfill_df)
        assert "pct_change" not in result.columns

    def test_input_dataframes_not_mutated(self, primary_df, backfill_df):
        """splice() must not modify its inputs in place."""
        primary_before = primary_df.copy()
        backfill_before = backfill_df.copy()
        splice(primary_df, backfill_df)
        pd.testing.assert_frame_equal(primary_df, primary_before)
        pd.testing.assert_frame_equal(backfill_df, backfill_before)


# ---------------------------------------------------------------------------
# Edge case: no overlap (gap between backfill end and primary start)
# ---------------------------------------------------------------------------


class TestSpliceNoOverlap:
    def test_concatenates_without_error(self):
        primary = make_daily_prices(
            "SPY", "2020-06-01", "2020-12-31", start_price=100.0
        )
        backfill = make_daily_prices(
            "VFINX", "2018-01-02", "2019-12-31", start_price=60.0
        )
        result = splice(primary, backfill)
        assert not result.empty

    def test_all_backfill_rows_included(self):
        primary = make_daily_prices(
            "SPY", "2020-06-01", "2020-12-31", start_price=100.0
        )
        backfill = make_daily_prices(
            "VFINX", "2018-01-02", "2019-12-31", start_price=60.0
        )
        result = splice(primary, backfill)
        for dt in backfill.index:
            assert dt in result.index

    def test_all_primary_rows_included(self):
        primary = make_daily_prices(
            "SPY", "2020-06-01", "2020-12-31", start_price=100.0
        )
        backfill = make_daily_prices(
            "VFINX", "2018-01-02", "2019-12-31", start_price=60.0
        )
        result = splice(primary, backfill)
        for dt in primary.index:
            assert dt in result.index


# ---------------------------------------------------------------------------
# Edge case: empty inputs
# ---------------------------------------------------------------------------


class TestSpliceEmptyInputs:
    def test_empty_primary_returns_backfill(self, backfill_df):
        empty = pd.DataFrame(columns=backfill_df.columns)
        empty.index.name = "date"
        result = splice(empty, backfill_df)
        pd.testing.assert_frame_equal(result, backfill_df)

    def test_empty_backfill_returns_primary(self, primary_df):
        empty = pd.DataFrame(columns=primary_df.columns)
        empty.index.name = "date"
        result = splice(primary_df, empty)
        pd.testing.assert_frame_equal(result, primary_df)


# ---------------------------------------------------------------------------
# Edge case: zero backfill value at splice point
# ---------------------------------------------------------------------------


class TestSpliceZeroBackfill:
    def test_zero_backfill_does_not_raise(self, primary_df):
        """
        If the backfill adj_close is 0 at the splice point, splice() should
        emit a warning and skip ratio adjustment rather than raising ZeroDivisionError.
        """
        backfill = make_daily_prices(
            "VFINX", "2018-01-02", "2020-03-31", start_price=0.0
        )
        # All prices are 0 — splice point value will be 0
        result = splice(primary_df, backfill)
        assert not result.empty

    def test_zero_backfill_primary_values_preserved(self, primary_df):
        backfill = make_daily_prices(
            "VFINX", "2018-01-02", "2020-03-31", start_price=0.0
        )
        result = splice(primary_df, backfill)
        primary_slice = result.loc[result.index >= primary_df.index.min(), "adj_close"]
        pd.testing.assert_series_equal(
            primary_slice,
            primary_df["adj_close"],
            check_names=False,
        )


# ---------------------------------------------------------------------------
# Ratio correctness: explicit numerical verification
# ---------------------------------------------------------------------------


class TestSpliceRatioCorrectness:
    def test_ratio_scales_all_backfill_values(self):
        """
        If primary starts at 200 and backfill starts at 100 at the splice point,
        all backfill adj_close values should be doubled.
        """
        # Primary: starts 2020-01-02 at 200
        primary = make_daily_prices(
            "SPY", "2020-01-02", "2020-06-30", start_price=200.0, step=0.0
        )
        # Backfill: ends 2020-01-31, starts at 100 everywhere
        backfill = make_daily_prices(
            "VFINX", "2019-01-02", "2020-01-31", start_price=100.0, step=0.0
        )

        result = splice(primary, backfill)

        # ratio = 200 / 100 = 2.0
        # All backfill tail rows should have adj_close ≈ 200
        tail = result.loc[result.index < primary.index.min()]
        import numpy as np

        assert np.allclose(tail["adj_close"].values, 200.0)
