"""
tests/market_data/test_coverage.py

Unit tests for tassall.market_data.market_data._check_coverage and
tassall.market_data.DataCoverageError.

All tests use synthetic monthly price DataFrames — no network calls, no disk I/O.

Coverage rules under test:
  - Clean data (no gaps) → empty list returned
  - Trailing gap  → CoverageGap(gap_type="trailing") appended
  - Leading gaps are not produced by Market Data
  - Small internal gap (≤ threshold) → no raise, not in gap list
  - Large internal gap (> threshold) → DataCoverageError raised
  - Benchmark / risk-free tickers → excluded from check
  - Model.tickers (ASSET/PORTFOLIO traded list) → included in check
  - Ticker absent from price matrix → skipped silently
  - No valid rows within window → trailing gap reported
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from tassall.contracts import CoverageGap, Model, TickerConfig
from tassall.market_data import DataCoverageError
from tassall.market_data.market_data import _check_coverage

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _tc(ticker: str) -> TickerConfig:
    return TickerConfig(ticker=ticker, source="YF")


def _model(
    start: date,
    end: date,
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    possession: list[str] | None = None,
    freq: str = "ME",
) -> Model:
    from tassall.contracts import LbpConfig, TaaConfig

    return Model(
        name="cov_test",
        description="",
        strategy="XDM",
        start_date=start,
        end_date=end,
        trading_frequency=freq,
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100])
        ),
        offensive_tickers=[_tc(t) for t in (offensive or ["SPY"])],
        defensive_tickers=[_tc(t) for t in (defensive or ["IEF"])],
        possession_tickers=[_tc(t) for t in (possession or [])],
        risk_free_ticker=_tc("CASH"),
        benchmark_ticker=_tc("BENCH"),
    )


def _asset_model(
    start: date, end: date, tickers: list[str], strategy: str = "ASSET"
) -> Model:
    """ASSET/PORTFOLIO-shaped Model — traded list on Model.tickers, empty
    universe lists."""
    return Model(
        name="cov_asset_test",
        description="",
        strategy=strategy,
        start_date=start,
        end_date=end,
        trading_frequency="ME",
        tickers=[_tc(t) for t in tickers],
        risk_free_ticker=_tc("CASH"),
        benchmark_ticker=_tc("BENCH"),
    )


# ---------------------------------------------------------------------------
# Clean data — no gaps
# ---------------------------------------------------------------------------


class TestCleanData:
    def test_no_gaps_returns_empty_list(self):
        """Full coverage for all universe tickers → no CoverageGap returned."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame(
            {"SPY": range(24), "IEF": range(24), "CASH": range(24), "BENCH": range(24)},
            index=idx,
        )
        model = _model(start=date(1998, 1, 1), end=date(1999, 12, 31))
        gaps = _check_coverage(prices, model)
        assert gaps == []

    def test_me_convention_no_false_positive_leading(self):
        """
        model.start_date=1998-01-01 but ME index starts at 1998-01-31.
        Month-aware comparison must NOT flag this as a leading gap.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame({"SPY": range(24), "IEF": range(24)}, index=idx)
        model = _model(start=date(1998, 1, 1), end=date(1999, 12, 31))
        gaps = _check_coverage(prices, model)
        assert gaps == []

    def test_me_convention_no_false_positive_trailing(self):
        """
        model.end_date=1999-12-31 and ME index ends at 1999-12-31.
        Must NOT flag as trailing gap.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame({"SPY": range(24), "IEF": range(24)}, index=idx)
        model = _model(start=date(1998, 1, 1), end=date(1999, 12, 31))
        gaps = _check_coverage(prices, model)
        assert gaps == []


# ---------------------------------------------------------------------------
# Trailing gaps
# ---------------------------------------------------------------------------


