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

from dataclasses import fields, replace
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

import tassall.indicators.lbp as lbp_module
from tassall.allocation.allocation import AllocationLayer
from tassall.analytics.analytics import AnalyticsLayer
from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_OFFENSIVE,
    AllocationSeries,
    BacktestResult,
    IndicatorData,
    LbpConfig,
    MetricsResult,
    Model,
    PriceData,
    RunContext,
    RunSummaryRecord,
    TaaConfig,
    TickerConfig,
    Universe,
)
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.indicators.lbp import (
    _break_ranking_ties,
    _compute_period_perf,
    _resolve_ticker_scope,
    compute_lbp,
)
from tassall.orchestrator import _build_summary_record
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer

_REAL_COMPUTE_PERIOD_PERF = _compute_period_perf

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
        trading_calendar=prices.index,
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
        warmup_days=max(
            (length + 1) * (31 if unit == "M" else 8 if unit == "W" else 2)
            for length, unit in zip(lengths, units, strict=True)
        ),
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
        trading_calendar=prices.index,
    )


def _compute_period_perf_without_terminal_relabel(
    prices: pd.DataFrame,
    length: int,
    unit: str,
    source_frequency: str,
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """Return the pre-#202 D/M/ME result for exact regression comparisons."""
    if unit == "M" and source_frequency == "D" and trading_frequency == "ME":
        monthly_prices = prices.resample("BME").last()
        monthly_perf = monthly_prices.pct_change(periods=length)
        return monthly_perf.reindex(prices.index, method="ffill")
    return _REAL_COMPUTE_PERIOD_PERF(
        prices,
        length,
        unit,
        source_frequency,
        trading_frequency,
        trading_calendar,
    )


def _interpolated_series(
    index: pd.DatetimeIndex,
    anchors: dict[str, float],
) -> pd.Series:
    """Build deterministic daily prices through the supplied anchor values."""
    series = pd.Series(float("nan"), index=index, dtype=float)
    for anchor, value in anchors.items():
        series.loc[pd.Timestamp(anchor)] = value
    return series.interpolate(method="time").bfill().ffill()


def _make_metric_neutrality_case(
    trade_execution: str,
) -> tuple[PriceData, Model]:
    native_index = pd.bdate_range("2019-12-02", "2020-04-20")
    signal_end = pd.Timestamp("2020-04-17")
    anchors = {
        "A": [100.0, 110.0, 121.0, 133.1, 119.79, 120.0],
        "B": [100.0, 105.0, 107.1, 109.242, 131.0904, 132.0],
        "D": [100.0, 102.0, 104.0, 106.0, 108.0, 109.0],
        "RF": [100.0, 101.0, 102.0, 103.0, 104.0, 104.1],
        "BM": [100.0, 103.0, 106.0, 109.0, 111.0, 112.0],
        "CPI": [100.0, 100.2, 100.4, 100.6, 100.8, 100.81],
    }
    anchor_dates = [
        "2019-12-31",
        "2020-01-31",
        "2020-02-28",
        "2020-03-31",
        "2020-04-17",
        "2020-04-20",
    ]
    native_prices = pd.DataFrame(
        {
            ticker: _interpolated_series(
                native_index, dict(zip(anchor_dates, values, strict=True))
            )
            for ticker, values in anchors.items()
        },
        index=native_index,
    )
    signal_prices = native_prices.loc[:signal_end].copy()
    tickers = list(native_prices.columns)
    is_next_close = trade_execution == "next_close"
    prices = PriceData(
        prices=signal_prices,
        returns=signal_prices.pct_change(),
        availability=pd.DataFrame(
            True, index=signal_prices.index, columns=signal_prices.columns
        ),
        date_range=(signal_prices.index[0].date(), signal_prices.index[-1].date()),
        tickers=tickers,
        source_frequencies={ticker: "D" for ticker in tickers},
        trading_calendar=signal_prices.index,
        observation_bounds={
            ticker: (signal_prices.index[0], signal_prices.index[-1])
            for ticker in tickers
        },
        execution_prices=native_prices if is_next_close else None,
        native_observations=(
            {ticker: native_prices[ticker].copy() for ticker in tickers}
            if is_next_close
            else {}
        ),
    )
    model = replace(
        make_model(
            offensive=["A", "B"],
            defensive=["D"],
            risk_free="RF",
            lbp_lengths=[1],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
        ),
        source="SYNTHETIC",
        trade_execution=trade_execution,
        start_date=date(2020, 2, 1),
        end_date=date(2020, 4, 17),
        benchmark_ticker=TickerConfig(ticker="BM", source="SYNTHETIC"),
        inflation_ticker=TickerConfig(ticker="CPI", source="SYNTHETIC"),
    )
    return prices, model


def _run_pipeline_from_indicators(
    prices: PriceData,
    model: Model,
    indicators: IndicatorData,
) -> tuple[BacktestResult, MetricsResult, RunSummaryRecord]:
    signals = SignalLayer().compute(indicators, model)
    decisions = DecisionLayer().compute(signals, model)
    allocation = AllocationLayer().compute(decisions, model)
    result = SimulationLayer().run(
        allocation,
        prices,
        indicators,
        signals,
        decisions,
        model,
    )
    metrics = AnalyticsLayer().compute(
        result,
        model,
        RunContext(run_id="terminal-neutrality", timestamp=datetime(2020, 1, 1)),
    )
    summary = _build_summary_record(model, result, metrics, variant="")
    return result, metrics, summary


def _assert_nan_aware_record_equal(
    left: RunSummaryRecord,
    right: RunSummaryRecord,
) -> None:
    for record_field in fields(RunSummaryRecord):
        left_value = getattr(left, record_field.name)
        right_value = getattr(right, record_field.name)
        if pd.isna(left_value) and pd.isna(right_value):
            continue
        assert left_value == right_value, record_field.name


def _assert_allocations_equal(
    left: AllocationSeries,
    right: AllocationSeries,
) -> None:
    pd.testing.assert_frame_equal(left.weights, right.weights)
    pd.testing.assert_frame_equal(left.chosen_assets, right.chosen_assets)
    pd.testing.assert_series_equal(left.possession, right.possession)
    pd.testing.assert_series_equal(left.signal_period, right.signal_period)
    assert left.chosen_universe_assets.keys() == right.chosen_universe_assets.keys()
    for universe in left.chosen_universe_assets:
        pd.testing.assert_frame_equal(
            left.chosen_universe_assets[universe],
            right.chosen_universe_assets[universe],
        )


def _assert_allocation_stats_equal(
    left: MetricsResult,
    right: MetricsResult,
) -> None:
    assert left.allocation_stats.keys() == right.allocation_stats.keys()
    for key in left.allocation_stats:
        left_stats = left.allocation_stats[key]
        right_stats = right.allocation_stats[key]
        for stats_field in fields(left_stats):
            left_value = getattr(left_stats, stats_field.name)
            right_value = getattr(right_stats, stats_field.name)
            if pd.isna(left_value) and pd.isna(right_value):
                continue
            assert left_value == right_value, f"{key}.{stats_field.name}"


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

    def test_D_W_W_row(self):
        """D/W/W: weekly boundary prices drive N-week returns."""
        tickers = ["SPY", "EFA", "CASH"]
        prices = make_daily_prices(tickers, n_days=80)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[2],
            lbp_units=["W"],
            lbp_weights=[100],
            trading_frequency="W-FRI",
        )

        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        expected = prices[["SPY", "EFA"]].resample("W-FRI").last().pct_change(2)

        common = result.dropna().index.intersection(expected.dropna().index)
        assert len(common) > 0
        assert np.allclose(result.loc[common].values, expected.loc[common].values)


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

    def test_mixed_W_M_units_W_trading(self):
        prices = make_daily_prices(["SPY", "EFA", "CASH"], n_days=500)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[6, 3],
            lbp_units=["W", "M"],
            lbp_weights=[50, 50],
            trading_frequency="W-THU",
        )

        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")

        assert all(date.weekday() == 3 for date in result.index)
        assert set(result.columns) == {"SPY", "EFA"}
        assert not result.dropna().empty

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

    def test_ME_source_is_plain_pct_change(self):
        idx = pd.date_range("2020-01-31", periods=6, freq="ME")
        prices = pd.DataFrame(
            {"SPY": [100.0, 105.0, 110.0, 121.0, 127.0, 140.0]},
            index=idx,
        )

        result = _compute_period_perf(prices, 2, "M", "ME", "ME")

        pd.testing.assert_frame_equal(result, prices.pct_change(2))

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

    @pytest.mark.parametrize(
        ("trading_frequency", "near_date", "far_date"),
        [
            ("W-FRI", "2024-01-19", "2024-01-12"),
            ("W-THU", "2024-01-18", "2024-01-11"),
        ],
    )
    def test_weekly_unit_inherits_exact_grid_anchors(
        self, trading_frequency, near_date, far_date
    ):
        index = pd.bdate_range("2024-01-01", "2024-01-19")
        prices = pd.DataFrame(
            {"SPY": np.square(np.arange(len(index), dtype=float) + 10.0)},
            index=index,
        )

        result = _compute_period_perf(
            prices,
            1,
            "W",
            "D",
            trading_frequency,
            index,
        )
        near = pd.Timestamp(near_date)
        far = pd.Timestamp(far_date)
        expected = prices.loc[near, "SPY"] / prices.loc[far, "SPY"] - 1

        assert np.isclose(result.loc[near, "SPY"], expected)

    def test_holiday_friday_uses_thursday_close(self):
        index = pd.bdate_range("2024-01-01", "2024-01-19").drop(
            pd.Timestamp("2024-01-12")
        )
        prices = pd.DataFrame(
            {"SPY": np.square(np.arange(len(index), dtype=float) + 10.0)},
            index=index,
        )

        result = _compute_period_perf(prices, 1, "W", "D", "W-FRI", index)
        holiday_week_close = pd.Timestamp("2024-01-11")
        prior_week_close = pd.Timestamp("2024-01-05")
        expected = (
            prices.loc[holiday_week_close, "SPY"] / prices.loc[prior_week_close, "SPY"]
            - 1
        )

        assert np.isclose(result.loc[holiday_week_close, "SPY"], expected)

    def test_weekly_equals_five_day_multiple_without_holidays(self):
        index = pd.bdate_range("2024-01-01", "2024-03-29")
        prices = pd.DataFrame(
            {"SPY": np.square(np.arange(len(index), dtype=float) + 10.0)},
            index=index,
        )

        weekly = _compute_period_perf(prices, 2, "W", "D", "W-FRI", index)
        daily = _compute_period_perf(prices, 10, "D", "D", "W-FRI", index)
        week_last_rows = index[index.dayofweek == 4]

        assert np.allclose(
            weekly.loc[week_last_rows].values,
            daily.loc[week_last_rows].values,
            equal_nan=True,
        )

    def test_weekly_far_end_stays_aligned_across_midwindow_holiday(self):
        index = pd.bdate_range("2024-01-01", "2024-01-19").drop(
            pd.Timestamp("2024-01-10")
        )
        prices = pd.DataFrame(
            {"SPY": np.square(np.arange(len(index), dtype=float) + 10.0)},
            index=index,
        )

        weekly = _compute_period_perf(prices, 2, "W", "D", "W-FRI", index)
        daily = _compute_period_perf(prices, 10, "D", "D", "W-FRI", index)
        near = pd.Timestamp("2024-01-19")
        far = pd.Timestamp("2024-01-05")
        expected = prices.loc[near, "SPY"] / prices.loc[far, "SPY"] - 1

        assert np.isclose(weekly.loc[near, "SPY"], expected)
        assert not np.isclose(weekly.loc[near, "SPY"], daily.loc[near, "SPY"])

    def test_foreign_rows_do_not_affect_weekly_buckets(self):
        calendar = pd.bdate_range("2024-01-01", "2024-02-02")
        clean = pd.DataFrame(
            {"SPY": np.square(np.arange(len(calendar), dtype=float) + 10.0)},
            index=calendar,
        )
        foreign_date = pd.Timestamp("2024-01-13")
        dirty = clean.reindex(calendar.union(pd.DatetimeIndex([foreign_date])))
        dirty.loc[foreign_date, "SPY"] = 1_000_000.0

        expected = _compute_period_perf(clean, 1, "W", "D", "W-FRI", calendar)
        actual = _compute_period_perf(dirty, 1, "W", "D", "W-FRI", calendar)

        assert np.allclose(
            actual.loc[calendar].values,
            expected.values,
            equal_nan=True,
        )

    def test_public_compute_rejects_weekly_unit_without_calendar(self):
        prices = make_daily_prices(["SPY", "EFA", "CASH"], n_days=60)
        model = make_model(
            offensive=["SPY", "EFA"],
            risk_free="CASH",
            lbp_lengths=[2],
            lbp_units=["W"],
            lbp_weights=[100],
            trading_frequency="W-FRI",
        )
        assert model.taa_config is not None

        with pytest.raises(ValueError, match="explicit trading_calendar"):
            compute_lbp(
                prices,
                model.taa_config.lbp(Universe.OFFENSIVE),
                Universe.OFFENSIVE,
                model,
                source_frequency="D",
                trading_frequency="W-FRI",
            )

    def test_weekly_warmup_supplies_first_live_score(self):
        start = pd.Timestamp("2024-04-01")
        model = replace(
            make_model(
                offensive=["SPY", "EFA"],
                risk_free="CASH",
                lbp_lengths=[10],
                lbp_units=["W"],
                lbp_weights=[100],
                trading_frequency="W-FRI",
            ),
            start_date=start.date(),
        )
        prices = make_daily_prices(
            ["SPY", "EFA", "CASH"],
            n_days=len(pd.bdate_range(start - pd.Timedelta(days=88), "2024-04-05")),
            start=(start - pd.Timedelta(days=88)).strftime("%Y-%m-%d"),
        )

        result = _lbp(prices, model, Universe.OFFENSIVE, source_frequency="D")
        first_live = result.loc[result.index >= start].iloc[0]

        assert first_live.notna().all()

    def test_unknown_unit_raises(self):
        """Unknown unit → ValueError."""
        tickers = ["SPY"]
        prices = make_daily_prices(tickers, n_days=100)
        with pytest.raises(ValueError, match="Unknown LBP unit"):
            _compute_period_perf(prices, 5, "Q", "D", "ME")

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


