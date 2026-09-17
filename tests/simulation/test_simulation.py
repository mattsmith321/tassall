"""
test_simulation.py — Simulation layer test suite.

Mirrors the structure of tests/allocation/test_allocation.py.

## Test classes

  TestWarmupTruncation           — warmup rows dropped correctly; start_date boundary
  TestPeriodReturns              — asset return computation, dot product, column alignment
  TestPortfolioValue             — compounding correctness, start_balance application
  TestWeightAlignment            — reindex ffill behaviour, ffill DEBUG logging
  TestMultiAsset                 — multi-ticker dot product with equal weights
  TestEdgeCases                  — NaN in live returns, single-period backtest, flat prices
  TestComputeDrawdownSeries      — always ≤ 0, zero at new peaks, reaches max at trough
  TestUnifiedDataFrames          — SimulationLayer.run() populates the unified frames
  TestUnifiedNaNBehavior         — annual min_count, drawdown NaN columns, lookup guards
  TestDeadZoneClipping           — leading/trailing dead-period clip + effective window
  TestWindowShortfalls           — frequency-granular shortfall comparison

## Conventions (from DECISIONS.md)

  - Build minimal synthetic AllocationSeries and PriceData in helpers —
    do not call upstream layers from simulation tests (unit test boundary).
  - np.allclose() for float comparisons on Series/arrays, never pytest.approx.
  - Label-based NaN injection, not position-based.
  - One class per logical group.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.allocation.allocation import AllocationLayer
from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    AllocationSeries,
    AssetLeadingShortfall,
    BacktestResult,
    DecisionData,
    IndicatorData,
    LbpConfig,
    Model,
    PriceData,
    SignalData,
    TaaConfig,
    TickerConfig,
)
from tassall.simulation.simulation import (
    SimulationLayer,
    _clip_dead_periods,
    _clip_unexecutable_tail,
    _compute_all_annual_returns,
    _compute_all_drawdowns,
    _compute_all_period_returns,
    _compute_all_portfolio_values,
    _compute_asset_returns,
    _compute_drawdown_series,
    _compute_execution_asset_returns,
    _compute_execution_period_prices,
    _compute_period_prices,
    _compute_period_returns,
    _compute_portfolio_value,
    _leading_asset_shortfalls,
    _lookup_per_period_returns,
    _resolve_asset_tickers,
    _truncate_weights,
    _window_shortfalls,
)

# ===========================================================================
# Shared test fixtures and helpers
# ===========================================================================


def _make_monthly_index(n: int, start: str = "1998-01-31") -> pd.DatetimeIndex:
    """Return a month-end DatetimeIndex of length n starting at start."""
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_model(
    start_date: date = date(1998, 1, 1),
    end_date: date = date(1998, 12, 31),
    start_balance: float = 10_000.0,
    trading_frequency: str = "ME",
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    num_assets: int = 1,
    benchmark: str = "SPY",
) -> Model:
    """Build a minimal Model for simulation tests."""
    off = offensive or ["SPY"]
    dfn = defensive or ["AGG"]
    return Model(
        name="test",
        description="test model",
        strategy="XDM",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        offensive_tickers=[TickerConfig(ticker=t, source="YF") for t in off],
        defensive_tickers=[TickerConfig(ticker=t, source="YF") for t in dfn],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker=benchmark, source="YF"),
        num_assets=num_assets,
    )


def _make_prices(
    tickers: list[str],
    daily_index: pd.DatetimeIndex,
    values: dict[str, list[float]] | None = None,
) -> PriceData:
    """
    Build a minimal PriceData with synthetic daily prices.

    If values is None, all tickers get a flat price of 100.0.
    values maps ticker → list of floats matching len(daily_index).
    """
    if values is None:
        price_data = {t: [100.0] * len(daily_index) for t in tickers}
    else:
        price_data = values

    prices_df = pd.DataFrame(price_data, index=daily_index, dtype=float)
    returns_df = prices_df.pct_change(1)
    availability_df = pd.DataFrame(True, index=daily_index, columns=tickers)

    return PriceData(
        prices=prices_df,
        returns=returns_df,
        availability=availability_df,
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


def _make_weights(
    index: pd.DatetimeIndex,
    tickers: list[str],
    rows: list[list[float | None]],
) -> pd.DataFrame:
    """
    Build a weights DataFrame from explicit row values.

    Use None in rows to indicate a warmup (NaN) row.
    """
    data = []
    for row in rows:
        if row is None:
            data.append([float("nan")] * len(tickers))
        else:
            data.append(row)
    return pd.DataFrame(data, index=index, columns=tickers, dtype=float)


def _make_execution_prices() -> tuple[PriceData, Model]:
    native_index = pd.date_range("1997-12-01", "1998-02-10", freq="B")
    signal_index = native_index[native_index <= pd.Timestamp("1998-01-31")]
    values = {
        "SPY": pd.Series(range(100, 100 + len(native_index)), index=native_index),
        "CASH": pd.Series(range(10, 10 + len(native_index)), index=native_index),
        "BM": pd.Series(range(200, 200 + len(native_index)), index=native_index),
    }
    execution = pd.DataFrame(values)
    signal = execution.reindex(signal_index)
    price_data = PriceData(
        prices=signal,
        returns=signal.pct_change(),
        availability=signal.notna(),
        date_range=(signal_index[0].date(), signal_index[-1].date()),
        tickers=list(signal.columns),
        source_frequencies={ticker: "D" for ticker in signal.columns},
        execution_prices=execution,
        native_observations={ticker: series for ticker, series in values.items()},
    )
    model = _make_model(
        start_date=date(1998, 1, 1),
        end_date=date(1998, 1, 31),
        offensive=["SPY"],
        defensive=[],
        benchmark="BM",
    )
    return price_data, replace(model, trade_execution="next_close")


def _make_bounded_execution_case(
    *,
    signal_end: str,
    requested_end: date,
    open_run: bool,
    trading_frequency: str = "ME",
    held_end: str | None = None,
) -> tuple[PriceData, Model, AllocationSeries]:
    """Build a next-close case with no observations beyond the signal edge."""
    daily_index = pd.date_range("2023-11-01", signal_end, freq="B")
    raw = pd.DataFrame(
        {
            "SPY": np.arange(100.0, 100.0 + len(daily_index)),
            "CASH": np.arange(10.0, 10.0 + len(daily_index)),
            "BM": np.arange(200.0, 200.0 + len(daily_index)),
        },
        index=daily_index,
    )
    if held_end is not None:
        raw.loc[raw.index > pd.Timestamp(held_end), "SPY"] = float("nan")

    signal = raw.ffill()
    prices = PriceData(
        prices=signal,
        returns=signal.pct_change(),
        availability=raw.notna(),
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=list(signal.columns),
        source_frequencies={ticker: "D" for ticker in signal.columns},
        execution_prices=signal,
        native_observations={ticker: raw[ticker].dropna() for ticker in raw},
    )
    model = replace(
        _make_model(
            start_date=date(2024, 1, 1),
            end_date=requested_end,
            trading_frequency=trading_frequency,
            offensive=["SPY"],
            defensive=[],
            benchmark="BM",
        ),
        trade_execution="next_close",
        open_run=open_run,
    )
    period_index = signal.resample(trading_frequency).last().index
    allocation = _make_allocation(
        period_index,
        ["SPY"],
        [[1.0]] * len(period_index),
    )
    return prices, model, allocation


def _run_bounded_execution_case(
    prices: PriceData,
    model: Model,
    allocation: AllocationSeries,
) -> BacktestResult:
    period_index = allocation.weights.index
    return SimulationLayer().run(
        allocation,
        prices,
        _make_passthrough_indicators(period_index),
        _make_passthrough_signals(period_index),
        _make_passthrough_decisions(period_index),
        model,
    )


class TestSignalCloseLegacyFastPath:
    @pytest.mark.parametrize("frequency", ["ME", "W-FRI", "D", "B"])
    def test_period_prices_and_alignment_are_exact_legacy_operations(self, frequency):
        daily_index = pd.DatetimeIndex(
            ["2024-01-02", "2024-01-05", "2024-01-08", "2024-01-31"]
        )
        daily_prices = pd.DataFrame(
            {
                "SPY": [100.0, 103.0, float("nan"), 110.0],
                "CASH": [10.0, 10.1, 10.2, 10.3],
            },
            index=daily_index,
        )
        legacy_period_prices = daily_prices.resample(frequency).last()
        weights_index = legacy_period_prices.index.union(
            pd.DatetimeIndex([pd.Timestamp("2024-02-01")])
        )
        legacy_returns = legacy_period_prices.pct_change(1).reindex(
            weights_index, method="ffill"
        )

        actual_period_prices = _compute_period_prices(daily_prices, frequency)
        actual_returns = _compute_asset_returns(actual_period_prices, weights_index)

        pd.testing.assert_frame_equal(
            actual_period_prices, legacy_period_prices, check_exact=True
        )
        pd.testing.assert_frame_equal(actual_returns, legacy_returns, check_exact=True)

    @pytest.mark.parametrize("frequency", ["ME", "W-FRI", "D", "B"])
    def test_all_numeric_outputs_equal_legacy_pipeline(self, frequency):
        daily_index = pd.DatetimeIndex(
            [
                "2023-12-29",
                "2024-01-02",
                "2024-01-05",
                "2024-01-31",
                "2024-02-01",
                "2024-02-29",
            ]
        )
        prices = _make_prices(
            ["SPY", "CASH"],
            daily_index,
            {
                "SPY": [95.0, 100.0, 103.0, 110.0, 111.0, 120.0],
                "CASH": [9.9, 10.0, 10.1, 10.2, 10.21, 10.3],
            },
        )
        model = _make_model(
            start_date=date(2024, 1, 1),
            end_date=date(2024, 2, 29),
            trading_frequency=frequency,
            offensive=["SPY"],
            defensive=["CASH"],
            benchmark="SPY",
        )
        period_index = prices.prices.resample(frequency).last().index
        allocation = _make_allocation(
            period_index,
            ["SPY", "CASH"],
            [[1.0, 0.0]] * len(period_index),
        )

        live_weights = _truncate_weights(allocation.weights, model.start_date)
        period_prices = prices.prices.resample(frequency).last()
        asset_returns = period_prices.pct_change(1).reindex(
            live_weights.index, method="ffill"
        )
        live_weights, asset_returns = _clip_dead_periods(
            live_weights, asset_returns, prices.availability, frequency
        )
        period_returns = _compute_period_returns(live_weights, asset_returns)
        portfolio_value = _compute_portfolio_value(period_returns, model.start_balance)
        period_returns_df = _compute_all_period_returns(
            period_prices,
            live_weights.index,
            allocation,
            model,
            _resolve_asset_tickers(model),
            period_returns,
        )
        portfolio_values_df = _compute_all_portfolio_values(
            period_returns_df, model.start_balance
        )
        drawdown_df = _compute_all_drawdowns(portfolio_values_df)
        annual_returns_df = _compute_all_annual_returns(period_returns_df)

        result = SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(period_index, ["SPY", "CASH"]),
            _make_passthrough_signals(period_index),
            _make_passthrough_decisions(period_index),
            model,
        )

        pd.testing.assert_series_equal(
            result.period_returns, period_returns, check_exact=True
        )
        pd.testing.assert_series_equal(
            result.portfolio_value, portfolio_value, check_exact=True
        )
        pd.testing.assert_series_equal(
            result.rf_period_returns,
            asset_returns["CASH"].rename("rf_period_return"),
            check_exact=True,
        )
        pd.testing.assert_frame_equal(
            result.period_returns_df, period_returns_df, check_exact=True
        )
        pd.testing.assert_frame_equal(
            result.portfolio_values_df, portfolio_values_df, check_exact=True
        )
        pd.testing.assert_frame_equal(result.drawdown_df, drawdown_df, check_exact=True)
        pd.testing.assert_frame_equal(
            result.annual_returns_df, annual_returns_df, check_exact=True
        )


class TestNextCloseSampling:
    def test_sampler_advances_both_endpoints_by_native_session(self):
        prices, model = _make_execution_prices()

        sampled = _compute_execution_period_prices(prices, model)
        returns = _compute_execution_asset_returns(sampled, sampled.index)

        native = prices.native_observations["SPY"]
        december_anchor = native.index[native.index <= pd.Timestamp("1997-12-31")][-1]
        january_anchor = native.index[native.index <= pd.Timestamp("1998-01-31")][-1]
        december_execution = native.index[native.index.get_loc(december_anchor) + 1]
        january_execution = native.index[native.index.get_loc(january_anchor) + 1]
        assert prices.execution_prices is not None
        expected = (
            prices.execution_prices.at[january_execution, "SPY"]
            / prices.execution_prices.at[december_execution, "SPY"]
            - 1.0
        )

        assert np.isclose(returns.loc[pd.Timestamp("1998-01-31"), "SPY"], expected)
        assert sampled.index.equals(prices.prices.resample("ME").last().index)

    def test_foreign_union_row_cannot_supply_stale_execution_price(self):
        signal_index = pd.DatetimeIndex(["2024-01-19", "2024-01-22", "2024-01-26"])
        execution_index = pd.DatetimeIndex(
            ["2024-01-19", "2024-01-22", "2024-01-26", "2024-01-29", "2024-01-30"]
        )
        execution = pd.DataFrame(
            {
                "SPY": [100.0, 101.0, 110.0, 110.0, 130.0],
                "CASH": [10.0, 10.1, 10.2, 10.3, 10.4],
                "BM": [200.0, 201.0, 202.0, 203.0, 204.0],
            },
            index=execution_index,
        )
        signal = execution.reindex(signal_index)
        prices = PriceData(
            prices=signal,
            returns=signal.pct_change(),
            availability=signal.notna(),
            date_range=(signal_index[0].date(), signal_index[-1].date()),
            tickers=list(signal.columns),
            source_frequencies={ticker: "D" for ticker in signal.columns},
            execution_prices=execution,
            native_observations={
                "SPY": execution["SPY"].drop(index=pd.Timestamp("2024-01-29")),
                "CASH": execution["CASH"],
                "BM": execution["BM"],
            },
        )
        model = replace(
            _make_model(
                start_date=date(2024, 1, 1),
                end_date=date(2024, 1, 26),
                trading_frequency="W-FRI",
                offensive=["SPY"],
                defensive=[],
                benchmark="BM",
            ),
            trade_execution="next_close",
        )

        sampled = _compute_execution_period_prices(prices, model)

        assert sampled.loc[pd.Timestamp("2024-01-26"), "SPY"] == 130.0
        assert (
            sampled.loc[pd.Timestamp("2024-01-26"), "SPY"]
            != execution.loc[pd.Timestamp("2024-01-29"), "SPY"]
        )

    def test_open_fallback_does_not_replace_a_missing_execution_price(self):
        signal_index = pd.date_range("2024-01-02", "2024-01-05", freq="B")
        execution_index = signal_index.append(
            pd.DatetimeIndex([pd.Timestamp("2024-01-08")])
        )
        execution = pd.DataFrame(
            {
                "SPY": [100.0, 101.0, 102.0, 103.0, float("nan")],
                "CASH": [10.0, 10.1, 10.2, 10.3, 10.4],
                "BM": [200.0, 201.0, 202.0, 203.0, 204.0],
            },
            index=execution_index,
        )
        signal = execution.reindex(signal_index)
        prices = PriceData(
            prices=signal,
            returns=signal.pct_change(),
            availability=signal.notna(),
            date_range=(signal_index[0].date(), signal_index[-1].date()),
            tickers=list(signal.columns),
            source_frequencies={ticker: "D" for ticker in signal.columns},
            execution_prices=execution,
            native_observations={ticker: execution[ticker] for ticker in execution},
        )
        model = replace(
            _make_model(
                start_date=date(2024, 1, 1),
                end_date=date(2024, 1, 5),
                trading_frequency="W-FRI",
                offensive=["SPY"],
                defensive=[],
                benchmark="BM",
            ),
            trade_execution="next_close",
            open_run=True,
        )

        sampled = _compute_execution_period_prices(prices, model)

        assert pd.isna(sampled.loc[pd.Timestamp("2024-01-05"), "SPY"])

    def test_no_anchor_stays_nan_and_gets_no_open_fallback(self):
        signal_index = pd.date_range("2024-01-02", "2024-01-12", freq="B")
        execution_index = signal_index.append(
            pd.date_range("2024-01-15", "2024-01-16", freq="B")
        )
        execution = pd.DataFrame(
            {
                "SPY": np.arange(100.0, 100.0 + len(execution_index)),
                "CASH": np.arange(10.0, 10.0 + len(execution_index)),
                "BM": np.arange(200.0, 200.0 + len(execution_index)),
            },
            index=execution_index,
        )
        signal = execution.reindex(signal_index)
        prices = PriceData(
            prices=signal,
            returns=signal.pct_change(),
            availability=signal.notna(),
            date_range=(signal_index[0].date(), signal_index[-1].date()),
            tickers=list(signal.columns),
            source_frequencies={ticker: "D" for ticker in signal.columns},
            execution_prices=execution,
            native_observations={
                "SPY": execution.loc["2024-01-15":, "SPY"],
                "CASH": execution["CASH"],
                "BM": execution["BM"],
            },
        )
        model = replace(
            _make_model(
                start_date=date(2024, 1, 1),
                end_date=date(2024, 1, 12),
                trading_frequency="W-FRI",
                offensive=["SPY"],
                defensive=[],
                benchmark="BM",
            ),
            trade_execution="next_close",
            open_run=True,
        )

        sampled = _compute_execution_period_prices(prices, model)

        assert sampled["SPY"].isna().all()

    def test_missing_execution_index_stays_nan_and_gets_no_open_fallback(self):
        signal_index = pd.date_range("2024-01-02", "2024-01-05", freq="B")
        execution = pd.DataFrame(
            {
                "SPY": [100.0, 101.0, 102.0, 103.0],
                "CASH": [10.0, 10.1, 10.2, 10.3],
                "BM": [200.0, 201.0, 202.0, 203.0],
            },
            index=signal_index,
        )
        prices = PriceData(
            prices=execution,
            returns=execution.pct_change(),
            availability=execution.notna(),
            date_range=(signal_index[0].date(), signal_index[-1].date()),
            tickers=list(execution.columns),
            source_frequencies={ticker: "D" for ticker in execution.columns},
            execution_prices=execution,
            native_observations={
                "SPY": pd.concat(
                    [
                        execution["SPY"],
                        pd.Series([104.0], index=pd.DatetimeIndex(["2024-01-08"])),
                    ]
                ),
                "CASH": execution["CASH"],
                "BM": execution["BM"],
            },
        )
        model = replace(
            _make_model(
                start_date=date(2024, 1, 1),
                end_date=date(2024, 1, 5),
                trading_frequency="W-FRI",
                offensive=["SPY"],
                defensive=[],
                benchmark="BM",
            ),
            trade_execution="next_close",
            open_run=True,
        )

        sampled = _compute_execution_period_prices(prices, model)

        assert pd.isna(sampled.loc[pd.Timestamp("2024-01-05"), "SPY"])

    def test_mixed_native_calendars_are_independent_per_ticker(self):
        execution_index = pd.date_range("2024-01-02", "2024-01-15", freq="B")
        execution = pd.DataFrame(
            {
                "SPY": np.arange(100.0, 100.0 + len(execution_index)),
                "AGG": np.arange(50.0, 50.0 + len(execution_index)),
                "ABSENT": np.arange(300.0, 300.0 + len(execution_index)),
                "EMPTY": np.arange(400.0, 400.0 + len(execution_index)),
            },
            index=execution_index,
        )
        signal = execution.loc[:"2024-01-12"]
        agg_native = execution.loc[:"2024-01-12", "AGG"].drop(
            index=pd.Timestamp("2024-01-08")
        )
        prices = PriceData(
            prices=signal,
            returns=signal.pct_change(),
            availability=signal.notna(),
            date_range=(signal.index[0].date(), signal.index[-1].date()),
            tickers=list(signal.columns),
            source_frequencies={ticker: "D" for ticker in signal.columns},
            execution_prices=execution,
            native_observations={
                "SPY": execution["SPY"],
                "AGG": agg_native,
                "EMPTY": pd.Series(dtype=float, index=pd.DatetimeIndex([])),
            },
        )
        model = replace(
            _make_model(
                start_date=date(2024, 1, 1),
                end_date=date(2024, 1, 12),
                trading_frequency="W-FRI",
                offensive=["SPY", "AGG", "ABSENT", "EMPTY"],
                defensive=[],
                benchmark="SPY",
            ),
            trade_execution="next_close",
        )

        sampled = _compute_execution_period_prices(prices, model)

        expected_spy = execution.loc[["2024-01-08", "2024-01-15"], "SPY"]
        expected_agg = pd.Series(
            [execution.at[pd.Timestamp("2024-01-09"), "AGG"], float("nan")],
            index=sampled.index,
        )
        assert np.allclose(sampled["SPY"], expected_spy, equal_nan=True)
        assert np.allclose(sampled["AGG"], expected_agg, equal_nan=True)
        assert sampled["ABSENT"].isna().all()
        assert sampled["EMPTY"].isna().all()

    @pytest.mark.parametrize(
        "requested_end",
        [date(2024, 3, 15), date(2024, 12, 31)],
    )
    def test_open_month_books_terminal_mark_without_shortfall(
        self, requested_end: date
    ):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-15",
            requested_end=requested_end,
            open_run=True,
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        native = prices.native_observations["SPY"]
        prior_anchor = native.index[native.index <= pd.Timestamp("2024-02-29")][-1]
        prior_execution = native.index[native.index.get_loc(prior_anchor) + 1]
        expected = prices.prices.iloc[-1]["SPY"] / native.loc[prior_execution] - 1.0
        assert result.period_returns.index[-1] == pd.Timestamp("2024-03-31")
        assert np.isclose(result.period_returns.iloc[-1], expected)
        assert result.end_shortfall is False

    def test_historical_no_successor_still_clips_and_flags(self):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-29",
            requested_end=date(2024, 3, 31),
            open_run=False,
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        assert result.period_returns.index[-1] == pd.Timestamp("2024-02-29")
        assert result.end_shortfall is True

    def test_dark_held_ticker_in_open_run_still_clips_and_flags(self):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-15",
            requested_end=date(2024, 3, 15),
            open_run=True,
            held_end="2024-02-15",
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        assert result.period_returns.index[-1] == pd.Timestamp("2024-01-31")
        assert result.end_shortfall is True

    def test_open_period_window_matches_signal_close(self):
        prices, next_model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-15",
            requested_end=date(2024, 3, 15),
            open_run=True,
        )
        signal_model = replace(next_model, trade_execution="signal_close")

        next_result = _run_bounded_execution_case(prices, next_model, allocation)
        signal_result = _run_bounded_execution_case(prices, signal_model, allocation)

        assert next_result.period_returns.index.equals(
            signal_result.period_returns.index
        )
        assert next_result.effective_end == signal_result.effective_end
        assert next_result.end_shortfall is signal_result.end_shortfall is False

    @pytest.mark.parametrize("trading_frequency", ["D", "B"])
    def test_daily_open_edge_books_zero_percent_terminal_row(
        self, trading_frequency: str
    ):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-15",
            requested_end=date(2024, 3, 15),
            open_run=True,
            trading_frequency=trading_frequency,
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        assert result.period_returns.index[-1] == pd.Timestamp("2024-03-15")
        assert np.isclose(result.period_returns.iloc[-1], 0.0)
        assert result.end_shortfall is False

    def test_weekly_open_edge_books_terminal_week(self):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-13",
            requested_end=date(2024, 3, 13),
            open_run=True,
            trading_frequency="W-FRI",
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        assert result.period_returns.index[-1] == pd.Timestamp("2024-03-15")
        assert result.end_shortfall is False

    def test_weekly_historical_exhaustion_clips_terminal_week(self):
        prices, model, allocation = _make_bounded_execution_case(
            signal_end="2024-03-15",
            requested_end=date(2024, 3, 15),
            open_run=False,
            trading_frequency="W-FRI",
        )

        result = _run_bounded_execution_case(prices, model, allocation)

        assert result.period_returns.index[-1] == pd.Timestamp("2024-03-08")
        assert result.end_shortfall is True

    def test_required_set_clips_before_return_alignment(self):
        index = pd.date_range("1998-01-31", periods=3, freq="ME")
        weights = pd.DataFrame({"SPY": [1.0] * 3}, index=index)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0, float("nan")], "CASH": [10.0, 10.1, 10.2]},
            index=index,
        )

        clipped, did_clip, _ = _clip_unexecutable_tail(weights, period_prices, "CASH")

        assert did_clip is True
        assert clipped.index.equals(index[:2])

    def test_risk_free_is_required_for_tail(self):
        index = pd.date_range("1998-01-31", periods=3, freq="ME")
        weights = pd.DataFrame({"SPY": [1.0] * 3}, index=index)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0, 120.0], "CASH": [10.0, 10.1, float("nan")]},
            index=index,
        )

        clipped, did_clip, _ = _clip_unexecutable_tail(weights, period_prices, "CASH")

        assert did_clip is True
        assert clipped.index.equals(index[:2])

    def test_run_exposes_shifted_non_nan_risk_free_contract(self):
        prices, model = _make_execution_prices()
        period_index = prices.prices.resample("ME").last().index
        allocation = _make_allocation(
            period_index,
            ["SPY"],
            [[1.0]] * len(period_index),
        )

        result = SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(period_index),
            _make_passthrough_signals(period_index),
            _make_passthrough_decisions(period_index),
            model,
        )
        sampled = _compute_execution_period_prices(prices, model)
        expected = _compute_execution_asset_returns(sampled, period_index)
        expected = expected.reindex(result.period_returns.index)["CASH"]

        pd.testing.assert_series_equal(
            result.rf_period_returns,
            expected.rename("rf_period_return"),
            check_exact=True,
        )
        assert not result.rf_period_returns.isna().any()

    def test_genuine_data_end_clips_run_and_sets_end_shortfall(self):
        spy_index = pd.date_range("2023-09-01", "2023-12-29", freq="B")
        reference_index = pd.date_range("2023-09-01", "2024-01-02", freq="B")
        execution = pd.DataFrame(
            {
                "SPY": pd.Series(range(len(spy_index)), index=spy_index) + 100.0,
                "CASH": pd.Series(range(len(reference_index)), index=reference_index)
                + 10.0,
                "BM": pd.Series(range(len(reference_index)), index=reference_index)
                + 200.0,
            }
        )
        signal = execution.loc[:"2023-12-31"]
        prices = PriceData(
            prices=signal,
            returns=signal.pct_change(),
            availability=signal.notna(),
            date_range=(signal.index[0].date(), signal.index[-1].date()),
            tickers=list(signal.columns),
            source_frequencies={ticker: "D" for ticker in signal.columns},
            execution_prices=execution.ffill(),
            native_observations={
                "SPY": execution["SPY"].dropna(),
                "CASH": execution["CASH"].dropna(),
                "BM": execution["BM"].dropna(),
            },
            terminal_observations={
                "SPY": None,
                "CASH": pd.Timestamp("2024-01-01"),
                "BM": pd.Timestamp("2024-01-01"),
            },
        )
        model = replace(
            _make_model(
                start_date=date(2023, 10, 1),
                end_date=date(2023, 12, 31),
                offensive=["SPY"],
                defensive=[],
                benchmark="BM",
            ),
            trade_execution="next_close",
        )
        period_index = signal.resample("ME").last().index
        allocation = _make_allocation(
            period_index,
            ["SPY"],
            [[1.0]] * len(period_index),
        )

        result = SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(period_index),
            _make_passthrough_signals(period_index),
            _make_passthrough_decisions(period_index),
            model,
        )

        assert result.end_shortfall is True
        assert result.period_returns.index[-1] == pd.Timestamp("2023-11-30")
        assert not result.period_returns.isna().any()


def _make_allocation(
    index: pd.DatetimeIndex,
    tickers: list[str],
    rows: list[list[float | None]],
    chosen_universe_assets: dict[str, pd.DataFrame] | None = None,
) -> AllocationSeries:
    """Build a minimal AllocationSeries for simulation tests."""
    weights = _make_weights(index, tickers, rows)
    possession = pd.Series(
        ["offensive"] * len(index), index=index, dtype=object, name="possession"
    )
    chosen_assets = pd.DataFrame(
        {"final_asset_1": ["SPY"] * len(index)}, index=index, dtype=object
    )
    if chosen_universe_assets is None:
        defensive_ticker = tickers[1] if len(tickers) > 1 else tickers[0]
        chosen_universe_assets = {
            "offensive": pd.DataFrame(
                {"next_asset_1": [tickers[0]] * len(index)}, index=index
            ),
            "defensive": pd.DataFrame(
                {"next_asset_1": [defensive_ticker] * len(index)}, index=index
            ),
        }
    signal_period = index.to_series().shift(1).rename("signal_period")
    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        chosen_universe_assets=chosen_universe_assets,
        signal_period=signal_period,
    )


def _make_passthrough_signals(index: pd.DatetimeIndex) -> SignalData:
    """Build a minimal SignalData stub for pass-through tests."""
    return SignalData(
        by_universe={
            "possession": pd.DataFrame(
                {"next_possession": ["offensive"] * len(index)}, index=index
            ),
            "offensive": pd.DataFrame(
                {"next_asset_1": ["SPY"] * len(index)}, index=index
            ),
            "defensive": pd.DataFrame(
                {"next_asset_1": ["AGG"] * len(index)}, index=index
            ),
        },
        trading_frequency="ME",
    )


def _make_passthrough_decisions(index: pd.DatetimeIndex) -> DecisionData:
    """Build a minimal DecisionData stub for pass-through tests."""
    return DecisionData(
        decisions=pd.DataFrame(
            {
                "signal_reason": ["best_asset"] * len(index),
                "final_reason": ["best_asset"] * len(index),
                "overridden": [False] * len(index),
                "override_cause": [None] * len(index),
            },
            index=index,
            dtype=object,
        ),
        final_assets=pd.DataFrame(
            {"final_asset_1": ["SPY"] * len(index)}, index=index, dtype=object
        ),
        universe_assets={
            "offensive": pd.DataFrame(
                {"next_asset_1": ["SPY"] * len(index)}, index=index
            ),
            "defensive": pd.DataFrame(
                {"next_asset_1": ["AGG"] * len(index)}, index=index
            ),
        },
        final_possession=pd.Series(
            ["offensive"] * len(index), index=index, dtype=object
        ),
        trading_frequency="ME",
    )


def _make_passthrough_indicators(
    index: pd.DatetimeIndex,
    tickers: list[str] | None = None,
) -> IndicatorData:
    """
    Build a minimal IndicatorData stub for pass-through tests.

    Creates a single "offensive" universe DataFrame with a MultiIndex (ticker, "LBP")
    column structure, all values 0.10 (a plausible LBP score).
    """
    tickers = tickers or ["SPY", "AGG"]
    mi = pd.MultiIndex.from_product([tickers, ["LBP"]], names=["ticker", "indicator"])
    df = pd.DataFrame(0.10, index=index, columns=mi)
    return IndicatorData(
        by_universe={"offensive": df},
        trading_frequency="ME",
    )


def _make_period_prices(
    tickers: list[str],
    returns_by_ticker: dict[str, list[float]],
    start: str = "1998-01-31",
) -> pd.DataFrame:
    """
    Build a period_prices DataFrame from known per-period returns.

    Start price = 100.0 for all tickers; subsequent prices compound by return.
    Returns n+1 rows (one anchor row before the first live period).
    """
    n = len(next(iter(returns_by_ticker.values()))) + 1
    idx = pd.date_range(start=start, periods=n, freq="ME")
    data = {}
    for ticker in tickers:
        rets = returns_by_ticker.get(ticker, [0.0] * (n - 1))
        prices = [100.0]
        for r in rets:
            prices.append(prices[-1] * (1 + r))
        data[ticker] = prices
    return pd.DataFrame(data, index=idx)


def _make_score_indicators(
    index: pd.DatetimeIndex,
    scores_by_role: dict[str, dict[str, list[float]]],
    trading_frequency: str = "ME",
) -> IndicatorData:
    """Build contract-shaped LBP score frames for selected universe roles."""
    by_universe: dict[str, pd.DataFrame] = {}
    for role, values in scores_by_role.items():
        frame = pd.DataFrame(values, index=index, dtype=float)
        frame.columns = pd.MultiIndex.from_tuples(
            [(ticker, "lbp_score") for ticker in frame.columns],
            names=["ticker", "indicator"],
        )
        by_universe[role] = frame
    return IndicatorData(
        by_universe=by_universe,
        trading_frequency=trading_frequency,
    )


# ===========================================================================
# TestLeadingAssetShortfalls
# ===========================================================================


class TestLeadingAssetShortfalls:
    """Leading selectability is measured on Simulation's authoritative grid."""

    def test_taa_counts_score_warmup_and_later_data_start_exactly(self):
        index = _make_monthly_index(5)
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        model.possession_tickers = [TickerConfig("VEU", "YF")]
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"VEU": [np.nan, np.nan, 0.1, 0.2, 0.3]},
                "offensive": {"SPY": [np.nan, np.nan, np.nan, 0.1, 0.2]},
                "defensive": {"AGG": [0.1] * 5},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [
            AssetLeadingShortfall("VEU", "possession", 2),
            AssetLeadingShortfall("SPY", "offensive", 3),
        ]

    def test_same_ticker_keeps_distinct_role_counts(self):
        index = _make_monthly_index(4)
        model = _make_model(offensive=["DUAL"], defensive=["DUAL"])
        model.possession_tickers = [TickerConfig("POSS", "YF")]
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"POSS": [0.1] * 4},
                "offensive": {"DUAL": [np.nan, 0.1, 0.2, 0.3]},
                "defensive": {"DUAL": [np.nan, np.nan, 0.1, 0.2]},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [
            AssetLeadingShortfall("DUAL", "offensive", 1),
            AssetLeadingShortfall("DUAL", "defensive", 2),
        ]

    def test_derived_possession_with_shared_lbp_collapses_to_offensive_only(self):
        # possession_tickers empty -> possession universe is derived from
        # offensive. With a shared (default) LBP the possession scores are
        # identical to the offensive scores, so the duplicate possession-role
        # entry is dropped and only the offensive one is reported.
        index = _make_monthly_index(3)
        model = _make_model(offensive=["VEU"], defensive=["AGG"])
        model.taa_config = TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        )
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"CASH": [0.0] * 3, "VEU": [np.nan, 0.1, 0.2]},
                "offensive": {"VEU": [np.nan, 0.1, 0.2]},
                "defensive": {"AGG": [0.1] * 3},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [AssetLeadingShortfall("VEU", "offensive", 1)]

    def test_derived_possession_kept_when_possession_lbp_diverges(self):
        # A distinct possession_lbp means the derived possession scores differ
        # from the offensive scores, so the possession-role shortfall is a real,
        # separate signal and must be reported alongside the offensive one.
        index = _make_monthly_index(3)
        model = _make_model(offensive=["VEU"], defensive=["AGG"])
        model.taa_config = TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100]),
            possession_lbp=LbpConfig(lengths=[2], units=["M"], weights=[100]),
        )
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"CASH": [0.0] * 3, "VEU": [np.nan, np.nan, 0.2]},
                "offensive": {"VEU": [np.nan, 0.1, 0.2]},
                "defensive": {"AGG": [0.1] * 3},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [
            AssetLeadingShortfall("VEU", "possession", 2),
            AssetLeadingShortfall("VEU", "offensive", 1),
        ]

    def test_duplicate_member_is_reported_once_per_role(self):
        # A duplicated offensive ticker yields exactly one offensive entry.
        # Derived possession shares the default LBP, so it collapses away.
        index = _make_monthly_index(2)
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        model.offensive_tickers.append(TickerConfig("SPY", "YF"))
        model.taa_config = TaaConfig(
            default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
        )
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"SPY": [np.nan, 0.1]},
                "offensive": {"SPY": [np.nan, 0.1]},
                "defensive": {"AGG": [0.1, 0.1]},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [AssetLeadingShortfall("SPY", "offensive", 1)]

    @pytest.mark.parametrize("possession_mode", ["ABSOLUTE", "BREADTH"])
    def test_incidental_risk_free_score_is_excluded(self, possession_mode):
        index = _make_monthly_index(2)
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        model.possession_tickers = [TickerConfig("POSS", "YF")]
        model.taa_config = TaaConfig(possession_mode=possession_mode)
        indicators = _make_score_indicators(
            index,
            {
                "possession": {
                    "CASH": [np.nan, np.nan],
                    "POSS": [0.1, 0.1],
                },
                "offensive": {"SPY": [0.1, 0.1]},
                "defensive": {"AGG": [0.1, 0.1]},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == []

    def test_risk_free_symbol_configured_as_member_is_reported(self):
        index = _make_monthly_index(2)
        model = _make_model(offensive=["CASH"], defensive=["AGG"])
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"CASH": [np.nan, 0.0]},
                "offensive": {"CASH": [np.nan, 0.0]},
                "defensive": {"AGG": [0.1, 0.1]},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [
            AssetLeadingShortfall("CASH", "possession", 1),
            AssetLeadingShortfall("CASH", "offensive", 1),
        ]

    def test_missing_effective_score_column_is_full_window(self):
        index = _make_monthly_index(3)
        model = _make_model(offensive=["MISSING"], defensive=["AGG"])
        model.possession_tickers = [TickerConfig("POSS", "YF")]
        indicators = _make_score_indicators(
            index,
            {
                "possession": {"POSS": [0.1] * 3},
                "offensive": {"OTHER": [0.1] * 3},
                "defensive": {"AGG": [0.1] * 3},
            },
        )

        actual = _leading_asset_shortfalls(model, indicators, pd.DataFrame(), index)

        assert actual == [AssetLeadingShortfall("MISSING", "offensive", 3)]

    def test_unavailable_run_crossing_start_is_counted_from_window_start(self):
        full_index = _make_monthly_index(5, start="1997-12-31")
        window_index = full_index[1:]
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        model.possession_tickers = [TickerConfig("VEU", "YF")]
        indicators = _make_score_indicators(
            full_index,
            {
                "possession": {"VEU": [0.2, np.nan, np.nan, 0.1, 0.2]},
                "offensive": {"SPY": [0.1] * 5},
                "defensive": {"AGG": [0.1] * 5},
            },
        )

        actual = _leading_asset_shortfalls(
            model, indicators, pd.DataFrame(), window_index
        )

        assert actual == [AssetLeadingShortfall("VEU", "possession", 2)]

    @pytest.mark.parametrize(
        ("frequency", "window_index"),
        [
            ("ME", pd.DatetimeIndex(["2026-01-31", "2026-02-28"])),
            ("W-FRI", pd.DatetimeIndex(["2026-01-02", "2026-01-09"])),
        ],
    )
    def test_authoritative_grid_counts_period_label_after_open_end_date(
        self, frequency, window_index
    ):
        model = _make_model(
            start_date=date(2026, 1, 1),
            end_date=date(2026, 2, 15),
            trading_frequency=frequency,
            offensive=["SPY"],
            defensive=["AGG"],
        )
        model.possession_tickers = [TickerConfig("POSS", "YF")]
        indicators = _make_score_indicators(
            window_index,
            {
                "possession": {"POSS": [np.nan, np.nan]},
                "offensive": {"SPY": [0.1, 0.1]},
                "defensive": {"AGG": [0.1, 0.1]},
            },
            trading_frequency=frequency,
        )

        actual = _leading_asset_shortfalls(
            model, indicators, pd.DataFrame(), window_index
        )

        assert actual == [AssetLeadingShortfall("POSS", "possession", 2)]

    def test_buy_and_hold_uses_resampled_availability_and_handles_absent_ticker(self):
        window_index = _make_monthly_index(3)
        daily_index = pd.date_range("1998-01-01", "1998-03-31", freq="D")
        model = _make_model()
        model.strategy = "PORTFOLIO"
        model.tickers = [TickerConfig("LATE", "YF"), TickerConfig("ABSENT", "YF")]
        availability = pd.DataFrame({"LATE": True}, index=daily_index)
        availability.loc[:"1998-01-31", "LATE"] = False
        indicators = IndicatorData(by_universe={}, trading_frequency="ME")

        actual = _leading_asset_shortfalls(
            model, indicators, availability, window_index
        )

        assert actual == [
            AssetLeadingShortfall("LATE", None, 1),
            AssetLeadingShortfall("ABSENT", None, 3),
        ]

    def test_buy_and_hold_membership_late_availability_is_explained(self):
        window_index = _make_monthly_index(3)
        daily_index = pd.date_range("1998-01-01", "1998-03-31", freq="D")
        model = _make_model()
        model.strategy = "PORTFOLIO"
        model.tickers = [
            TickerConfig(
                "LATE",
                "YF",
                membership=((date(1998, 1, 1), None),),
            )
        ]
        availability = pd.DataFrame({"LATE": True}, index=daily_index)
        availability.loc[:"1998-01-31", "LATE"] = False
        indicators = IndicatorData(by_universe={}, trading_frequency="ME")

        actual = _leading_asset_shortfalls(
            model, indicators, availability, window_index
        )

        assert actual == [
            AssetLeadingShortfall("LATE", None, 1, membership_explained=True)
        ]

    @pytest.mark.parametrize("column_present", [True, False])
    def test_buy_and_hold_membership_never_usable_stays_unexplained(
        self, column_present
    ):
        window_index = _make_monthly_index(3)
        daily_index = pd.date_range("1998-01-01", "1998-03-31", freq="D")
        model = _make_model()
        model.strategy = "PORTFOLIO"
        model.tickers = [
            TickerConfig(
                "DARK",
                "YF",
                membership=((date(1998, 1, 1), None),),
            )
        ]
        availability = pd.DataFrame(index=daily_index)
        if column_present:
            availability["DARK"] = False
        indicators = IndicatorData(by_universe={}, trading_frequency="ME")

        actual = _leading_asset_shortfalls(
            model, indicators, availability, window_index
        )

        assert actual == [AssetLeadingShortfall("DARK", None, 3)]

    def test_run_populates_shortfalls_using_pre_clip_window_grid(self):
        daily_index = pd.date_range("1997-12-01", "1998-03-15", freq="D")
        prices = _make_prices(["SPY", "AGG"], daily_index)
        period_index = prices.prices.resample("ME").last().index
        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 3, 15),
            offensive=["SPY"],
            defensive=["AGG"],
        )
        allocation = _make_allocation(
            period_index,
            ["SPY", "AGG"],
            [[0.5, 0.5]] * len(period_index),
        )
        indicators = _make_score_indicators(
            period_index,
            {
                "possession": {"CASH": [0.0] * 4, "SPY": [0.1, np.nan, 0.1, 0.1]},
                "offensive": {"SPY": [0.1, np.nan, 0.1, 0.1]},
                "defensive": {"AGG": [0.1] * 4},
            },
        )

        result = SimulationLayer().run(
            allocation,
            prices,
            indicators,
            _make_passthrough_signals(period_index),
            _make_passthrough_decisions(period_index),
            model,
        )

        assert result.portfolio_value.index[-1] == pd.Timestamp("1998-03-31")
        assert result.leading_asset_shortfalls == [
            AssetLeadingShortfall("SPY", "possession", 1),
            AssetLeadingShortfall("SPY", "offensive", 1),
        ]