class TestTrailingGap:
    def test_trailing_gap_detected(self):
        """Ticker data ends before model.end_date → CoverageGap(trailing)."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        # SPY: full 24 months; IEF: only 12 months, NaN for remaining 12
        spy = list(range(24))
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame({"SPY": spy, "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        trailing = [g for g in gaps if g.gap_type == "trailing"]
        assert len(trailing) == 1
        assert trailing[0].ticker == "IEF"

    def test_trailing_gap_data_end_is_correct(self):
        """CoverageGap.data_end should be the last non-NaN date."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        trailing = [g for g in gaps if g.gap_type == "trailing" and g.ticker == "IEF"]
        assert len(trailing) == 1
        assert trailing[0].data_end == date(1998, 12, 31)
        assert trailing[0].window_end == date(1999, 12, 31)

    def test_trailing_gap_does_not_raise(self):
        """Trailing gaps are warnings, not errors — must not raise."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        # Should not raise — just return gaps list
        gaps = _check_coverage(prices, model)
        assert any(g.gap_type == "trailing" for g in gaps)

    def test_multiple_tickers_trailing(self):
        """Two tickers with trailing gaps → two CoverageGap entries."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        short = list(range(10)) + [float("nan")] * 14
        prices = pd.DataFrame({"SPY": short, "IEF": short}, index=idx)
        model = _model(
            start=date(1998, 1, 1),
            end=date(1999, 12, 31),
            offensive=["SPY"],
            defensive=["IEF"],
        )
        gaps = _check_coverage(prices, model)
        trailing = [g for g in gaps if g.gap_type == "trailing"]
        tickers = {g.ticker for g in trailing}
        assert "SPY" in tickers
        assert "IEF" in tickers