class TestTerminalBucketRelabel:
    def test_incomplete_terminal_month_uses_latest_price(self):
        idx = pd.bdate_range("2020-01-02", "2020-04-17")
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 140.0, len(idx))},
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME")
        old = _compute_period_perf_without_terminal_relabel(prices, 1, "M", "D", "ME")
        terminal_month = idx[-1].to_period("M")
        prior_month_prices = prices.loc[idx.to_period("M") == terminal_month - 1]
        expected = prices.iloc[-1, 0] / prior_month_prices.iloc[-1, 0] - 1

        assert result.loc[idx[-1], "SPY"] == expected
        assert result.loc[idx[-1], "SPY"] != old.loc[idx[-1], "SPY"]

    def test_incomplete_terminal_month_has_exact_fresh_ranks(self, monkeypatch):
        idx = pd.DatetimeIndex(["2020-01-31", "2020-02-28", "2020-03-17"])
        prices = pd.DataFrame(
            {
                "A": [100.0, 110.0, 132.0],
                "B": [100.0, 120.0, 126.0],
                "RF": [100.0, 100.1, 100.2],
            },
            index=idx,
        )
        config = LbpConfig(lengths=[1], units=["M"], weights=[100], weighting="RANK")
        model = make_model(offensive=["A", "B"], risk_free="RF")

        corrected = compute_lbp(
            prices,
            config,
            Universe.OFFENSIVE,
            model,
            source_frequency="D",
            trading_frequency="ME",
        )
        with monkeypatch.context() as context:
            context.setattr(
                lbp_module,
                "_compute_period_perf",
                _compute_period_perf_without_terminal_relabel,
            )
            old = compute_lbp(
                prices,
                config,
                Universe.OFFENSIVE,
                model,
                source_frequency="D",
                trading_frequency="ME",
            )

        assert corrected.iloc[-1].to_dict() == {"A": 1.0, "B": 2.0}
        assert old.iloc[-1].to_dict() == {"A": 2.0, "B": 1.0}

    @pytest.mark.parametrize("weighting", ["PERF", "RANK"])
    def test_completed_history_is_exactly_unchanged(self, monkeypatch, weighting):
        idx = pd.bdate_range("2019-01-02", "2020-04-17")
        prices = pd.DataFrame(
            {
                "A": np.linspace(100.0, 180.0, len(idx)),
                "B": np.linspace(120.0, 150.0, len(idx)),
                "RF": np.linspace(100.0, 104.0, len(idx)),
            },
            index=idx,
        )
        model = make_model(
            offensive=["A", "B"],
            risk_free="RF",
            lbp_lengths=[3],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting=weighting,
        )

        corrected = _lbp(prices, model, Universe.OFFENSIVE, "D")
        with monkeypatch.context() as context:
            context.setattr(
                lbp_module,
                "_compute_period_perf",
                _compute_period_perf_without_terminal_relabel,
            )
            old = _lbp(prices, model, Universe.OFFENSIVE, "D")

        pd.testing.assert_frame_equal(corrected.iloc[:-1], old.iloc[:-1])

    def test_terminal_rank_tie_breaker_uses_partial_prices(self):
        idx = pd.DatetimeIndex(["2015-01-30", "2015-02-27", "2015-03-17"])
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

        result = _lbp(prices, model, Universe.OFFENSIVE, "D")

        assert result.iloc[-1, result.columns.get_loc("A")] == 0.5
        assert result.iloc[-1, result.columns.get_loc("B")] == 1.0

    def test_complete_weekend_month_end_is_exact_no_op(self):
        idx = pd.bdate_range("2021-01-04", "2021-07-30")
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 160.0, len(idx))},
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME")
        old = _compute_period_perf_without_terminal_relabel(prices, 1, "M", "D", "ME")

        pd.testing.assert_frame_equal(result, old)

    def test_complete_holiday_bme_anchor_uses_true_close(self):
        holiday = pd.Timestamp("2021-05-31")
        idx = pd.bdate_range("2021-01-04", holiday).difference([holiday])
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 150.0, len(idx))},
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME")
        old = _compute_period_perf_without_terminal_relabel(prices, 1, "M", "D", "ME")
        apr_end = pd.Timestamp("2021-04-30")
        expected = prices.loc[idx[-1], "SPY"] / prices.loc[apr_end, "SPY"] - 1

        assert result.loc[idx[-1], "SPY"] == expected
        assert result.loc[idx[-1], "SPY"] != old.loc[idx[-1], "SPY"]

    @pytest.mark.parametrize("foreign_row_is_terminal", [False, True])
    def test_foreign_weekend_calendar_row_does_not_relabel_next_bucket(
        self, foreign_row_is_terminal
    ):
        june_business = pd.bdate_range("2024-01-02", "2024-06-28")
        june_weekend = pd.DatetimeIndex(["2024-06-30"])
        idx = june_business.union(june_weekend)
        if not foreign_row_is_terminal:
            idx = idx.union(pd.bdate_range("2024-07-01", "2024-07-31"))
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 170.0, len(idx))},
            index=idx,
        )
        prices.loc[june_weekend, "SPY"] = prices.loc["2024-06-28", "SPY"]

        result = _compute_period_perf(prices, 1, "M", "D", "ME")
        old = _compute_period_perf_without_terminal_relabel(prices, 1, "M", "D", "ME")

        pd.testing.assert_frame_equal(result, old)

        # The spurious next-month bucket from the foreign 2024-06-30 row is dropped,
        # but the complete June month is served by its own BME bucket (06-28), so
        # its score is the TRUE June return, not the prior month's stale value.
        june_ltd = prices.loc["2024-06-28", "SPY"]
        may_end = prices.loc["2024-05-31", "SPY"]
        expected_june = june_ltd / may_end - 1
        assert np.isclose(result.loc["2024-06-30", "SPY"], expected_june)

    def test_interior_absent_anchor_uses_true_close(self):
        holiday = pd.Timestamp("2021-05-31")
        idx = pd.bdate_range("2021-01-04", "2021-06-30").difference([holiday])
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 160.0, len(idx))},
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME")

        apr_end = pd.Timestamp("2021-04-30")
        mar_end = pd.Timestamp("2021-03-31")
        may_end = pd.Timestamp("2021-05-28")
        expected_may = prices.loc[may_end, "SPY"] / prices.loc[apr_end, "SPY"] - 1
        stale_april = prices.loc[apr_end, "SPY"] / prices.loc[mar_end, "SPY"] - 1
        assert result.loc[may_end, "SPY"] == expected_may
        assert result.loc[may_end, "SPY"] != stale_april

    def test_interior_good_friday_anchor_uses_true_close(self):
        good_friday = pd.Timestamp("2013-03-29")
        idx = pd.bdate_range("2013-01-02", "2013-04-30").difference([good_friday])
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 140.0, len(idx))},
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME")

        jan_end = pd.Timestamp("2013-01-31")
        feb_end = pd.Timestamp("2013-02-28")
        mar_end = pd.Timestamp("2013-03-28")
        expected_march = prices.loc[mar_end, "SPY"] / prices.loc[feb_end, "SPY"] - 1
        stale_february = prices.loc[feb_end, "SPY"] / prices.loc[jan_end, "SPY"] - 1
        assert result.loc[mar_end, "SPY"] == expected_march
        assert result.loc[mar_end, "SPY"] != stale_february

    def test_clean_calendar_drops_foreign_weekend_bucket(self):
        calendar = pd.bdate_range("2024-01-02", "2024-06-28")
        foreign_date = pd.Timestamp("2024-06-30")
        idx = calendar.union(pd.DatetimeIndex([foreign_date]))
        prices = pd.DataFrame(
            {"SPY": np.linspace(100.0, 160.0, len(idx))},
            index=idx,
        )
        prices.loc[foreign_date, "SPY"] = prices.loc["2024-06-28", "SPY"]

        result = _compute_period_perf(prices, 1, "M", "D", "ME", calendar)

        expected_june = (
            prices.loc["2024-06-28", "SPY"] / prices.loc["2024-05-31", "SPY"] - 1
        )
        assert result.loc["2024-06-28", "SPY"] == expected_june
        assert result.loc[foreign_date, "SPY"] == expected_june
        assert result.loc[foreign_date, "SPY"] != 0.0

    def test_sparse_calendar_never_exposes_later_rows(self):
        idx = pd.DatetimeIndex(
            [
                "2020-01-10",
                "2020-01-20",
                "2020-01-31",
                "2020-02-10",
                "2020-02-20",
                "2020-02-28",
            ]
        )
        calendar = pd.DatetimeIndex(
            ["2020-01-10", "2020-01-20", "2020-02-10", "2020-02-20"]
        )
        prices = pd.DataFrame(
            {
                "A": [100.0, 110.0, 999.0, 120.0, 130.0, 9999.0],
                "B": [90.0, 100.0, 999.0, 120.0, np.nan, 9999.0],
            },
            index=idx,
        )

        result = _compute_period_perf(prices, 1, "M", "D", "ME", calendar)

        expected = pd.Series({"A": 130.0 / 110.0 - 1, "B": 120.0 / 100.0 - 1})
        assert result.loc[:"2020-02-19"].isna().all().all()
        assert np.allclose(result.loc["2020-02-20"].values, expected.values)
        assert np.allclose(result.loc["2020-02-28"].values, expected.values)

    def test_empty_input_stays_empty(self):
        prices = pd.DataFrame(index=pd.DatetimeIndex([]), columns=["SPY"])

        result = _compute_period_perf(prices, 3, "M", "D", "ME")

        pd.testing.assert_frame_equal(result, prices)

    def test_sub_length_partial_tail_remains_all_nan(self):
        idx = pd.bdate_range("2020-08-03", "2020-08-14")
        prices = pd.DataFrame({"SPY": range(len(idx))}, index=idx, dtype=float)

        result = _compute_period_perf(prices, 3, "M", "D", "ME")

        assert result.isna().all().all()

    def test_first_valid_value_can_be_partial_terminal_bucket(self):
        idx = pd.DatetimeIndex(["2020-01-31", "2020-02-28", "2020-03-17"])
        prices = pd.DataFrame({"SPY": [100.0, 110.0, 121.0]}, index=idx)

        result = _compute_period_perf(prices, 2, "M", "D", "ME")

        expected = prices.loc[idx[-1], "SPY"] / prices.loc[idx[0], "SPY"] - 1
        assert result.loc[idx[-1], "SPY"] == expected
        assert result.iloc[:-1].isna().all().all()

    def test_relabel_preserves_unique_monotonic_index(self):
        idx = pd.bdate_range("2020-01-02", "2020-04-17")
        prices = pd.DataFrame({"SPY": range(len(idx))}, index=idx, dtype=float)

        result = _compute_period_perf(prices, 1, "M", "D", "ME")

        assert result.index.is_unique
        assert result.index.is_monotonic_increasing
        assert result.index.equals(prices.index)

    def test_timezone_aware_index_compares_in_same_timezone(self):
        idx = pd.bdate_range("2020-01-02", "2020-04-17", tz="America/Chicago")
        prices = pd.DataFrame({"SPY": range(len(idx))}, index=idx, dtype=float)

        result = _compute_period_perf(prices, 1, "M", "D", "ME")

        assert result.index.equals(prices.index)
        assert result.index.tz == idx.tz
        assert result.iloc[-1].notna().all()

    @pytest.mark.parametrize("trade_execution", ["signal_close", "next_close"])
    def test_terminal_decision_flip_is_metric_neutral(
        self,
        monkeypatch,
        trade_execution,
    ):
        prices, model = _make_metric_neutrality_case(trade_execution)
        corrected_indicators = IndicatorLayer().compute(prices, model)
        with monkeypatch.context() as context:
            context.setattr(
                lbp_module,
                "_compute_period_perf",
                _compute_period_perf_without_terminal_relabel,
            )
            old_indicators = IndicatorLayer().compute(prices, model)

        corrected_result, corrected_metrics, corrected_summary = (
            _run_pipeline_from_indicators(prices, model, corrected_indicators)
        )
        old_result, old_metrics, old_summary = _run_pipeline_from_indicators(
            prices, model, old_indicators
        )

        corrected_scores = corrected_indicators.by_universe["offensive"].xs(
            "lbp_score", axis=1, level="indicator"
        )
        old_scores = old_indicators.by_universe["offensive"].xs(
            "lbp_score", axis=1, level="indicator"
        )
        pd.testing.assert_frame_equal(corrected_scores.iloc[:-1], old_scores.iloc[:-1])
        assert corrected_scores.iloc[-1]["B"] > corrected_scores.iloc[-1]["A"]
        assert old_scores.iloc[-1]["A"] > old_scores.iloc[-1]["B"]

        corrected_signals = corrected_result.signal_data.by_universe["offensive"]
        old_signals = old_result.signal_data.by_universe["offensive"]
        pd.testing.assert_frame_equal(
            corrected_signals.iloc[:-1], old_signals.iloc[:-1]
        )
        assert corrected_signals.iloc[-1]["next_asset_1"] == "B"
        assert old_signals.iloc[-1]["next_asset_1"] == "A"
        assert (
            corrected_result.decision_data.final_assets.iloc[-1]["final_asset_1"] == "B"
        )
        assert old_result.decision_data.final_assets.iloc[-1]["final_asset_1"] == "A"
        assert (
            corrected_result.decision_data.universe_assets["offensive"].iloc[-1][
                "next_asset_1"
            ]
            == "B"
        )
        assert (
            old_result.decision_data.universe_assets["offensive"].iloc[-1][
                "next_asset_1"
            ]
            == "A"
        )

        _assert_allocations_equal(corrected_result.allocations, old_result.allocations)
        pd.testing.assert_series_equal(
            corrected_result.period_returns,
            old_result.period_returns,
        )
        pd.testing.assert_series_equal(
            corrected_result.portfolio_value,
            old_result.portfolio_value,
        )
        pd.testing.assert_frame_equal(
            corrected_result.period_returns_df,
            old_result.period_returns_df,
        )
        pd.testing.assert_frame_equal(
            corrected_result.portfolio_values_df,
            old_result.portfolio_values_df,
        )
        pd.testing.assert_series_equal(
            corrected_result.period_returns_df[COL_KEY_OFFENSIVE],
            old_result.period_returns_df[COL_KEY_OFFENSIVE],
        )
        pd.testing.assert_series_equal(
            corrected_result.period_returns_df[COL_KEY_DEFENSIVE],
            old_result.period_returns_df[COL_KEY_DEFENSIVE],
        )
        _assert_allocation_stats_equal(corrected_metrics, old_metrics)
        _assert_nan_aware_record_equal(corrected_summary, old_summary)

        if trade_execution == "next_close":
            assert corrected_result.period_returns.index[-1] == pd.Timestamp(
                "2020-04-30"
            )
            assert old_result.period_returns.index[-1] == pd.Timestamp("2020-04-30")
            assert not corrected_result.end_shortfall
            assert not old_result.end_shortfall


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
            warmup_days=403,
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


