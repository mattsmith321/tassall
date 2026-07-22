"""
tests/market_data/test_coverage.py

Unit tests for tassall.market_data.market_data._check_coverage and
tassall.market_data.DataCoverageError.

All tests use synthetic monthly price DataFrames — no network calls, no disk I/O.

Coverage rules under test:
  - Clean data (no gaps) → empty list returned
  - Trailing gap  → CoverageGap(gap_type="trailing") appended
  - Leading gap   → CoverageGap(gap_type="leading") appended
  - Both gaps on same ticker → two CoverageGap entries
  - Small internal gap (≤ threshold) → no raise, not in gap list
  - Large internal gap (> threshold) → DataCoverageError raised
  - Benchmark / risk-free tickers → excluded from check
  - Model.tickers (ASSET/PORTFOLIO traded list) → included in check
  - ME frequency-aware month comparison: model.start_date on the 1st,
    price index at month-end → no false-positive leading gap
  - Ticker absent from price matrix → skipped silently
  - No valid rows within window → leading AND trailing gaps reported
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from tassall.contracts import Model, TickerConfig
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


# ---------------------------------------------------------------------------
# Leading gaps
# ---------------------------------------------------------------------------


class TestLeadingGap:
    def test_leading_gap_detected(self):
        """Ticker data starts after model.start_date → CoverageGap(leading)."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        # SPY: full; IEF: first 6 months NaN, data starts at month 7
        ief = [float("nan")] * 6 + list(range(18))
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        leading = [g for g in gaps if g.gap_type == "leading"]
        assert len(leading) == 1
        assert leading[0].ticker == "IEF"

    def test_leading_gap_data_start_is_correct(self):
        """CoverageGap.data_start should be the first non-NaN date."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = [float("nan")] * 6 + list(range(18))
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        leading = [g for g in gaps if g.gap_type == "leading" and g.ticker == "IEF"]
        assert len(leading) == 1
        assert leading[0].data_start == date(1998, 7, 31)
        assert leading[0].window_start == date(1998, 1, 1)

    def test_leading_gap_does_not_raise(self):
        """Leading gaps are warnings, not errors — must not raise."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        ief = [float("nan")] * 6 + list(range(18))
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        assert any(g.gap_type == "leading" for g in gaps)


# ---------------------------------------------------------------------------
# Both leading and trailing on same ticker
# ---------------------------------------------------------------------------


class TestBothGaps:
    def test_ticker_with_both_gaps(self):
        """Ticker with NaN at start and end → one leading + one trailing gap."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        # IEF: NaN first 3 months, valid middle 18, NaN last 3
        ief = [float("nan")] * 3 + list(range(18)) + [float("nan")] * 3
        prices = pd.DataFrame({"SPY": range(24), "IEF": ief}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["IEF"]
        )
        gaps = _check_coverage(prices, model)
        ief_gaps = [g for g in gaps if g.ticker == "IEF"]
        gap_types = {g.gap_type for g in ief_gaps}
        assert "leading" in gap_types
        assert "trailing" in gap_types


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
    """W-* leading/trailing comparisons work at ISO-week granularity."""

    def test_no_false_leading_gap_same_iso_week(self):
        """start_date Mon 2018-01-01 (ISO week 1); first data Fri 2018-01-05
        (same ISO week) — must not flag a leading gap."""
        idx = pd.date_range("2018-01-05", periods=26, freq="W-FRI")
        prices = pd.DataFrame({"SPY": range(26), "IEF": range(26)}, index=idx)
        model = _model(start=date(2018, 1, 1), end=date(2018, 6, 29), freq="W-FRI")
        gaps = _check_coverage(prices, model)
        assert gaps == []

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
    def test_asset_model_leading_gap_detected(self):
        """Single-asset model whose fund starts late: previously escaped the
        check entirely (Model.tickers was not in the universe set)."""
        idx = pd.date_range("1998-01-31", periods=24, freq="ME")
        gsg = [float("nan")] * 12 + list(range(12))  # data starts 1999-01
        prices = pd.DataFrame({"GSG": gsg, "BENCH": range(24)}, index=idx)
        model = _asset_model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), tickers=["GSG"]
        )
        gaps = _check_coverage(prices, model)
        assert [g.gap_type for g in gaps if g.ticker == "GSG"] == ["leading"]
        assert gaps[0].data_start == date(1999, 1, 31)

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
        assert all(g.ticker == "B" for g in gaps)
        assert [g.gap_type for g in gaps] == ["leading"]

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

    def test_all_nan_ticker_within_window_reports_both_gaps(self):
        """A ticker with no valid rows in the window is short at BOTH edges —
        it must emit a leading and a trailing gap (so both date columns flag)."""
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
        assert ief_types == {"leading", "trailing"}

    def test_warmup_only_ticker_reports_actual_data_range(self):
        """A ticker whose data lives entirely in the warmup region (before
        start_date) emits both gaps carrying its real data range."""
        idx = pd.date_range("1997-01-31", periods=36, freq="ME")
        # DEAD has data only for 1997 (12 warmup months), NaN afterwards
        dead = list(range(12)) + [float("nan")] * 24
        prices = pd.DataFrame({"SPY": range(36), "DEAD": dead}, index=idx)
        model = _model(
            start=date(1998, 1, 1), end=date(1999, 12, 31), defensive=["DEAD"]
        )
        gaps = [g for g in _check_coverage(prices, model) if g.ticker == "DEAD"]
        assert {g.gap_type for g in gaps} == {"leading", "trailing"}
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
        valid_types = {"leading", "trailing", "internal"}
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