# ===========================================================================
# TestWarmupTruncation
# ===========================================================================


class TestWarmupTruncation:
    """Warmup rows are dropped correctly; start_date boundary is inclusive."""

    def test_rows_before_start_date_are_dropped(self):
        """All rows with index.date < start_date must be removed."""
        index = _make_monthly_index(6, start="1997-08-31")
        # index: 1997-08-31, 1997-09-30, ..., 1998-01-31
        tickers = ["SPY"]
        rows = [None, None, [1.0], [1.0], [1.0], [1.0]]
        weights = _make_weights(index, tickers, rows)

        start_date = date(1998, 1, 1)
        result = _truncate_weights(weights, start_date)

        # Only 1998-01-31 should survive
        assert len(result) == 1
        assert result.index[0].date() == date(1998, 1, 31)

    def test_start_date_row_is_included(self):
        """Row on start_date (or first period >= start_date) must be present."""
        index = pd.DatetimeIndex(["1997-12-31", "1998-01-31", "1998-02-28"])
        weights = pd.DataFrame(
            {"SPY": [float("nan"), 1.0, 1.0]}, index=index, dtype=float
        )
        result = _truncate_weights(weights, date(1998, 1, 1))
        assert pd.Timestamp("1998-01-31") in result.index

    def test_row_count_matches_live_periods(self):
        """Row count after truncation equals periods on or after start_date."""
        index = _make_monthly_index(12, start="1997-01-31")
        tickers = ["SPY"]
        rows = [None] * 3 + [[1.0]] * 9
        weights = _make_weights(index, tickers, rows)

        # start_date = 1997-04-01 → keeps 1997-04-30 through 1997-12-31 = 9 rows
        result = _truncate_weights(weights, date(1997, 4, 1))
        assert len(result) == 9

    def test_no_warmup_rows_in_result(self):
        """After truncation, no NaN rows should remain (assuming start_date covers live data)."""
        index = _make_monthly_index(6, start="1997-08-31")
        tickers = ["SPY"]
        rows = [None, None, [1.0], [1.0], [1.0], [1.0]]
        weights = _make_weights(index, tickers, rows)

        result = _truncate_weights(weights, date(1997, 10, 1))
        # 4 live rows: 1997-10-31 through 1998-01-31
        assert not result.isna().all(axis=1).any()

    def test_all_rows_live_when_start_date_before_index(self):
        """If start_date precedes the entire index, all rows are retained."""
        index = _make_monthly_index(4, start="1998-01-31")
        tickers = ["SPY"]
        rows = [[1.0]] * 4
        weights = _make_weights(index, tickers, rows)

        result = _truncate_weights(weights, date(1990, 1, 1))
        assert len(result) == 4

    def test_portfolio_value_first_date_is_on_or_after_start_date(self):
        """BacktestResult.portfolio_value must start on or after model.start_date."""
        # 3 warmup + 6 live months
        index = _make_monthly_index(9, start="1997-10-31")
        tickers = ["SPY"]

        # Build daily prices covering the full window
        daily = pd.date_range("1997-10-01", "1998-06-30", freq="B")
        # SPY rises steadily: 100 → ~109 over the window
        spy_prices = [100.0 + i * 0.05 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        # Live rows: SPY = 1.0 weight
        rows = [None, None, None] + [[1.0]] * 6
        allocation = _make_allocation(index, tickers, rows)

        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 6, 30),
            start_balance=10_000.0,
        )
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        assert result.portfolio_value.index[0].date() >= model.start_date