# ---------------------------------------------------------------------------
# Canonical trading calendar regressions
# ---------------------------------------------------------------------------


def _injected_calendar_case() -> tuple[
    pd.DataFrame, pd.DataFrame, pd.DatetimeIndex, Model
]:
    genuine = pd.bdate_range("2021-01-25", "2021-01-29")
    clean = pd.DataFrame(
        {
            "A": [100.0, 101.0, 102.0, 104.0, 108.0],
            "B": [100.0, 102.0, 104.0, 106.0, 107.0],
            "RF": [100.0] * 5,
        },
        index=genuine,
    )
    injected_date = pd.Timestamp("2021-01-31")
    with_deflator = clean.reindex(genuine.union(pd.DatetimeIndex([injected_date])))
    with_deflator.loc[injected_date, ["A", "B", "RF"]] = clean.iloc[-1]
    with_deflator["CPI"] = float("nan")
    with_deflator.loc[injected_date, "CPI"] = 101.0
    model = make_model(
        offensive=["A", "B"],
        defensive=["A"],
        risk_free="RF",
        lbp_lengths=[2],
        lbp_units=["D"],
        lbp_weights=[100],
    )
    return clean, with_deflator, genuine, model


class TestCanonicalDailyCalendar:
    @pytest.mark.parametrize("trading_frequency", ["ME", "W-FRI"])
    def test_injected_row_does_not_change_scores_or_selection(self, trading_frequency):
        clean, with_deflator, genuine, model = _injected_calendar_case()
        assert model.taa_config is not None
        config = model.taa_config.lbp(Universe.OFFENSIVE)

        expected = compute_lbp(
            clean,
            config,
            Universe.OFFENSIVE,
            model,
            source_frequency="D",
            trading_frequency=trading_frequency,
            trading_calendar=genuine,
        )
        actual = compute_lbp(
            with_deflator,
            config,
            Universe.OFFENSIVE,
            model,
            source_frequency="D",
            trading_frequency=trading_frequency,
            trading_calendar=genuine,
        )

        assert np.allclose(actual.values, expected.values, equal_nan=True)
        assert actual.idxmax(axis=1).equals(expected.idxmax(axis=1))

    def test_injected_month_end_uses_last_genuine_day_value(self):
        clean, with_deflator, genuine, _ = _injected_calendar_case()
        prices = with_deflator[["A", "B", "RF"]]

        result = _compute_period_perf(prices, 2, "D", "D", "ME", genuine)
        expected = clean.pct_change(2)
        naive = prices.pct_change(2)
        injected_date = pd.Timestamp("2021-01-31")

        assert np.allclose(
            result.loc[injected_date].values,
            expected.loc[genuine[-1]].values,
            equal_nan=True,
        )
        assert not np.allclose(
            naive.loc[injected_date].values,
            expected.loc[genuine[-1]].values,
            equal_nan=True,
        )

    def test_monthly_unit_uses_calendar_with_fixed_11_month_oracle(self):
        index = pd.bdate_range("2020-01-01", "2021-12-31")
        month_numbers = pd.Series(
            pd.PeriodIndex(index, freq="M").astype(int), index=index
        )
        month_numbers = month_numbers - month_numbers.iloc[0] + 1
        prices = pd.DataFrame({"A": month_numbers.astype(float)}, index=index)

        full = _compute_period_perf(prices, 11, "M", "D", "ME", index)
        calendar = index[::7]
        sparse = _compute_period_perf(prices, 11, "M", "D", "ME", calendar)

        december_anchor = calendar[calendar.to_period("M") == "2020-12"][-1]
        january_anchor = calendar[calendar.to_period("M") == "2021-01"][-1]
        before_december_anchor = index[index.get_loc(december_anchor) - 1]

        assert sparse.loc[before_december_anchor, "A"] != 11.0
        assert sparse.loc[december_anchor, "A"] == pytest.approx(11.0)
        assert sparse.loc[january_anchor, "A"] == pytest.approx(13.0 / 2.0 - 1.0)
        assert not np.allclose(full.values, sparse.values, equal_nan=True)

    def test_submonthly_M_unit_counts_calendar_rows_not_raw_rows(self):
        """D/M/W: foreign rows in the outer-join index must not shrink the window (#232)."""
        genuine = pd.bdate_range("2020-01-01", "2021-06-30")
        foreign = pd.date_range("2020-01-05", "2021-06-27", freq="W-SUN")
        idx = genuine.union(foreign)
        prices = pd.DataFrame({"A": np.linspace(100.0, 200.0, len(idx))}, index=idx)

        result = _compute_period_perf(prices, 6, "M", "D", "W-FRI", genuine)

        clean = prices.reindex(genuine)
        expected = clean.pct_change(6 * 21)
        naive = prices.pct_change(6 * 21)
        probe = genuine[-1]
        assert result.loc[probe, "A"] == expected.loc[probe, "A"]
        assert result.loc[probe, "A"] != naive.loc[probe, "A"]

    def test_submonthly_M_unit_clean_input_bit_identical(self):
        """D/M/W on an already-clean index is unchanged by the #232 fix."""
        idx = pd.bdate_range("2020-01-01", "2021-06-30")
        prices = pd.DataFrame({"A": np.linspace(100.0, 200.0, len(idx))}, index=idx)

        result = _compute_period_perf(prices, 6, "M", "D", "W-FRI", idx)
        pd.testing.assert_frame_equal(result, prices.pct_change(6 * 21))

    def test_submonthly_M_unit_none_calendar_fallback_unchanged(self):
        """D/M/W with trading_calendar=None keeps the raw-index behavior."""
        genuine = pd.bdate_range("2020-01-01", "2021-06-30")
        idx = genuine.union(pd.DatetimeIndex(["2020-06-28", "2021-01-31"]))
        prices = pd.DataFrame({"A": np.linspace(100.0, 200.0, len(idx))}, index=idx)

        result = _compute_period_perf(prices, 6, "M", "D", "W-FRI", None)
        pd.testing.assert_frame_equal(result, prices.pct_change(6 * 21))