class TestOpenRunFrontier:
    def test_all_tickers_at_same_frontier_are_clean(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame({"SPY": range(6), "IEF": range(6)}, index=idx)
        model = replace(
            _model(start=date(2026, 1, 1), end=date(2026, 12, 31)),
            open_run=True,
        )

        assert _check_coverage(prices, model) == []

    def test_monthly_lag_uses_frontier_as_window_end(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame(
            {"SPY": range(6), "IEF": [*range(5), float("nan")]}, index=idx
        )
        model = replace(
            _model(start=date(2026, 1, 1), end=date(2026, 12, 31)),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert len(gaps) == 1
        assert gaps[0].ticker == "IEF"
        assert gaps[0].data_end == date(2026, 5, 31)
        assert gaps[0].window_end == date(2026, 6, 30)

    def test_weekly_comparison_uses_iso_week_granularity(self):
        idx = pd.DatetimeIndex(
            ["2026-08-07", "2026-08-14", "2026-08-21", "2026-08-27", "2026-08-28"]
        )
        prices = pd.DataFrame(
            {
                "FRONT": range(5),
                "SAME_WEEK": [0, 1, 2, 3, float("nan")],
                "LAG": [0, 1, 2, float("nan"), float("nan")],
            },
            index=idx,
        )
        model = replace(
            _model(
                start=date(2026, 8, 1),
                end=date(2026, 12, 31),
                offensive=["FRONT", "SAME_WEEK"],
                defensive=["LAG"],
                freq="W-FRI",
            ),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert [gap.ticker for gap in gaps] == ["LAG"]
        assert gaps[0].data_end == date(2026, 8, 21)
        assert gaps[0].window_end == date(2026, 8, 28)

    def test_daily_comparison_uses_exact_date(self):
        idx = pd.DatetimeIndex(["2026-08-20", "2026-08-21", "2026-08-24"])
        prices = pd.DataFrame(
            {"FRONT": range(3), "LAG": [0, 1, float("nan")]}, index=idx
        )
        model = replace(
            _model(
                start=date(2026, 8, 20),
                end=date(2026, 12, 31),
                offensive=["FRONT"],
                defensive=["LAG"],
                freq="B",
            ),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert [gap.ticker for gap in gaps] == ["LAG"]
        assert gaps[0].data_end == date(2026, 8, 21)
        assert gaps[0].window_end == date(2026, 8, 24)

    def test_no_valid_ticker_keeps_model_end_date(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame({"SPY": range(6), "EMPTY": [float("nan")] * 6}, index=idx)
        model = replace(
            _model(
                start=date(2026, 1, 1),
                end=date(2026, 12, 31),
                offensive=["SPY"],
                defensive=["EMPTY"],
            ),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert [gap.ticker for gap in gaps] == ["EMPTY"]
        assert gaps[0].window_end == model.end_date

    def test_all_nan_frontier_returns_only_no_valid_records(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame(
            {"SPY": [float("nan")] * 6, "IEF": [float("nan")] * 6}, index=idx
        )
        model = replace(
            _model(start=date(2026, 1, 1), end=date(2026, 12, 31)),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert [gap.ticker for gap in gaps] == ["IEF", "SPY"]
        assert all(gap.window_end == model.end_date for gap in gaps)

    def test_all_absent_frontier_is_clean(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame({"OTHER": range(6)}, index=idx)
        model = replace(
            _model(start=date(2026, 1, 1), end=date(2026, 12, 31)),
            open_run=True,
        )

        assert _check_coverage(prices, model) == []

    def test_valid_single_ticker_is_its_own_frontier(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame({"ONLY": range(6)}, index=idx)
        model = replace(
            _asset_model(
                start=date(2026, 1, 1),
                end=date(2026, 12, 31),
                tickers=["ONLY"],
            ),
            open_run=True,
        )

        assert _check_coverage(prices, model) == []

    def test_absent_ticker_does_not_contribute_to_frontier(self):
        idx = pd.date_range("2026-01-31", periods=6, freq="ME")
        prices = pd.DataFrame(
            {"FRONT": range(6), "LAG": [*range(5), float("nan")]}, index=idx
        )
        model = replace(
            _asset_model(
                start=date(2026, 1, 1),
                end=date(2026, 12, 31),
                tickers=["FRONT", "LAG", "ABSENT"],
            ),
            open_run=True,
        )

        gaps = _check_coverage(prices, model)

        assert [gap.ticker for gap in gaps] == ["LAG"]
        assert gaps[0].window_end == date(2026, 6, 30)


class TestDeterministicCoverageOrder:
    def test_closed_run_mixed_gap_kinds_are_alphabetical(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame(
            {
                "A_EMPTY": [float("nan")] * 24,
                "B_LAG": [*range(12), *([float("nan")] * 12)],
                "C_FULL": range(24),
            },
            index=idx,
        )
        model = _asset_model(
            start=date(1998, 1, 1),
            end=date(1999, 12, 31),
            tickers=["C_FULL", "B_LAG", "A_EMPTY"],
            strategy="PORTFOLIO",
        )

        assert _check_coverage(prices, model) == [
            CoverageGap(
                ticker="A_EMPTY",
                gap_type="trailing",
                data_start=date(1998, 1, 1),
                data_end=date(1998, 1, 1),
                window_start=date(1998, 1, 1),
                window_end=date(1999, 12, 31),
            ),
            CoverageGap(
                ticker="B_LAG",
                gap_type="trailing",
                data_start=date(1998, 1, 31),
                data_end=date(1998, 12, 31),
                window_start=date(1998, 1, 1),
                window_end=date(1999, 12, 31),
            ),
        ]


class TestLeadingRemoved:
    def test_leading_nan_run_produces_no_leading_gap(self):
        """Market Data leaves leading selectability to Simulation."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = [float("nan")] * 6 + list(range(18))
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        assert not any(g.gap_type == "leading" for g in gaps)

    def test_ticker_with_leading_and_trailing_nans_reports_trailing_only(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = [float("nan")] * 3 + list(range(18)) + [float("nan")] * 3
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        assert [g.gap_type for g in gaps if g.ticker == "IEF"] == ["trailing"]


# ---------------------------------------------------------------------------
# Internal gaps
# ---------------------------------------------------------------------------


class TestInternalGaps:
    def test_small_internal_gap_does_not_raise(self):
        """
        One missing month in an ME model = ~31 calendar days.
        Threshold = ceil(31 * 1.5) = 47 days. Should not raise.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(24))
        ief[10] = float("nan")  # single missing month
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        # Must not raise
        gaps = _check_coverage(prices, model)
        # Small internal gap is not reported as a CoverageGap either
        assert all(g.gap_type != "internal" for g in gaps)

    def test_two_month_internal_gap_does_not_raise(self):
        """
        Two consecutive missing months = ~31 calendar days (month-end to month-end).
        Still under the 47-day threshold for ME — must not raise.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(24))
        ief[10] = float("nan")
        ief[11] = float("nan")
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        _check_coverage(prices, model)  # must not raise

    def test_three_month_internal_gap_raises(self):
        """
        Three consecutive missing months = ~61 calendar days > 47-day threshold.
        Must raise DataCoverageError.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(24))
        ief[9] = float("nan")
        ief[10] = float("nan")
        ief[11] = float("nan")
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        with pytest.raises(DataCoverageError, match="IEF"):
            _check_coverage(prices, model)

    def test_error_message_contains_gap_dates(self):
        """DataCoverageError message should identify the ticker and gap bounds."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(24))
        ief[9] = ief[10] = ief[11] = float("nan")
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        with pytest.raises(DataCoverageError) as exc_info:
            _check_coverage(prices, model)
        msg = str(exc_info.value)
        assert "IEF" in msg
        assert "1998" in msg  # gap is in 1998


class TestInternalGapsDailyFrequency:
    """Daily models: threshold = ceil(1 × 1.5) = 2 calendar days."""

    def _daily_prices(self, nan_dates: list[str]) -> pd.DataFrame:
        idx = pd.date_range("2018-01-02", "2018-03-29", freq="B")
        df = pd.DataFrame(
            {
                "SPY": [100.0 + i for i in range(len(idx))],
                "IEF": [100.0 + i for i in range(len(idx))],
            },
            index=idx,
        )
        for d in nan_dates:
            df.loc[pd.Timestamp(d), "IEF"] = float("nan")
        return df

    def test_two_midweek_nan_days_do_not_raise(self):
        """Tue+Wed NaN run = 2 calendar days — not > 2, no raise."""
        prices = self._daily_prices(["2018-01-09", "2018-01-10"])
        model = _model(
            start=date(2018, 1, 2), end=date(2018, 3, 29), defensive=["IEF"], freq="D"
        )
        _check_coverage(prices, model)  # must not raise

    def test_three_midweek_nan_days_raise(self):
        """Tue–Thu NaN run = 3 calendar days > 2 — must raise."""
        prices = self._daily_prices(["2018-01-09", "2018-01-10", "2018-01-11"])
        model = _model(
            start=date(2018, 1, 2), end=date(2018, 3, 29), defensive=["IEF"], freq="D"
        )
        with pytest.raises(DataCoverageError, match="IEF"):
            _check_coverage(prices, model)


class TestInternalGapsWeeklyFrequency:
    """Weekly models: threshold = ceil(7 × 1.5) = 11 calendar days."""

    def _weekly_prices(self, nan_positions: list[int]) -> pd.DataFrame:
        idx = pd.date_range("2018-01-05", periods=26, freq="W-FRI")
        ief = [100.0 + i for i in range(26)]
        for p in nan_positions:
            ief[p] = float("nan")
        return pd.DataFrame(
            {"SPY": [100.0 + i for i in range(26)], "IEF": ief}, index=idx
        )

    def test_two_missing_weeks_do_not_raise(self):
        """Two consecutive NaN Fridays span 8 calendar days ≤ 11 — no raise."""
        prices = self._weekly_prices([10, 11])
        model = _model(
            start=date(2018, 1, 5),
            end=date(2018, 6, 29),
            defensive=["IEF"],
            freq="W-FRI",
        )
        _check_coverage(prices, model)  # must not raise

    def test_three_missing_weeks_raise(self):
        """Three consecutive NaN Fridays span 15 calendar days > 11 — raise."""
        prices = self._weekly_prices([10, 11, 12])
        model = _model(
            start=date(2018, 1, 5),
            end=date(2018, 6, 29),
            defensive=["IEF"],
            freq="W-FRI",
        )
        with pytest.raises(DataCoverageError, match="IEF"):
            _check_coverage(prices, model)


class TestWeeklyConventionAwareness:
    """W-* trailing comparison works at ISO-week granularity."""

    def test_no_false_trailing_gap_same_iso_week(self):
        """end_date Sat 2018-06-30 (ISO week 26); last data Fri 2018-06-29
        (same ISO week) — must not flag a trailing gap."""
        idx = pd.date_range("2018-01-05", periods=26, freq="W-FRI")
        prices = pd.DataFrame({"SPY": range(26), "IEF": range(26)}, index=idx)
        model = _model(start=date(2018, 1, 1), end=date(2018, 6, 30), freq="W-FRI")
        gaps = _check_coverage(prices, model)
        assert gaps == []


# ---------------------------------------------------------------------------
# Benchmark / risk-free exclusion
# ---------------------------------------------------------------------------


class TestExcludedTickers:
    def test_benchmark_gap_not_flagged(self):
        """BENCH is the benchmark ticker — gaps in it must be silently ignored."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        # BENCH has no data at all; SPY and IEF are complete
        prices = pd.DataFrame(
            {
                "SPY": range(24),
                "IEF": range(24),
                "BENCH": [float("nan")] * 24,
            },
            index=idx,
        )
        model = _model(start=date(1998, 1, 1), end=date(1999, 12, 31))
        gaps = _check_coverage(prices, model)
        assert all(g.ticker != "BENCH" for g in gaps)

    def test_risk_free_gap_not_flagged(self):
        """CASH is the risk-free ticker — gaps in it must be silently ignored."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame(
            {
                "SPY": range(24),
                "IEF": range(24),
                "CASH": [float("nan")] * 24,
            },
            index=idx,
        )
        model = _model(start=date(1998, 1, 1), end=date(1999, 12, 31))
        gaps = _check_coverage(prices, model)
        assert all(g.ticker != "CASH" for g in gaps)

    def test_universe_ticker_gap_still_flagged_with_benchmark_present(self):
        """Even when benchmark is present, universe ticker gaps are still detected."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame(
            {
                "SPY": range(24),
                "IEF": ief,
                "BENCH": range(24),
                "CASH": range(24),
            },
            index=idx,
        )
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        assert any(g.ticker == "IEF" for g in gaps)


# ---------------------------------------------------------------------------
# Model.tickers — ASSET/PORTFOLIO traded list (GSG bugfix 2026-07-19)
# ---------------------------------------------------------------------------


class TestModelTickersChecked:
    def test_asset_model_leading_gap_not_produced(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        gsg = [float("nan")] * 12 + list(range(12))  # data starts 1999-01
        prices = pd.DataFrame({"GSG": gsg, "BENCH": range(24)}, index=idx)
        model = _asset_model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), tickers=["GSG"]
        )
        gaps = _check_coverage(prices, model)
        assert gaps == []

    def test_asset_model_trailing_gap_detected(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        gsg = list(range(12)) + [float("nan")] * 12  # data ends 1998-12
        prices = pd.DataFrame({"GSG": gsg, "BENCH": range(24)}, index=idx)
        model = _asset_model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), tickers=["GSG"]
        )
        gaps = _check_coverage(prices, model)
        assert [g.gap_type for g in gaps if g.ticker == "GSG"] == ["trailing"]

    def test_portfolio_model_tickers_all_checked(self):
        """PORTFOLIO models share the Model.tickers path — every traded
        ticker is checked."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        late = [float("nan")] * 6 + list(range(18))
        prices = pd.DataFrame(
            {"A": range(24), "B": late, "BENCH": range(24)}, index=idx
        )
        model = _asset_model(
            start=date(1998, 1, 1),
            end=date(1999, 12, 31),
            tickers=["A", "B"],
            strategy="PORTFOLIO",
        )
        gaps = _check_coverage(prices, model)
        assert gaps == []

    def test_asset_model_full_coverage_clean(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame({"GSG": range(24), "BENCH": range(24)}, index=idx)
        model = _asset_model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), tickers=["GSG"]
        )
        assert _check_coverage(prices, model) == []


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_ticker_not_in_price_matrix_skipped(self):
        """
        A universe ticker absent from the price matrix entirely is skipped
        without raising — the availability mask handles it downstream.
        """
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        # Only SPY in the price matrix; IEF is in the model but not in prices
        prices = pd.DataFrame({"SPY": range(24)}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        # Should not raise; IEF simply produces no gap entry
        gaps = _check_coverage(prices, model)
        assert all(g.ticker != "IEF" for g in gaps)

    def test_all_nan_ticker_within_window_reports_trailing_gap(self):
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        prices = pd.DataFrame(
            {
                "SPY": range(24),
                "IEF": [float("nan")] * 24,
            },
            index=idx,
        )
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        ief_types = {g.gap_type for g in gaps if g.ticker == "IEF"}
        assert ief_types == {"trailing"}

    def test_warmup_only_ticker_reports_actual_data_range(self):
        """A warmup-only ticker's trailing gap carries its real data range."""
        idx = pd.date_range("1997-01-31", periods=36, freq="ME")
        # DEAD has data only for 1997 (12 warmup months), NaN afterwards
        dead = list(range(12)) + [float("nan")] * 24
        prices = pd.DataFrame({"SPY": range(36), "DEAD": dead}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["DEAD"]
        )
        gaps = [g for g in _check_coverage(prices, model) if g.ticker == "DEAD"]
        assert {g.gap_type for g in gaps} == {"trailing"}
        for g in gaps:
            assert g.data_start == date(1997, 1, 31)
            assert g.data_end == date(1997, 12, 31)

    def test_possession_universe_tickers_checked(self):
        """Tickers in the possession universe are also checked."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        poss = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame(
            {
                "POSS": poss,
                "SPY": range(24),
                "IEF": range(24),
            },
            index=idx,
        )
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), possession=["POSS"]
        )
        gaps = _check_coverage(prices, model)
        assert any(g.ticker == "POSS" for g in gaps)

    def test_gap_type_field_values(self):
        """CoverageGap.gap_type is one of the documented string literals."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        valid_types = {"trailing", "internal"}
        for g in gaps:
            assert g.gap_type in valid_types

    def test_coverage_gap_window_fields_match_model(self):
        """CoverageGap.window_start and window_end must match model start/end dates."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = list(range(12)) + [float("nan")] * 12
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        for g in gaps:
            assert g.window_start == date(1998, 1, 1)
            assert g.window_end == date(1999, 12, 31)