# ===========================================================================
# TestPeriodReturns
# ===========================================================================


class TestPeriodReturns:
    """Asset return computation and weighted dot product."""

    def test_single_asset_known_return(self):
        """Single ticker, known price path → known period return."""
        # Prices: Jan=100, Feb=105, Mar=102
        # Returns: Jan=NaN (no prior), Feb=+5%, Mar=-2.857%
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28", "1998-03-31"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0, 102.0]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float)

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Feb return: 105/100 - 1 = 0.05
        assert np.isclose(period_returns.loc["1998-02-28"], 0.05, rtol=1e-6)
        # Mar return: 102/105 - 1 ≈ -0.028571
        assert np.isclose(period_returns.loc["1998-03-31"], -2.0 / 70.0, rtol=1e-6)

    def test_zero_weight_ticker_contributes_nothing(self):
        """Ticker with weight=0.0 must not affect the period return."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0], "AGG": [50.0, 200.0]},
            index=index,
            dtype=float,
        )
        # SPY: full weight. AGG: huge return but zero weight.
        weights = pd.DataFrame(
            {"SPY": [1.0, 1.0], "AGG": [0.0, 0.0]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Only SPY's return should appear: 110/100 - 1 = 0.10
        assert np.isclose(period_returns.loc["1998-02-28"], 0.10, rtol=1e-6)

    def test_period_returns_has_no_nan_after_fill(self):
        """period_returns must contain no NaN values after _compute_period_returns."""
        index = _make_monthly_index(4)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 102.0, 104.0, 103.0]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0] * 4}, index=index, dtype=float)

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        assert not period_returns.isna().any()

    def test_period_returns_series_name(self):
        """period_returns Series must be named 'period_return'."""
        index = _make_monthly_index(3)
        period_prices = pd.DataFrame({"SPY": [100.0, 102.0, 104.0]}, index=index)
        weights = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float)

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        assert period_returns.name == "period_return"

    def test_compute_period_prices_takes_last_price_of_period(self):
        """_compute_period_prices must use the last daily price of each month."""
        # Build a daily index for Jan-Feb 1998
        daily = pd.date_range("1998-01-01", "1998-02-28", freq="B")
        prices_list = list(range(1, len(daily) + 1))  # 1, 2, 3, ...
        prices_df = pd.DataFrame({"SPY": prices_list}, index=daily, dtype=float)

        result = _compute_period_prices(prices_df, "ME")

        # Jan last business day — must be 1998-01-30 (price = 22, the last B-day in Jan)
        jan_last_bday = pd.date_range("1998-01-01", "1998-01-31", freq="B")[-1]
        jan_price = prices_df.loc[jan_last_bday, "SPY"]
        assert result.loc["1998-01-31", "SPY"] == jan_price


# ===========================================================================
# TestPortfolioValue
# ===========================================================================


class TestPortfolioValue:
    """Compounding correctness and start_balance application."""

    def test_single_period_compounds_correctly(self):
        """portfolio_value[0] = start_balance * (1 + period_return[0])."""
        index = _make_monthly_index(1)
        returns = pd.Series([0.05], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert np.isclose(pv.iloc[0], 10_500.0, rtol=1e-9)

    def test_compounding_over_multiple_periods(self):
        """portfolio_value compounds correctly: start * product(1 + r_i)."""
        index = _make_monthly_index(3)
        # +10%, -5%, +8%
        returns = pd.Series([0.10, -0.05, 0.08], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        expected_0 = 10_000.0 * 1.10
        expected_1 = expected_0 * 0.95
        expected_2 = expected_1 * 1.08

        assert np.isclose(pv.iloc[0], expected_0, rtol=1e-9)
        assert np.isclose(pv.iloc[1], expected_1, rtol=1e-9)
        assert np.isclose(pv.iloc[2], expected_2, rtol=1e-9)

    def test_zero_return_period_holds_value(self):
        """A 0.0 period return must leave portfolio_value unchanged."""
        index = _make_monthly_index(3)
        returns = pd.Series([0.05, 0.0, 0.03], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert np.isclose(pv.iloc[1], pv.iloc[0], rtol=1e-9)

    def test_portfolio_value_series_name(self):
        """portfolio_value Series must be named 'portfolio_value'."""
        index = _make_monthly_index(2)
        returns = pd.Series([0.01, 0.02], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.name == "portfolio_value"

    def test_portfolio_value_index_matches_period_returns(self):
        """portfolio_value index must be identical to period_returns index."""
        index = _make_monthly_index(5)
        returns = pd.Series([0.01] * 5, index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.index.equals(returns.index)

    def test_negative_return_reduces_value(self):
        """A negative return must reduce portfolio_value below start_balance."""
        index = _make_monthly_index(1)
        returns = pd.Series([-0.10], index=index, name="period_return")
        pv = _compute_portfolio_value(returns, 10_000.0)

        assert pv.iloc[0] < 10_000.0
        assert np.isclose(pv.iloc[0], 9_000.0, rtol=1e-9)


# ===========================================================================
# TestWeightAlignment
# ===========================================================================


class TestWeightAlignment:
    """reindex ffill behaviour; DEBUG logging when ffill fires."""

    def test_aligned_index_no_ffill_needed(self):
        """When weights_index matches period_prices index exactly, no ffill is needed."""
        index = _make_monthly_index(4)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 102.0, 104.0, 103.0]}, index=index, dtype=float
        )
        result = _compute_asset_returns(period_prices, index)

        # Result index must match weights_index exactly
        assert result.index.equals(index)

    def test_ffill_resolves_calendar_mismatch(self):
        """Weights index dates not in period_prices are filled from the prior period."""
        # period_prices has "business-day" month-ends; weights has calendar month-ends
        prices_index = pd.DatetimeIndex(["1998-01-30", "1998-02-27"])  # Fri
        weights_index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])  # Sat (calendar)
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0]}, index=prices_index, dtype=float
        )

        result = _compute_asset_returns(period_prices, weights_index)

        # Result must be indexed to weights_index
        assert result.index.equals(weights_index)
        # 1998-02-28 not in prices_index → filled from 1998-02-27 → return = 105/100-1 = 0.05
        assert np.isclose(result.loc["1998-02-28", "SPY"], 0.05, rtol=1e-6)

    def test_ffill_logs_debug_message(self, caplog):
        """A DEBUG message must be emitted when any weights_index date requires ffill."""
        prices_index = pd.DatetimeIndex(["1998-01-30", "1998-02-27"])
        weights_index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 105.0]}, index=prices_index, dtype=float
        )

        with caplog.at_level(logging.DEBUG, logger="tassall.simulation"):
            _compute_asset_returns(period_prices, weights_index)

        assert any("ffill" in record.message.lower() for record in caplog.records), (
            "Expected a DEBUG log mentioning ffill for misaligned dates"
        )


# ===========================================================================
# TestMultiAsset
# ===========================================================================


class TestMultiAsset:
    """Multi-ticker dot product with equal weights."""

    def test_two_asset_equal_weight_return_is_average(self):
        """50/50 split across two assets → period return = average of the two returns."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {"SPY": [100.0, 110.0], "AGG": [100.0, 104.0]},
            index=index,
            dtype=float,
        )
        weights = pd.DataFrame(
            {"SPY": [0.5, 0.5], "AGG": [0.5, 0.5]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # SPY return Feb: +10%, AGG return Feb: +4% → portfolio: +7%
        expected = (0.10 + 0.04) / 2
        assert np.isclose(period_returns.loc["1998-02-28"], expected, rtol=1e-9)

    def test_three_asset_equal_weight(self):
        """1/3 weight each across three assets → return = arithmetic mean."""
        index = pd.DatetimeIndex(["1998-01-31", "1998-02-28"])
        period_prices = pd.DataFrame(
            {
                "SPY": [100.0, 106.0],
                "AGG": [100.0, 102.0],
                "GLD": [100.0, 109.0],
            },
            index=index,
            dtype=float,
        )
        w = 1.0 / 3.0
        weights = pd.DataFrame(
            {"SPY": [w, w], "AGG": [w, w], "GLD": [w, w]},
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        expected = (0.06 + 0.02 + 0.09) / 3
        assert np.isclose(period_returns.loc["1998-02-28"], expected, rtol=1e-9)

    def test_alternating_offensive_defensive_dot_product(self):
        """Weights switching between tickers month-to-month compute correctly."""
        index = pd.DatetimeIndex(
            ["1998-01-31", "1998-02-28", "1998-03-31", "1998-04-30"]
        )
        period_prices = pd.DataFrame(
            {
                "SPY": [100.0, 105.0, 103.0, 108.0],
                "AGG": [100.0, 101.0, 102.0, 100.5],
            },
            index=index,
            dtype=float,
        )
        # Month 1: SPY=1.0, AGG=0.0
        # Month 2: SPY=0.0, AGG=1.0
        # Month 3: SPY=1.0, AGG=0.0
        # Month 4: SPY=0.0, AGG=1.0
        weights = pd.DataFrame(
            {
                "SPY": [1.0, 0.0, 1.0, 0.0],
                "AGG": [0.0, 1.0, 0.0, 1.0],
            },
            index=index,
            dtype=float,
        )

        asset_returns = _compute_asset_returns(period_prices, index)
        period_returns = _compute_period_returns(weights, asset_returns)

        # Feb: SPY weight=0 → use AGG return = 101/100-1 = 0.01
        assert np.isclose(period_returns.loc["1998-02-28"], 0.01, rtol=1e-6)
        # Mar: SPY weight=1 → SPY return = 103/105-1 ≈ -0.019048
        assert np.isclose(
            period_returns.loc["1998-03-31"], 103.0 / 105.0 - 1.0, rtol=1e-6
        )


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    """NaN in live returns, single-period backtest, flat prices, contract fields."""

    def test_nan_live_return_treated_as_zero(self):
        """NaN asset return in live period must be treated as 0.0 (hold at prior value)."""
        index = _make_monthly_index(3)
        # SPY has a NaN return in the second period
        asset_returns = pd.DataFrame(
            {"SPY": [0.05, float("nan"), 0.03]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index, dtype=float)

        period_returns = _compute_period_returns(weights, asset_returns)

        # Second period: NaN → 0.0
        assert np.isclose(period_returns.iloc[1], 0.0, rtol=1e-9)
        # Other periods unaffected
        assert np.isclose(period_returns.iloc[0], 0.05, rtol=1e-9)
        assert np.isclose(period_returns.iloc[2], 0.03, rtol=1e-9)

    def test_nan_live_return_logs_debug(self, caplog):
        """A DEBUG log must be emitted when a NaN return is found in the live period."""
        index = _make_monthly_index(2)
        asset_returns = pd.DataFrame(
            {"SPY": [float("nan"), 0.03]}, index=index, dtype=float
        )
        weights = pd.DataFrame({"SPY": [1.0, 1.0]}, index=index, dtype=float)

        with caplog.at_level(logging.DEBUG, logger="tassall.simulation"):
            _compute_period_returns(weights, asset_returns)

        assert any(record.levelno == logging.DEBUG for record in caplog.records), (
            "Expected a DEBUG log for NaN period return"
        )

    def test_single_period_backtest(self):
        """A one-period backtest produces a single-row BacktestResult."""
        index = _make_monthly_index(1, start="1998-01-31")
        tickers = ["SPY"]

        daily = pd.date_range("1997-12-01", "1998-01-31", freq="B")
        # Dec end ~100, Jan end ~105
        n = len(daily)
        mid = n // 2
        spy_prices = [100.0] * mid + [105.0] * (n - mid)
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        allocation = _make_allocation(index, tickers, [[1.0]])
        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 1, 31),
            start_balance=10_000.0,
        )
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        assert len(result.portfolio_value) == 1
        assert len(result.period_returns) == 1

    def test_flat_prices_produce_zero_returns_and_flat_portfolio(self):
        """Flat prices (no change) → 0% returns and portfolio stays at start_balance."""
        index = _make_monthly_index(4)
        tickers = ["SPY"]

        # All prices flat at 100.0
        daily = pd.date_range("1997-09-01", "1998-01-31", freq="B")
        prices = _make_prices(["SPY"], daily, {"SPY": [100.0] * len(daily)})

        rows = [[1.0]] * 4
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1), start_balance=10_000.0)
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        # All period returns should be 0.0
        assert np.allclose(result.period_returns.values, 0.0, atol=1e-10)
        # All portfolio values should equal start_balance
        assert np.allclose(result.portfolio_value.values, 10_000.0, atol=1e-6)

    def test_backtest_result_contract_fields(self):
        """BacktestResult must carry all contracted fields with correct types."""
        index = _make_monthly_index(3)
        tickers = ["SPY"]

        daily = pd.date_range("1997-10-01", "1998-03-31", freq="B")
        spy_prices = [100.0 + i * 0.1 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 3
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        assert isinstance(result, BacktestResult)
        assert isinstance(result.portfolio_value, pd.Series)
        assert isinstance(result.period_returns, pd.Series)
        assert isinstance(result.allocations, AllocationSeries)
        assert isinstance(result.price_data, PriceData)
        assert isinstance(result.indicator_data, IndicatorData)
        assert isinstance(result.signal_data, SignalData)
        assert isinstance(result.decision_data, DecisionData)

    def test_passthrough_fields_are_identical_objects(self):
        """allocations, price_data, signal_data, decision_data must be the same
        objects passed in — not copies."""
        index = _make_monthly_index(3)
        tickers = ["SPY"]

        daily = pd.date_range("1997-10-01", "1998-03-31", freq="B")
        spy_prices = [100.0 + i * 0.1 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 3
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)
        indicators = _make_passthrough_indicators(allocation.weights.index)

        layer = SimulationLayer()
        result = layer.run(allocation, prices, indicators, signals, decisions, model)

        assert result.allocations is allocation
        assert result.price_data is prices
        assert result.indicator_data is indicators
        assert result.signal_data is signals
        assert result.decision_data is decisions

    def test_portfolio_value_no_nan(self):
        """portfolio_value must contain no NaN values in the live period."""
        index = _make_monthly_index(6)
        tickers = ["SPY"]

        daily = pd.date_range("1997-07-01", "1998-06-30", freq="B")
        spy_prices = [100.0 + i * 0.05 for i in range(len(daily))]
        prices = _make_prices(["SPY"], daily, {"SPY": spy_prices})

        rows = [[1.0]] * 6
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(start_date=date(1998, 1, 1), end_date=date(1998, 6, 30))
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        layer = SimulationLayer()
        result = layer.run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        assert not result.portfolio_value.isna().any()
        assert not result.period_returns.isna().any()


# ===========================================================================
# TestComputeDrawdownSeries
# ===========================================================================


class TestComputeDrawdownSeries:
    """Drawdown series invariants: always ≤ 0, zero at new peaks, correct values."""

    def _make_pv(self, values: list[float]) -> pd.Series:
        idx = _make_monthly_index(len(values))
        pv = pd.Series(values, index=idx, name="portfolio_value")
        return pv

    def test_always_non_positive(self):
        """All drawdown values must be <= 0."""
        pv = self._make_pv([10_000, 10_500, 9_800, 10_200, 9_500, 10_800])
        dd = _compute_drawdown_series(pv)
        assert (dd <= 0).all(), f"Positive drawdown values found:\n{dd[dd > 0]}"

    def test_zero_at_every_new_peak(self):
        """Drawdown is exactly 0.0 at each new equity peak."""
        pv = self._make_pv([10_000, 11_000, 10_500, 12_000, 11_000])
        dd = _compute_drawdown_series(pv)
        assert np.isclose(dd.iloc[0], 0.0)  # first point is always a peak
        assert np.isclose(dd.iloc[1], 0.0)  # new high at 11,000
        assert np.isclose(dd.iloc[3], 0.0)  # new high at 12,000

    def test_correct_drawdown_value(self):
        """drawdown = (current - peak) / peak."""
        # Peak at 10,000, trough at 8,000 → -0.20
        pv = self._make_pv([10_000, 10_000, 8_000])
        dd = _compute_drawdown_series(pv)
        assert np.isclose(dd.iloc[2], -0.20, atol=1e-6)

    def test_min_matches_max_drawdown(self):
        """min(drawdown_series) must equal the scalar max drawdown."""
        pv = self._make_pv([10_000, 12_000, 9_600, 11_000, 8_800, 13_000])
        dd = _compute_drawdown_series(pv)
        # Peak = 12,000, trough = 8,800
        expected = (8_800 - 12_000) / 12_000
        assert np.isclose(dd.min(), expected, atol=1e-6)

    def test_named_drawdown(self):
        """Returned series must be named 'drawdown'."""
        pv = self._make_pv([10_000, 9_500])
        dd = _compute_drawdown_series(pv)
        assert dd.name == "drawdown"

    def test_monotone_rising_all_zeros(self):
        """Monotone rising portfolio → all drawdowns are exactly 0."""
        pv = self._make_pv([10_000, 11_000, 12_000, 13_000])
        dd = _compute_drawdown_series(pv)
        assert np.allclose(dd.values, 0.0)

    def test_same_index_as_portfolio_value(self):
        """Drawdown series index matches portfolio_value index."""
        pv = self._make_pv([10_000, 9_500, 10_500])
        dd = _compute_drawdown_series(pv)
        assert dd.index.equals(pv.index)


# ===========================================================================
# TestUnifiedNaNBehavior — annual min_count, drawdown NaN columns, lookup guards
# ===========================================================================


class TestUnifiedNaNBehavior:
    def test_all_nan_year_is_nan_not_zero(self):
        """A column with NO valid periods in a year must produce a NaN annual
        return — not the empty-product 0.0% (min_count=1 regression guard)."""
        idx = _make_monthly_index(24, start="1998-01-31")  # 1998 + 1999
        col = [float("nan")] * 12 + [0.01] * 12  # 1998 all-NaN
        df = pd.DataFrame({"GSG": col, "SPY": [0.02] * 24}, index=idx)

        annual = _compute_all_annual_returns(df)

        assert pd.isna(annual.loc[1998, "GSG"]), (
            "All-NaN year must be NaN, not a fabricated 0.0%"
        )
        assert np.isclose(annual.loc[1999, "GSG"], (1.01**12) - 1, rtol=1e-6)
        assert np.isclose(annual.loc[1998, "SPY"], (1.02**12) - 1, rtol=1e-6)

    def test_partial_year_compounds_valid_periods_only(self):
        """Mid-year inception: the inception year compounds over the valid
        months only (partial-year return), matching prior behavior."""
        idx = _make_monthly_index(12, start="1998-01-31")
        col = [float("nan")] * 6 + [0.01] * 6  # starts in July
        df = pd.DataFrame({"GSG": col}, index=idx)

        annual = _compute_all_annual_returns(df)

        assert np.isclose(annual.loc[1998, "GSG"], (1.01**6) - 1, rtol=1e-6)

    def test_drawdown_all_nan_column_stays_nan(self):
        """A portfolio-values column with no valid data yields an all-NaN
        drawdown column (the valid.empty branch)."""
        idx = _make_monthly_index(4)
        pv = pd.DataFrame(
            {"model": [100.0, 110.0, 105.0, 120.0], "GSG": [float("nan")] * 4},
            index=idx,
        )
        dd = _compute_all_drawdowns(pv)
        assert dd["GSG"].isna().all()
        assert not dd["model"].isna().any()

    def test_drawdown_leading_nan_column(self):
        """Leading NaN (mid-window inception): drawdown is computed on the
        valid portion and reindexed back — NaN stays NaN, first valid value
        is a peak (0.0)."""
        idx = _make_monthly_index(5)
        pv = pd.DataFrame(
            {"GSG": [float("nan"), float("nan"), 100.0, 90.0, 110.0]},
            index=idx,
        )
        dd = _compute_all_drawdowns(pv)
        assert dd["GSG"].iloc[:2].isna().all()
        assert np.isclose(dd["GSG"].iloc[2], 0.0)  # first valid = peak
        assert np.isclose(dd["GSG"].iloc[3], -0.10)  # 90 vs 100 peak
        assert np.isclose(dd["GSG"].iloc[4], 0.0)  # new peak

    def test_benchmark_nan_filled_zero(self):
        """The benchmark column in period_returns_df fills NaN with 0.0 so it
        compounds gap-free (hold at prior value)."""
        # Prices: anchor, +2%, NaN gap, recovery — pct_change gives NaN at
        # the gap and the period after it.
        idx = pd.date_range("1997-12-31", periods=4, freq="ME")
        pp = pd.DataFrame(
            {
                "SPY": [100.0, 102.0, float("nan"), 104.0],
                "AGG": [100.0, 101.0, 102.0, 103.0],
            },
            index=idx,
        )
        weights_index = idx[1:]
        model = _make_model(benchmark="SPY", offensive=["SPY"], defensive=["AGG"])
        allocation = _make_allocation(
            weights_index,
            ["SPY", "AGG"],
            [[1.0, 0.0]] * len(weights_index),
        )
        model_rets = pd.Series([0.0] * 3, index=weights_index)

        df = _compute_all_period_returns(
            period_prices=pp,
            weights_index=weights_index,
            allocation=allocation,
            model=model,
            asset_tickers=_resolve_asset_tickers(model),
            model_period_returns=model_rets,
        )

        assert not df["SPY"].isna().any(), (
            "Benchmark column must be gap-free (NaN filled with 0.0)"
        )
        assert np.isclose(df["SPY"].iloc[0], 0.02)
        assert np.isclose(df["SPY"].iloc[1], 0.0)  # the filled gap

    def test_next_close_benchmark_trailing_nan_is_not_filled(self):
        idx = pd.date_range("1997-12-31", periods=4, freq="ME")
        period_prices = pd.DataFrame(
            {
                "SPY": [100.0, 102.0, 104.0, float("nan")],
                "AGG": [100.0, 101.0, 102.0, 103.0],
            },
            index=idx,
        )
        weights_index = idx[1:]
        model = replace(
            _make_model(benchmark="SPY", offensive=["SPY"], defensive=["AGG"]),
            trade_execution="next_close",
        )
        allocation = _make_allocation(
            weights_index,
            ["SPY", "AGG"],
            [[0.0, 1.0]] * len(weights_index),
        )
        model_returns = pd.Series(0.0, index=weights_index)

        result = _compute_all_period_returns(
            period_prices=period_prices,
            weights_index=weights_index,
            allocation=allocation,
            model=model,
            asset_tickers=_resolve_asset_tickers(model),
            model_period_returns=model_returns,
            preserve_trailing_benchmark_nan=True,
        )

        assert pd.isna(result.loc[idx[-1], "SPY"])
        assert result.loc[idx[-2], "SPY"] == 104.0 / 102.0 - 1.0

    def test_empty_allocation_universes_omit_hypothetical_columns(self):
        """Buy-and-hold allocation (no next_asset_1 columns) → the
        offensive/defensive hypothetical columns are absent, no crash."""
        pp = _make_period_prices(
            ["SPY", "AGG"], {"SPY": [0.01, 0.01], "AGG": [0.0, 0.0]}, start="1997-12-31"
        )
        weights_index = pp.index[1:]
        model = _make_model(benchmark="SPY", offensive=["SPY"], defensive=["AGG"])
        allocation = _make_allocation(
            weights_index,
            ["SPY", "AGG"],
            [[1.0, 0.0]] * len(weights_index),
            chosen_universe_assets={},
        )
        model_rets = pd.Series([0.0] * len(weights_index), index=weights_index)

        df = _compute_all_period_returns(
            period_prices=pp,
            weights_index=weights_index,
            allocation=allocation,
            model=model,
            asset_tickers=_resolve_asset_tickers(model),
            model_period_returns=model_rets,
        )

        assert COL_KEY_OFFENSIVE not in df.columns
        assert COL_KEY_DEFENSIVE not in df.columns
        assert COL_KEY_MODEL in df.columns

    def test_lookup_per_period_returns_guards(self):
        """NaN ticker, unknown ticker, and missing date all yield NaN."""
        idx = _make_monthly_index(3)
        aligned = pd.DataFrame({"SPY": [0.01, 0.02, 0.03]}, index=idx)

        # Ticker series with one extra date beyond aligned's index
        extended_idx = _make_monthly_index(4)
        picks = pd.Series(
            [float("nan"), "GONE", "SPY", "SPY"], index=extended_idx, dtype=object
        )

        result = _lookup_per_period_returns(picks, aligned)

        assert pd.isna(result.iloc[0])  # NaN ticker
        assert pd.isna(result.iloc[1])  # unknown ticker
        assert np.isclose(result.iloc[2], 0.03)  # valid lookup
        assert pd.isna(result.iloc[3])  # date not in aligned


# ===========================================================================
# TestUnifiedDataFrames
# ===========================================================================


class TestUnifiedDataFrames:
    """
    Integration tests: SimulationLayer.run() populates all four unified
    BacktestResult DataFrames and they satisfy their invariants.
    """

    def _run(self, n: int = 12, benchmark: str = "SPY") -> BacktestResult:
        """Run SimulationLayer with minimal synthetic data."""
        tickers = ["SPY", "AGG"]
        index = _make_monthly_index(n)
        daily = pd.date_range("1997-01-01", periods=600, freq="B")

        spy_prices = [100.0 * (1.001**i) for i in range(len(daily))]
        agg_prices = [100.0 * (1.0005**i) for i in range(len(daily))]
        prices = _make_prices(tickers, daily, {"SPY": spy_prices, "AGG": agg_prices})

        rows = [[1.0, 0.0]] * n
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 12, 31),
            offensive=["SPY"],
            defensive=["AGG"],
            benchmark=benchmark,
        )
        signals = _make_passthrough_signals(index)
        decisions = _make_passthrough_decisions(index)

        return SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

    def test_sleeves_use_prior_period_picks_for_both_universes(self):
        price_index = pd.date_range("1997-12-31", periods=4, freq="ME")
        decision_index = price_index[1:]
        period_prices = pd.DataFrame(
            {
                "OFF_A": [100.0, 110.0, 110.0, 115.5],
                "OFF_B": [100.0, 100.0, 120.0, 120.0],
                "DEF_A": [100.0, 105.0, 105.0, 107.1],
                "DEF_B": [100.0, 100.0, 110.0, 110.0],
                "BM": [100.0, 100.0, 100.0, 100.0],
            },
            index=price_index,
        )
        decisions = DecisionData(
            decisions=pd.DataFrame(index=decision_index),
            final_assets=pd.DataFrame(
                {"final_asset_1": ["OFF_A", "OFF_B", "OFF_A"]},
                index=decision_index,
            ),
            universe_assets={
                "offensive": pd.DataFrame(
                    {"next_asset_1": ["OFF_A", "OFF_B", "OFF_A"]},
                    index=decision_index,
                ),
                "defensive": pd.DataFrame(
                    {"next_asset_1": ["DEF_A", "DEF_B", "DEF_A"]},
                    index=decision_index,
                ),
            },
            final_possession=pd.Series("offensive", index=decision_index),
            trading_frequency="ME",
        )
        model = _make_model(
            offensive=["OFF_A", "OFF_B"],
            defensive=["DEF_A", "DEF_B"],
            benchmark="BM",
        )
        allocation = AllocationLayer().compute(decisions, model)
        live_index = decision_index[1:]
        result = _compute_all_period_returns(
            period_prices=period_prices,
            weights_index=live_index,
            allocation=allocation,
            model=model,
            asset_tickers=_resolve_asset_tickers(model),
            model_period_returns=pd.Series(0.0, index=live_index),
        )

        test_period = live_index[0]
        off_prior_return = period_prices["OFF_A"].pct_change().loc[test_period]
        off_current_return = period_prices["OFF_B"].pct_change().loc[test_period]
        def_prior_return = period_prices["DEF_A"].pct_change().loc[test_period]
        def_current_return = period_prices["DEF_B"].pct_change().loc[test_period]

        assert np.isclose(result.loc[test_period, COL_KEY_OFFENSIVE], off_prior_return)
        assert not np.isclose(
            result.loc[test_period, COL_KEY_OFFENSIVE], off_current_return
        )
        assert np.isclose(result.loc[test_period, COL_KEY_DEFENSIVE], def_prior_return)
        assert not np.isclose(
            result.loc[test_period, COL_KEY_DEFENSIVE], def_current_return
        )

    # --- period_returns_df columns ---

    def test_period_returns_df_has_model_column(self):
        result = self._run()
        assert COL_KEY_MODEL in result.period_returns_df.columns

    def test_period_returns_df_has_offensive_column(self):
        result = self._run()
        assert COL_KEY_OFFENSIVE in result.period_returns_df.columns

    def test_period_returns_df_has_defensive_column(self):
        result = self._run()
        assert COL_KEY_DEFENSIVE in result.period_returns_df.columns

    def test_period_returns_df_has_benchmark_column(self):
        result = self._run(benchmark="SPY")
        assert "SPY" in result.period_returns_df.columns

    def test_period_returns_df_has_asset_columns(self):
        """Asset tickers (SPY, AGG) must appear as columns in period_returns_df."""
        result = self._run()
        assert "SPY" in result.period_returns_df.columns
        assert "AGG" in result.period_returns_df.columns

    def test_model_column_matches_period_returns_series(self):
        """period_returns_df[COL_KEY_MODEL] must equal result.period_returns."""
        result = self._run()
        assert np.allclose(
            result.period_returns_df[COL_KEY_MODEL].values,
            result.period_returns.values,
            rtol=1e-9,
        )

    # --- portfolio_values_df ---

    def test_portfolio_values_df_model_matches_portfolio_value(self):
        """portfolio_values_df[COL_KEY_MODEL] must equal result.portfolio_value."""
        result = self._run()
        assert np.allclose(
            result.portfolio_values_df[COL_KEY_MODEL].values,
            result.portfolio_value.values,
            rtol=1e-9,
        )

    # --- drawdown_df ---

    def test_drawdown_df_model_all_non_positive(self):
        """drawdown_df[COL_KEY_MODEL] must be all <= 0."""
        result = self._run()
        assert (result.drawdown_df[COL_KEY_MODEL] <= 1e-10).all()

    # --- annual_returns_df ---

    def test_annual_returns_df_integer_index(self):
        result = self._run(n=24)
        for yr in result.annual_returns_df.index:
            assert isinstance(yr, (int, np.integer))

    # --- NaN behaviour (Decision 7) ---

    def test_universe_nan_stays_nan(self):
        """
        When the signal-layer offensive pick is NaN for a period,
        period_returns_df[COL_KEY_OFFENSIVE] must be NaN for that period.
        """
        n = 6
        index = _make_monthly_index(n)
        tickers = ["SPY", "AGG"]
        daily = pd.date_range("1997-01-01", periods=300, freq="B")
        spy_prices = [100.0 * (1.001**i) for i in range(len(daily))]
        agg_prices = [100.0 * (1.0005**i) for i in range(len(daily))]
        prices = _make_prices(tickers, daily, {"SPY": spy_prices, "AGG": agg_prices})

        rows = [[1.0, 0.0]] * n
        shifted_offensive_picks = [None, "SPY", "SPY", None, "SPY", "SPY"]
        allocation = _make_allocation(
            index,
            tickers,
            rows,
            chosen_universe_assets={
                "offensive": pd.DataFrame(
                    {"next_asset_1": shifted_offensive_picks},
                    index=index,
                    dtype=object,
                ),
                "defensive": pd.DataFrame(
                    {"next_asset_1": [None] + ["AGG"] * (n - 1)},
                    index=index,
                    dtype=object,
                ),
            },
        )
        model = _make_model(
            start_date=date(1998, 1, 1),
            end_date=date(1998, 6, 30),
            offensive=["SPY"],
            defensive=["AGG"],
        )
        decisions = _make_passthrough_decisions(index)

        # Inject NaN into the offensive pick for period index[2]
        off_picks = ["SPY", "SPY", None, "SPY", "SPY", "SPY"]
        signals = SignalData(
            by_universe={
                "possession": pd.DataFrame(
                    {"next_possession": ["offensive"] * n}, index=index
                ),
                "offensive": pd.DataFrame(
                    {"next_asset_1": off_picks}, index=index, dtype=object
                ),
                "defensive": pd.DataFrame({"next_asset_1": ["AGG"] * n}, index=index),
            },
            trading_frequency="ME",
        )

        result = SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(allocation.weights.index),
            signals,
            decisions,
            model,
        )

        # The raw NaN at index[2] is held at index[3] after Allocation's shift.
        assert not pd.isna(result.period_returns_df.loc[index[2], COL_KEY_OFFENSIVE])
        assert pd.isna(result.period_returns_df.loc[index[3], COL_KEY_OFFENSIVE])

    # --- asset tickers (Decision 4) ---

    def test_asset_tickers_deduped_sorted(self):
        """_resolve_asset_tickers returns sorted, de-duplicated tickers."""
        model = _make_model(
            offensive=["SPY", "QQQ"], defensive=["AGG", "SPY"], benchmark="SPY"
        )
        tickers = _resolve_asset_tickers(model)
        # De-duped: SPY, QQQ, AGG, SPY (benchmark) → {AGG, CASH, QQQ, SPY}
        assert tickers == sorted(set(tickers))
        assert len(tickers) == len(set(tickers))
        assert "SPY" in tickers
        assert "AGG" in tickers

    def test_asset_tickers_include_model_tickers_field(self):
        """
        Regression (tassall gsg): Model.tickers — the traded list for
        ASSET/PORTFOLIO strategies — must be part of the union. It is
        distinct from the TAA universe fields, and a single-asset model's
        traded ticker appears nowhere else when the benchmark differs.
        """
        import dataclasses

        model = _make_model(offensive=[], defensive=[], benchmark="VFINX")
        model = dataclasses.replace(
            model,
            tickers=[
                TickerConfig(ticker="GSG", source="YF"),
                TickerConfig(ticker="DBC", source="YF"),
            ],
        )
        tickers = _resolve_asset_tickers(model)
        assert "GSG" in tickers
        assert "DBC" in tickers
        assert "VFINX" in tickers  # benchmark still included


