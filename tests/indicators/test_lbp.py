"""
tests/indicators/test_lbp.py

Unit tests for tassall.indicators.lbp.

Tests are organised into classes that mirror the decision table:

  TestFrequencyMatrix        — one row per allowed (native, unit, trading) combo,
                               shape AND value assertions
  TestTickerScope            — POSSESSION / OFFENSIVE / DEFENSIVE ticker filtering
  TestWeightedPerf           — PERF mode accumulation and output
  TestWeightedRank           — RANK mode accumulation, exact weighted-rank values
  TestTieBreaking            — break_ranking_ties() unit tests + end-to-end tie
  TestMultiPeriod            — mixed units within one LBP (e.g. 30D + 6M)
  TestComputePeriodPerf      — frequency-matrix internals incl. the BME
                               weekend-month-end regression guard
  TestEdgeCases              — single ticker, missing ticker, warmup NaN

(Availability-mask behavior is tested at the IndicatorLayer level in
test_indicators.py.)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    LbpConfig,
    Model,
    PriceData,
    TaaConfig,
    TickerConfig,
    Universe,
)
from tassall.indicators.indicators import IndicatorLayer
from tassall.indicators.lbp import (
    _break_ranking_ties,
    _compute_period_perf,
    _resolve_ticker_scope,
    compute_lbp,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def make_monthly_prices(
    tickers: list[str],
    n_months: int = 36,
    start: str = "2015-01-31",
    base: float = 100.0,
    step: float = 1.0,
) -> pd.DataFrame:
    """Synthetic month-end price DataFrame — linearly increasing."""
    idx = pd.date_range(start, periods=n_months, freq="ME")
    data = {
        t: [base + (i + j * 10) * step for i in range(n_months)]
        for j, t in enumerate(tickers)
    }
    return pd.DataFrame(data, index=idx)


def make_monthly_price_data(
    tickers: list[str],
    n_months: int = 36,
    start: str = "2015-01-31",
) -> PriceData:
    """Synthetic month-end PriceData — wraps make_monthly_prices."""

    prices = make_monthly_prices(tickers, n_months=n_months, start=start)
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=pd.DataFrame(True, index=prices.index, columns=tickers),
        date_range=(prices.index[0].date(), prices.index[-1].date()),
        tickers=tickers,
        source_frequencies={t: "ME" for t in tickers},
    )


def make_daily_prices(
    tickers: list[str],
    n_days: int = 500,
    start: str = "2015-01-02",
    base: float = 100.0,
    step: float = 0.5,
) -> pd.DataFrame:
    """Synthetic business-day price DataFrame — linearly increasing."""
    idx = pd.date_range(start, periods=n_days, freq="B")
    data = {
        t: [base + (i + j * 100) * step for i in range(n_days)]
        for j, t in enumerate(tickers)
    }
    return pd.DataFrame(data, index=idx)


def make_model(
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    possession: list[str] | None = None,
    risk_free: str = "CASH",
    lbp_lengths: list[int] | None = None,
    lbp_units: list[str] | None = None,
    lbp_weights: list[int] | None = None,
    lbp_weighting: str = "PERF",
    trading_frequency: str = "ME",
) -> Model:
    def tcs(tickers: list[str]) -> list[TickerConfig]:
        return [TickerConfig(ticker=t, source="YF") for t in tickers]

    lengths = lbp_lengths or [12]
    units = lbp_units or ["M"]
    weights = lbp_weights or [100]

    lbp_cfg = LbpConfig(
        lengths=lengths, units=units, weights=weights, weighting=lbp_weighting
    )
    taa = TaaConfig(default_lbp=lbp_cfg)

    return Model(
        name="test",
        description="",
        strategy="XDM",
        offensive_tickers=tcs(offensive or ["SPY", "EFA"]),
        defensive_tickers=tcs(defensive or ["IEF"]),
        possession_tickers=tcs(possession or []),
        risk_free_ticker=TickerConfig(ticker=risk_free, source="YF"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        trading_frequency=trading_frequency,
        indicators=["LBP"],
        taa_config=taa,
        warmup_periods=max(lengths),
    )


def _lbp(prices, model: Model, universe: Universe, source_frequency: str):
    """Convenience wrapper: extract LbpConfig from model and call compute_lbp."""
    config = model.taa_config.lbp(universe)
    return compute_lbp(
        prices,
        config,
        universe,
        model,
        source_frequency=source_frequency,
        trading_frequency=model.trading_frequency,
    )


# ---------------------------------------------------------------------------
# TestFrequencyMatrix — one test per allowed row in the decided matrix
# ---------------------------------------------------------------------------


class TestFrequencyMatrix:
    def test_ME_M_ME_row(self):
        """ME/M/ME: resample ME → pct_change(N) → output at ME dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            trading_frequency="ME",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        # Output indexed at month-end
        assert result.index.freqstr in ("ME", "M") or all(
            d == (d + pd.offsets.MonthEnd(0)) for d in result.index
        )
        # Should have scores for offensive tickers only
        assert set(result.columns) == {"SPY", "EFA"}
        # No values in warmup window (first 12 rows are NaN from pct_change)
        assert result.iloc[:12].isna().all().all()
        assert result.iloc[12:].notna().all().all()

    def test_D_M_ME_row(self):
        """D/M/ME: daily prices → resample ME → pct_change(N) → output at ME dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=600)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            trading_frequency="ME",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        # Output should be at month-end dates
        assert all(d == (d + pd.offsets.MonthEnd(0)) for d in result.index)
        assert set(result.columns) == {"SPY", "EFA"}

    def test_D_M_W_row(self):
        """D/M/W: pct_change(N*21) on daily → resample W-FRI → output at weekly dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=600)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            trading_frequency="W-FRI",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        # Output should be at Friday dates
        assert all(d.weekday() == 4 for d in result.index)  # 4 = Friday
        assert set(result.columns) == {"SPY", "EFA"}
        # Values: the ×21 approximation end-to-end — 12M → pct_change(252)
        expected = prices[["SPY", "EFA"]].pct_change(12 * 21).resample("W-FRI").last()
        common = result.dropna().index.intersection(expected.dropna().index)
        assert len(common) > 0
        assert np.allclose(
            result.loc[common].values, expected.loc[common, ["SPY", "EFA"]].values
        )

    def test_D_D_ME_row(self):
        """D/D/ME: pct_change(N days) on daily → resample ME → output at ME dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=600)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[252],
            lbp_units=["D"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            trading_frequency="ME",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        assert all(d == (d + pd.offsets.MonthEnd(0)) for d in result.index)
        assert set(result.columns) == {"SPY", "EFA"}
        # Values: 252-trading-day return resampled to month-end
        expected = prices[["SPY", "EFA"]].pct_change(252).resample("ME").last()
        common = result.dropna().index.intersection(expected.dropna().index)
        assert len(common) > 0
        assert np.allclose(
            result.loc[common].values, expected.loc[common, ["SPY", "EFA"]].values
        )

    def test_D_D_W_row(self):
        """D/D/W: pct_change(N days) on daily → resample W-FRI → output at weekly dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=600)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[5],
            lbp_units=["D"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            trading_frequency="W-FRI",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        assert all(d.weekday() == 4 for d in result.index)
        assert set(result.columns) == {"SPY", "EFA"}


# ---------------------------------------------------------------------------
# TestTickerScope
# ---------------------------------------------------------------------------


class TestTickerScope:
    def test_possession_output_includes_risk_free_no_possession_tickers(self):
        """POSSESSION with empty possession_tickers: output = risk_free + offensive."""
        model = make_model(offensive=["SPY", "EFA"], possession=[], risk_free="CASH")
        compute_tickers, output_tickers = _resolve_ticker_scope(
            model, Universe.POSSESSION
        )
        assert "CASH" in output_tickers
        assert "SPY" in output_tickers
        assert "EFA" in output_tickers

    def test_possession_output_includes_risk_free_with_possession_tickers(self):
        """POSSESSION with possession_tickers: output = risk_free + possession."""
        model = make_model(
            offensive=["SPY", "EFA"],
            possession=["VTI"],
            risk_free="CASH",
        )
        _, output_tickers = _resolve_ticker_scope(model, Universe.POSSESSION)
        assert "CASH" in output_tickers
        assert "VTI" in output_tickers
        # offensive tickers should NOT be in output for POSSESSION when possession defined
        assert "SPY" not in output_tickers
        assert "EFA" not in output_tickers

    def test_possession_compute_set_always_includes_offensive(self):
        """POSSESSION compute set always includes offensive for scoring context."""
        model = make_model(
            offensive=["SPY", "EFA"],
            possession=["VTI"],
            risk_free="CASH",
        )
        compute_tickers, _ = _resolve_ticker_scope(model, Universe.POSSESSION)
        assert "SPY" in compute_tickers
        assert "EFA" in compute_tickers

    def test_offensive_output_excludes_risk_free(self):
        """OFFENSIVE output: only offensive tickers, no risk_free."""
        model = make_model(offensive=["SPY", "EFA"], risk_free="CASH")
        _, output_tickers = _resolve_ticker_scope(model, Universe.OFFENSIVE)
        assert "CASH" not in output_tickers
        assert set(output_tickers) == {"SPY", "EFA"}

    def test_offensive_compute_includes_risk_free(self):
        """OFFENSIVE compute set includes risk_free for relative ranking."""
        model = make_model(offensive=["SPY", "EFA"], risk_free="CASH")
        compute_tickers, _ = _resolve_ticker_scope(model, Universe.OFFENSIVE)
        assert "CASH" in compute_tickers

    def test_defensive_compute_and_output_are_defensive_only(self):
        """DEFENSIVE: compute and output both restricted to defensive tickers."""
        model = make_model(
            offensive=["SPY"], defensive=["IEF", "BIL"], risk_free="CASH"
        )
        compute_tickers, output_tickers = _resolve_ticker_scope(
            model, Universe.DEFENSIVE
        )
        assert set(compute_tickers) == {"IEF", "BIL"}
        assert set(output_tickers) == {"IEF", "BIL"}
        assert "CASH" not in compute_tickers
        assert "SPY" not in compute_tickers

    def test_possession_scores_include_risk_free_column(self):
        """End-to-end: POSSESSION output DataFrame has risk_free column."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            possession=[],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
        )
        result = _lbp(prices, model, Universe.POSSESSION, source_frequency="ME")
        assert "CASH" in result.columns

    def test_offensive_scores_exclude_risk_free_column(self):
        """End-to-end: OFFENSIVE output DataFrame does not have risk_free column."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert "CASH" not in result.columns
        assert set(result.columns) == {"SPY", "EFA"}


# ---------------------------------------------------------------------------
# TestWeightedPerf
# ---------------------------------------------------------------------------


class TestWeightedPerf:
    def test_single_period_perf_score_is_pct_change(self):
        """Single 12M period, weight=100 → lbp_score == 12M pct_change at ME dates."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        # Expected: monthly pct_change resampled to ME (no-op since input is already ME)
        expected = prices[["SPY", "EFA"]].pct_change(12).resample("ME").last()
        valid = result.dropna()
        expected_valid = expected.reindex(valid.index).dropna()
        common_idx = valid.index.intersection(expected_valid.index)
        assert np.allclose(
            valid.loc[common_idx].values,
            expected_valid.loc[common_idx].values,
            rtol=1e-5,
        )

    def test_two_period_weighted_perf_accumulation(self):
        """Two periods with explicit weights sum correctly."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[6, 12],
            lbp_units=["M", "M"],
            lbp_weights=[50, 50],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")

        # Manually compute expected
        perf_6 = prices[["SPY", "EFA"]].pct_change(6)
        perf_12 = prices[["SPY", "EFA"]].pct_change(12)
        expected = (perf_6 * 0.5 + perf_12 * 0.5).resample("ME").last()

        valid = result.dropna()
        expected_valid = expected.reindex(valid.index).dropna()
        assert np.allclose(valid.values, expected_valid.values, rtol=1e-6)

    def test_higher_perf_ticker_gets_higher_score(self):
        """Ticker growing faster should have a higher PERF score."""
        idx = pd.date_range("2015-01-31", periods=24, freq="ME")
        # SPY grows faster than EFA
        prices = pd.DataFrame(
            {
                "SPY": [100 + i * 3 for i in range(24)],
                "EFA": [100 + i * 1 for i in range(24)],
                "CASH": [100 + i * 0.1 for i in range(24)],
            },
            index=idx,
        )
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        valid = result.dropna()
        assert (valid["SPY"] > valid["EFA"]).all()


# ---------------------------------------------------------------------------
# TestWeightedRank
# ---------------------------------------------------------------------------


class TestWeightedRank:
    def test_single_period_rank_best_ticker_gets_lowest_score(self):
        """Best performer should get rank=1 (lowest score) in RANK mode."""
        idx = pd.date_range("2015-01-31", periods=24, freq="ME")
        prices = pd.DataFrame(
            {
                "SPY": [100 + i * 3 for i in range(24)],
                "EFA": [100 + i * 1 for i in range(24)],
                "CASH": [100 + i * 0.1 for i in range(24)],
            },
            index=idx,
        )
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="RANK",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        valid = result.dropna()
        # SPY grows fastest → should have lowest (best) rank score
        assert (valid["SPY"] < valid["EFA"]).all()

    def test_multi_length_weighted_rank_exact_values(self):
        """
        Two lookback lengths whose rankings DISAGREE, with unequal weights —
        verify the exact accumulated weighted-rank values.

        Prices (monthly): t0 → t1 → t2
          A1: 100 → 120 → 121     1M @ t2 = +0.833%   2M @ t2 = +21%
          A2: 100 → 102 → 112     1M @ t2 = +9.804%   2M @ t2 = +12%
          RF: 100 → 101 → 102     1M @ t2 = +0.990%   2M @ t2 = +2%

        Ranks at t2 (descending, best=1, over the 3-ticker compute set):
          1M: A2=1, RF=2, A1=3
          2M: A1=1, A2=2, RF=3

        Weights 60/40 →
          A1: 0.6×3 + 0.4×1 = 2.2
          A2: 0.6×1 + 0.4×2 = 1.4
        No tie (1.4 is the unique minimum), so tie-breaking must not fire.
        """
        idx = pd.date_range("2015-01-31", periods=3, freq="ME")
        prices = pd.DataFrame(
            {
                "A1": [100.0, 120.0, 121.0],
                "A2": [100.0, 102.0, 112.0],
                "RF": [100.0, 101.0, 102.0],
            },
            index=idx,
        )
        model = make_model(
            offensive=["A1", "A2"],
            risk_free="RF",
            lbp_lengths=[1, 2],
            lbp_units=["M", "M"],
            lbp_weights=[60, 40],
            lbp_weighting="RANK",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        last = result.iloc[-1]
        assert last["A1"] == pytest.approx(2.2)
        assert last["A2"] == pytest.approx(1.4)

    def test_rank_output_tickers_match_offensive_only(self):
        """RANK mode still only outputs offensive tickers (not risk_free)."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="RANK",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert set(result.columns) == {"SPY", "EFA"}
        assert "CASH" not in result.columns


# ---------------------------------------------------------------------------
# TestTieBreaking
# ---------------------------------------------------------------------------


class TestTieBreaking:
    def _make_rank_df(self, data: dict, index=None) -> pd.DataFrame:
        idx = index or pd.date_range(
            "2020-01-31", periods=len(next(iter(data.values()))), freq="ME"
        )
        return pd.DataFrame(data, index=idx)

    def test_no_ties_returns_unchanged(self):
        """No ties → DataFrame returned unchanged."""
        rankings = self._make_rank_df({"A": [1.0, 1.0], "B": [2.0, 2.0]})
        tie_breaker = self._make_rank_df({"A": [1.0, 1.0], "B": [2.0, 2.0]})
        result = _break_ranking_ties(rankings.copy(), tie_breaker, 0.5)
        assert np.allclose(result.values, rankings.values)

    def test_tie_replaced_with_tiebreaker_value(self):
        """
        When A and B are tied on row 0, they should be replaced
        by their first-period rank × tie_breaker_weight.
        """
        rankings = self._make_rank_df({"A": [1.5, 1.0], "B": [1.5, 2.0]})
        # First period: A ranked 1st, B ranked 2nd
        tie_breaker = self._make_rank_df({"A": [1.0, 1.0], "B": [2.0, 2.0]})
        weight = 0.5
        result = _break_ranking_ties(rankings.copy(), tie_breaker, weight)

        # Row 0: tie → replaced with tie_breaker values × weight
        assert result.loc[result.index[0], "A"] == pytest.approx(1.0 * weight)
        assert result.loc[result.index[0], "B"] == pytest.approx(2.0 * weight)
        # Row 1: no tie → unchanged
        assert result.loc[result.index[1], "A"] == pytest.approx(1.0)
        assert result.loc[result.index[1], "B"] == pytest.approx(2.0)

    def test_partial_tie_only_tied_rows_affected(self):
        """Only rows with actual ties are modified."""
        rankings = self._make_rank_df(
            {
                "A": [1.5, 1.0, 1.5],
                "B": [1.5, 2.0, 2.0],
            }
        )
        tie_breaker = self._make_rank_df(
            {
                "A": [1.0, 1.0, 1.0],
                "B": [2.0, 2.0, 2.0],
            }
        )
        result = _break_ranking_ties(rankings.copy(), tie_breaker, 0.5)
        # Row 1 has no tie — must be unchanged
        assert result.iloc[1]["A"] == pytest.approx(1.0)
        assert result.iloc[1]["B"] == pytest.approx(2.0)

    def test_three_way_tie_all_replaced(self):
        """Three-way tie: all three tickers get tiebreaker values."""
        rankings = self._make_rank_df({"A": [1.5], "B": [1.5], "C": [1.5]})
        tie_breaker = self._make_rank_df({"A": [1.0], "B": [2.0], "C": [3.0]})
        result = _break_ranking_ties(rankings.copy(), tie_breaker, 0.5)
        assert result.iloc[0]["A"] == pytest.approx(0.5)
        assert result.iloc[0]["B"] == pytest.approx(1.0)
        assert result.iloc[0]["C"] == pytest.approx(1.5)

    def test_tie_broken_end_to_end_through_compute_lbp(self):
        """
        A weighted-rank tie constructed through the public compute_lbp path.

        Prices (monthly): t0 → t1 → t2, weights 50/50:
          A: 100 → 100 → 110     1M: +10%   (rank 1)   2M: +10%    (rank 2)
          B: 100 → 110 → 115.5   1M: +5%    (rank 2)   2M: +15.5%  (rank 1)
          RF: 100 → 100.05 → 100.15  (always rank 3)

        Weighted: A = 0.5×1 + 0.5×2 = 1.5, B = 0.5×2 + 0.5×1 = 1.5 → tie.
        Tie-break replaces both with first-period rank × 0.5:
          A → 1 × 0.5 = 0.5,  B → 2 × 0.5 = 1.0.
        """
        idx = pd.date_range("2015-01-31", periods=3, freq="ME")
        prices = pd.DataFrame(
            {
                "A": [100.0, 100.0, 110.0],
                "B": [100.0, 110.0, 115.5],
                "RF": [100.0, 100.05, 100.15],
            },
            index=idx,
        )
        model = make_model(
            offensive=["A", "B"],
            risk_free="RF",
            lbp_lengths=[1, 2],
            lbp_units=["M", "M"],
            lbp_weights=[50, 50],
            lbp_weighting="RANK",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        last = result.iloc[-1]
        assert last["A"] == pytest.approx(0.5)
        assert last["B"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# TestMultiPeriod — mixed D and M units in one LBP
# ---------------------------------------------------------------------------


class TestMultiPeriod:
    def test_mixed_D_M_units_ME_trading(self):
        """
        Mixed-unit LBP (30D + 12M), trading=ME.
        Both periods computed on daily prices; M period resampled first.
        Result should have month-end index.
        """
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=800)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[30, 12],
            lbp_units=["D", "M"],
            lbp_weights=[50, 50],
            lbp_weighting="PERF",
            trading_frequency="ME",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        assert all(d == (d + pd.offsets.MonthEnd(0)) for d in result.index)
        assert set(result.columns) == {"SPY", "EFA"}

    def test_mixed_D_M_units_W_trading(self):
        """
        Mixed-unit LBP (30D + 12M), trading=W-FRI.
        M unit uses *21 approximation on daily prices.
        Result should have Friday index.
        """
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=800)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[30, 12],
            lbp_units=["D", "M"],
            lbp_weights=[50, 50],
            lbp_weighting="PERF",
            trading_frequency="W-FRI",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        assert all(d.weekday() == 4 for d in result.index)
        assert set(result.columns) == {"SPY", "EFA"}

    def test_four_period_lbp_like_pv_model(self):
        """
        Exercises the kind of four-period LBP seen in real PV models
        (30D 60D 6M 250D, weights 29/27/23/21, trading=ME).
        Mainly verifies no errors and correct output shape.
        """
        tickers = ["SPY", "EFA", "EEM", "CASH"]
        prices = make_daily_prices(tickers, n_days=1200)
        model = make_model(
            offensive=["SPY", "EFA", "EEM"],
            risk_free="CASH",
            lbp_lengths=[30, 60, 6, 250],
            lbp_units=["D", "D", "M", "D"],
            lbp_weights=[29, 27, 23, 21],
            lbp_weighting="RANK",
            trading_frequency="ME",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        assert set(result.columns) == {"SPY", "EFA", "EEM"}
        # Valid rows should sum to something (not all NaN)
        assert result.dropna().shape[0] > 0


# ---------------------------------------------------------------------------
# TestComputePeriodPerf — internal function unit tests
# ---------------------------------------------------------------------------


class TestComputePeriodPerf:
    def test_M_unit_non_sub_monthly_returns_original_index(self):
        """
        Unit=M, trading=ME → result has the SAME index as input prices.
        (Internal monthly resample is done and then reindexed back to daily
        so that mixed-unit accumulation works safely.)
        """
        tickers = ["SPY", "CASH"]
        prices = make_daily_prices(tickers, n_days=400)
        result = _compute_period_perf(prices, 3, "M", "D", "ME")
        assert result.index.equals(prices.index)

    def test_M_unit_non_sub_monthly_values_are_monthly_returns(self):
        """
        Unit=M, trading=ME → at each month-end anchor date the value equals
        the true calendar-month pct_change for that month.

        The result is daily-indexed (ffilled from month-end values). We verify
        by checking values at the actual month-end anchor dates that exist in
        the daily price index — NOT by resampling with .last(), which would
        pick up ffilled values from prior months on months where the last
        business day precedes the last calendar day.
        """
        tickers = ["SPY", "CASH"]
        prices = make_daily_prices(tickers, n_days=400)
        result = _compute_period_perf(prices, 3, "M", "D", "ME")

        monthly_prices = prices.resample("ME").last()
        expected = monthly_prices.pct_change(3)

        # Only check dates that are actual month-end anchor points
        anchor_dates = monthly_prices.index.intersection(result.index)
        assert np.allclose(
            result.loc[anchor_dates].values,
            expected.loc[anchor_dates].values,
            equal_nan=True,
        )

    def test_M_unit_sub_monthly_trading_uses_21x_multiplier(self):
        """Unit=M, trading=W-FRI, native=D → pct_change(N*21) on daily prices."""
        tickers = ["SPY", "CASH"]
        prices = make_daily_prices(tickers, n_days=400)
        result_weekly = _compute_period_perf(prices, 3, "M", "D", "W-FRI")
        result_direct = prices.pct_change(3 * 21)
        assert result_weekly.index.equals(result_direct.index)
        assert np.allclose(result_weekly.values, result_direct.values, equal_nan=True)

    def test_D_unit_uses_direct_pct_change(self):
        """Unit=D → pct_change(N) on daily prices regardless of trading frequency."""
        tickers = ["SPY", "CASH"]
        prices = make_daily_prices(tickers, n_days=300)
        result = _compute_period_perf(prices, 30, "D", "D", "ME")
        expected = prices.pct_change(30)
        assert np.allclose(result.values, expected.values, equal_nan=True)

    def test_mixed_D_and_M_units_can_be_accumulated(self):
        """
        The critical mixed-unit property: a D-unit result and an M-unit result
        can be added together without index misalignment.
        Both must have the same index as the input prices.
        """
        tickers = ["SPY", "CASH"]
        prices = make_daily_prices(tickers, n_days=400)
        perf_D = _compute_period_perf(prices, 30, "D", "D", "ME")
        perf_M = _compute_period_perf(prices, 12, "M", "D", "ME")
        # Both must have same index as prices — safe to add
        assert perf_D.index.equals(prices.index)
        assert perf_M.index.equals(prices.index)
        combined = perf_D * 0.5 + perf_M * 0.5
        assert combined.index.equals(prices.index)

    def test_unknown_unit_raises(self):
        """Unknown unit → ValueError."""
        tickers = ["SPY"]
        prices = make_daily_prices(tickers, n_days=100)
        with pytest.raises(ValueError, match="Unknown LBP unit"):
            _compute_period_perf(prices, 5, "W", "D", "ME")

    def test_weekend_month_end_carries_current_month_return(self):
        """
        BME regression guard (the 29%-of-months off-by-one bug).

        October 2009 ends on a Saturday, so the calendar month-end
        (2009-10-31) does not exist in a trading-day index. With the buggy
        resample("ME"), October's return could never land back on the daily
        index — ffill propagated SEPTEMBER's return through all of October.

        The fix (resample("BME")) anchors on the last business day. This
        test asserts the value on Friday 2009-10-30 is October's own
        one-month return, computed independently from raw prices at the two
        month-end business days. It fails under resample("ME").
        """
        idx = pd.date_range("2009-01-02", "2009-12-31", freq="B")
        n = len(idx)
        prices = pd.DataFrame(
            {"SPY": [100.0 + i for i in range(n)]},
            index=idx,
        )
        result = _compute_period_perf(prices, 1, "M", "D", "ME")

        sep_end = pd.Timestamp("2009-09-30")  # Wednesday
        oct_end = pd.Timestamp("2009-10-30")  # Friday — 10-31 is a Saturday
        aug_end = pd.Timestamp("2009-08-31")  # Monday

        expected_oct = prices.loc[oct_end, "SPY"] / prices.loc[sep_end, "SPY"] - 1
        stale_sep = prices.loc[sep_end, "SPY"] / prices.loc[aug_end, "SPY"] - 1

        actual = result.loc[oct_end, "SPY"]
        assert actual == pytest.approx(expected_oct), (
            "Value at the last business day of October must be October's "
            "return — a stale September value means the ME/BME bug is back"
        )
        assert actual != pytest.approx(stale_sep)


# ---------------------------------------------------------------------------
# TestEdgeCases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    def test_single_ticker_offensive(self):
        """Single offensive ticker — no ranking needed, still returns a score."""
        tickers = ["SPY", "CASH"]
        prices = make_monthly_prices(tickers, n_months=24)
        model = make_model(
            offensive=["SPY"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert list(result.columns) == ["SPY"]
        assert result.dropna().shape[0] > 0

    def test_single_defensive_ticker(self):
        """Single defensive ticker — compute and output are the same."""
        tickers = ["IEF"]
        prices = make_monthly_prices(tickers, n_months=24)
        model = make_model(
            defensive=["IEF"],
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.DEFENSIVE, source_frequency="ME")
        assert list(result.columns) == ["IEF"]

    def test_warmup_rows_are_nan(self):
        """First N rows (=max lookback) should be NaN due to pct_change."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert result.iloc[:12].isna().all().all()
        assert result.iloc[12:].notna().all().all()

    def test_output_index_is_datetime(self):
        """Output index must be DatetimeIndex."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_monthly_prices(tickers, n_months=24)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert isinstance(result.index, pd.DatetimeIndex)

    def test_model_ticker_missing_from_prices_is_skipped(self):
        """An offensive ticker absent from the price matrix produces no
        column and no crash — availability/coverage handle it upstream."""
        tickers = ["SPY", "CASH"]  # EFA deliberately missing
        prices = make_monthly_prices(tickers, n_months=24)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
        )
        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")
        assert list(result.columns) == ["SPY"]
        assert result["SPY"].dropna().shape[0] > 0


# ---------------------------------------------------------------------------
# TestPerUniverseLBPOverrides
# ---------------------------------------------------------------------------


class TestPerUniverseLBPOverrides:
    """Verify that per-universe LBP parameters are used when specified."""

    def _make_model_with_overrides(self) -> Model:
        """Model where possession uses 13612W and offensive uses 12M only."""

        def tcs(tickers):
            return [TickerConfig(ticker=t, source="YF") for t in tickers]

        default_lbp = LbpConfig(
            lengths=[12], units=["M"], weights=[100], weighting="PERF"
        )
        possession_lbp = LbpConfig(
            lengths=[1, 3, 6, 12],
            units=["M", "M", "M", "M"],
            weights=[63, 21, 11, 5],
            weighting="PERF",
        )
        offensive_lbp = LbpConfig(
            lengths=[12], units=["M"], weights=[100], weighting="PERF"
        )

        taa = TaaConfig(
            default_lbp=default_lbp,
            possession_lbp=possession_lbp,
            offensive_lbp=offensive_lbp,
        )
        return Model(
            name="test-overrides",
            description="",
            strategy="BAA",
            offensive_tickers=tcs(["SPY", "EFA", "IEF", "GLD", "QQQ"]),
            defensive_tickers=tcs(["IEF", "BIL"]),
            possession_tickers=tcs(["VWO", "BND"]),
            risk_free_ticker=TickerConfig(ticker="CASH", source="YF"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
            trading_frequency="ME",
            indicators=["LBP"],
            taa_config=taa,
            warmup_periods=12,
        )

    def test_possession_uses_override_parameters(self):
        """Possession universe uses 13612W, not model-level 12M default."""
        tickers = ["VWO", "BND", "SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result = _lbp(prices, model, Universe.POSSESSION, source_frequency="ME")

        # With 13612W, the score is a weighted blend — it will differ from
        # the simple 12M return. Verify score is computed (non-NaN after warmup)
        # and that it differs from a pure 12M computation.
        pure_12m = prices[["VWO", "BND", "CASH"]].pct_change(12).resample("ME").last()
        valid_idx = result.dropna().index

        # The 13612W score includes 1M, 3M, 6M, 12M components —
        # it must differ from pure 12M (given non-flat prices)
        assert not np.allclose(
            result.loc[valid_idx].values,
            pure_12m.reindex(valid_idx).values,
            rtol=1e-6,
        ), "Possession scores should use 13612W, not pure 12M"

    def test_offensive_uses_override_parameters(self):
        """Offensive universe uses its own override when specified."""
        tickers = ["SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")

        # Offensive uses 12M only — should match pure 12M pct_change
        offensive_tickers = ["SPY", "EFA", "IEF", "GLD", "QQQ"]
        pure_12m = prices[offensive_tickers].pct_change(12).resample("ME").last()
        valid_idx = result.dropna().index
        common_idx = valid_idx.intersection(pure_12m.dropna().index)

        assert np.allclose(
            result.loc[common_idx].values,
            pure_12m.loc[common_idx].values,
            rtol=1e-5,
        ), "Offensive scores should use 12M (override matches default here)"

    def test_defensive_inherits_model_default(self):
        """Defensive universe inherits model-level default when no override set."""
        tickers = ["IEF", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result_defensive = _lbp(
            prices, model, Universe.DEFENSIVE, source_frequency="ME"
        )
        # Defensive has no override — must use model-level 12M default
        pure_12m = prices[["IEF", "BIL"]].pct_change(12).resample("ME").last()
        valid_idx = result_defensive.dropna().index
        common_idx = valid_idx.intersection(pure_12m.dropna().index)

        assert np.allclose(
            result_defensive.loc[common_idx].values,
            pure_12m.loc[common_idx].values,
            rtol=1e-5,
        )

    def test_no_override_falls_back_to_model_default(self):
        """When no per-universe overrides are set, all universes use model default."""
        model = make_model(
            offensive=["SPY", "EFA"],
            defensive=["IEF"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
        )
        for universe in Universe:
            cfg = model.taa_config.lbp(universe)
            assert cfg.lengths == [12]
            assert cfg.units == ["M"]
            assert cfg.weights == [100]
            assert cfg.weighting == "PERF"

    def test_end_to_end_indicator_layer_uses_overrides(self):
        """IndicatorLayer.compute() respects per-universe overrides end-to-end."""
        tickers = ["VWO", "BND", "SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices_df = make_monthly_prices(tickers, n_months=36)
        prices = make_monthly_price_data(tickers, n_months=36)

        model = self._make_model_with_overrides()
        layer = IndicatorLayer()
        indicators = layer.compute(prices, model)

        # Possession scores exist and are non-trivially different from 12M return
        poss_df = indicators.by_universe[Universe.POSSESSION.value]
        poss_scores = poss_df.xs("lbp_score", axis=1, level=1)
        pure_12m = (
            prices_df[["VWO", "BND", "CASH"]].pct_change(12).resample("ME").last()
        )
        valid = poss_scores.dropna()
        assert not valid.empty
        assert not np.allclose(
            valid.values,
            pure_12m.reindex(valid.index).values,
            rtol=1e-6,
        )