# ===========================================================================
# TestDeadZoneClipping — effective-window bugfix (2026-07-19)
# ===========================================================================


def _make_gapped_prices(
    tickers: list[str],
    daily_index: pd.DatetimeIndex,
    dead_ranges: dict[str, tuple[str | None, str | None]] | None = None,
) -> PriceData:
    """
    Build PriceData where each ticker in dead_ranges has NO data outside
    [first, last] (None = unbounded). Prices are ffilled after masking,
    availability is the pre-ffill notna mask - mirroring MarketData.
    """
    raw = pd.DataFrame(
        {t: [100.0 * (1.001**i) for i in range(len(daily_index))] for t in tickers},
        index=daily_index,
        dtype=float,
    )
    for ticker, (first, last) in (dead_ranges or {}).items():
        if first is not None:
            raw.loc[raw.index < pd.Timestamp(first), ticker] = float("nan")
        if last is not None:
            raw.loc[raw.index > pd.Timestamp(last), ticker] = float("nan")
    availability = raw.notna()
    prices_df = raw.ffill()
    return PriceData(
        prices=prices_df,
        returns=prices_df.pct_change(1),
        availability=availability,
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


class TestDeadZoneClipping:
    """
    Leading/trailing runs of periods where the ENTIRE traded universe has
    no data (per PriceData.availability) are clipped from the live window;
    BacktestResult carries the effective window + shortfall flags.
    """

    _DAILY = pd.date_range("1997-12-01", "1999-12-31", freq="D")

    def _run(
        self,
        prices: PriceData,
        tickers: list[str],
        rows: list[list[float]] | None = None,
    ) -> BacktestResult:
        index = _make_monthly_index(24)  # 1998-01-31 .. 1999-12-31
        rows = rows or [[1.0 / len(tickers)] * len(tickers)] * 24
        allocation = _make_allocation(index, tickers, rows)
        model = _make_model(end_date=date(1999, 12, 31), offensive=tickers)
        return SimulationLayer().run(
            allocation,
            prices,
            _make_passthrough_indicators(index),
            _make_passthrough_signals(index),
            _make_passthrough_decisions(index),
            model,
        )

    def test_full_coverage_no_clip_no_flags(self):
        prices = _make_gapped_prices(["SPY"], self._DAILY)
        result = self._run(prices, ["SPY"])
        assert len(result.portfolio_value) == 24
        assert result.effective_start == date(1998, 1, 31)
        assert result.effective_end == date(1999, 12, 31)
        assert result.start_shortfall is False
        assert result.end_shortfall is False

    def test_leading_dead_zone_clipped(self):
        """Single traded asset with data starting 1998-07-15: Jan-Jun 1998
        are dead periods - clipped, not zero-filled."""
        prices = _make_gapped_prices(
            ["SPY"], self._DAILY, {"SPY": ("1998-07-15", None)}
        )
        result = self._run(prices, ["SPY"])
        assert result.portfolio_value.index[0].date() == date(1998, 7, 31)
        assert len(result.portfolio_value) == 18
        assert result.effective_start == date(1998, 7, 31)
        assert result.start_shortfall is True
        assert result.end_shortfall is False
        # Unified frames share the clipped index
        assert result.period_returns_df.index[0].date() == date(1998, 7, 31)

    def test_trailing_dead_zone_clipped(self):
        """Data ends 1999-06-15 but the daily index (and ffilled prices)
        continue - availability exposes the stale tail and it is clipped."""
        prices = _make_gapped_prices(
            ["SPY"], self._DAILY, {"SPY": (None, "1999-06-15")}
        )
        result = self._run(prices, ["SPY"])
        assert result.portfolio_value.index[-1].date() == date(1999, 6, 30)
        assert result.effective_end == date(1999, 6, 30)
        assert result.start_shortfall is False
        assert result.end_shortfall is True

    def test_late_joiner_does_not_clip_when_other_asset_alive(self):
        """Late-join feature preserved: one live traded asset keeps the
        whole window."""
        prices = _make_gapped_prices(
            ["SPY", "AGG"], self._DAILY, {"AGG": ("1999-01-15", None)}
        )
        result = self._run(prices, ["SPY", "AGG"])
        assert len(result.portfolio_value) == 24
        assert result.start_shortfall is False

    def test_internal_dead_zone_not_clipped(self):
        """An internal availability hole keeps the NaN->0.0 behavior -
        only the window edges are clipped."""
        prices = _make_gapped_prices(["SPY"], self._DAILY)
        prices.availability.loc["1998-06-01":"1998-06-30", "SPY"] = False
        result = self._run(prices, ["SPY"])
        assert len(result.portfolio_value) == 24
        assert result.start_shortfall is False
        assert result.end_shortfall is False

    def test_all_dead_raises(self):
        """No traded asset has data anywhere in the window -> fail fast."""
        prices = _make_gapped_prices(
            ["SPY"], self._DAILY, {"SPY": ("2005-01-01", None)}
        )
        with pytest.raises(ValueError, match="no coverage inside"):
            self._run(prices, ["SPY"])

    def test_clip_helper_returns_aligned_frames(self):
        index = _make_monthly_index(6)
        weights = _make_weights(index, ["SPY"], [[1.0]] * 6)
        asset_returns = pd.DataFrame({"SPY": [0.01] * 6}, index=index)
        daily = pd.date_range("1998-01-01", "1998-06-30", freq="D")
        availability = pd.DataFrame(
            {"SPY": daily >= pd.Timestamp("1998-03-05")}, index=daily
        )
        w, r = _clip_dead_periods(weights, asset_returns, availability, "ME")
        assert list(w.index) == list(r.index)
        assert w.index[0].date() == date(1998, 3, 31)


class TestWindowShortfalls:
    def test_me_same_month_no_flags(self):
        model = _make_model(end_date=date(1999, 12, 31))
        assert _window_shortfalls(model, date(1998, 1, 31), date(1999, 12, 31)) == (
            False,
            False,
        )

    def test_me_later_month_flags_start(self):
        model = _make_model(end_date=date(1999, 12, 31))
        short, _ = _window_shortfalls(model, date(1998, 2, 28), date(1999, 12, 31))
        assert short is True

    def test_me_earlier_month_flags_end(self):
        model = _make_model(end_date=date(1999, 12, 31))
        _, short = _window_shortfalls(model, date(1998, 1, 31), date(1999, 11, 30))
        assert short is True

    def test_weekly_same_iso_week_no_flags(self):
        model = _make_model(
            start_date=date(2018, 1, 1),
            end_date=date(2018, 6, 30),
            trading_frequency="W-FRI",
        )
        assert _window_shortfalls(model, date(2018, 1, 5), date(2018, 6, 29)) == (
            False,
            False,
        )

    def test_daily_weekend_tolerance(self):
        """<= 4 calendar days of slack (weekend/holiday) must not flag."""
        model = _make_model(
            start_date=date(2018, 1, 6),  # Saturday
            end_date=date(2018, 6, 30),
            trading_frequency="D",
        )
        start_short, _ = _window_shortfalls(model, date(2018, 1, 8), date(2018, 6, 29))
        assert start_short is False

    def test_daily_beyond_tolerance_flags(self):
        model = _make_model(
            start_date=date(2018, 1, 1),
            end_date=date(2018, 6, 30),
            trading_frequency="D",
        )
        start_short, _ = _window_shortfalls(model, date(2018, 1, 15), date(2018, 6, 30))
        assert start_short is True

    def test_none_bounds_no_flags(self):
        model = _make_model()
        assert _window_shortfalls(model, None, None) == (False, False)
