"""
test_buy_and_hold.py — Unit tests for BuyAndHoldAsset strategy.

Tests use synthetic price data only — no live data fetched.

## Test classes

  TestRegistry          — ASSET key registered, class correct
  TestStructure         — run() return type, index, weights, stubs
  TestBehavior          — flat prices, rising prices, single period, ticker selection
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    BacktestResult,
    Model,
    PriceData,
    TickerConfig,
)
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies import STRATEGY_REGISTRY
from tassall.strategies.buy_and_hold import BuyAndHoldAsset


# ===========================================================================
# Shared helpers
# ===========================================================================


def _make_model(
    ticker: str = "VFINX",
    start_date: date = date(2003, 1, 1),
    end_date: date = date(2003, 12, 31),
    start_balance: float = 10_000.0,
    trading_frequency: str = "ME",
) -> Model:
    return Model(
        name="VFINX-TEST",
        description="test",
        strategy="ASSET",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        offensive_tickers=[TickerConfig(ticker=ticker, source="PV")],
        defensive_tickers=[],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker=ticker, source="PV"),
        num_assets=1,
    )


def _make_prices(
    tickers: list[str],
    start: str,
    periods: int,
    values: dict[str, list[float]] | None = None,
) -> PriceData:
    daily_index = pd.date_range(start=start, periods=periods, freq="D")
    if values is None:
        price_data = {t: [100.0] * periods for t in tickers}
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


def _make_strategy() -> BuyAndHoldAsset:
    return BuyAndHoldAsset(simulation_layer=SimulationLayer())


# ===========================================================================
# TestRegistry
# ===========================================================================


class TestRegistry:
    def test_asset_in_registry(self):
        assert "ASSET" in STRATEGY_REGISTRY

    def test_asset_maps_to_buy_and_hold(self):
        assert STRATEGY_REGISTRY["ASSET"] is BuyAndHoldAsset


# ===========================================================================
# TestStructure
# ===========================================================================


class TestStructure:
    def setup_method(self):
        self.model    = _make_model()
        self.prices   = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        self.strategy = _make_strategy()
        self.result   = self.strategy.run(prices=self.prices, model=self.model)

    def test_returns_backtest_result(self):
        assert isinstance(self.result, BacktestResult)

    def test_portfolio_value_nonempty(self):
        assert len(self.result.portfolio_value) > 0

    def test_period_returns_same_index(self):
        assert self.result.period_returns.index.equals(self.result.portfolio_value.index)

    def test_weights_single_column(self):
        assert list(self.result.allocations.weights.columns) == ["VFINX"]

    def test_weights_all_one(self):
        assert np.allclose(self.result.allocations.weights["VFINX"].values, 1.0)

    def test_weights_no_nan(self):
        assert not self.result.allocations.weights.isna().any().any()

    def test_possession_all_offensive(self):
        assert (self.result.allocations.possession == "offensive").all()

    def test_indicator_data_empty(self):
        assert self.result.indicator_data.by_universe == {}

    def test_signal_data_present(self):
        assert self.result.signal_data is not None

    def test_decision_data_present(self):
        assert self.result.decision_data is not None


# ===========================================================================
# TestBehavior
# ===========================================================================


class TestBehavior:
    def test_flat_prices_zero_returns(self):
        model    = _make_model()
        prices   = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result   = strategy.run(prices=prices, model=model)
        # Flat prices → all period returns are 0 (except possibly first period)
        assert np.allclose(result.period_returns.values, 0.0, atol=1e-10)

    def test_flat_prices_portfolio_stays_at_start_balance(self):
        model    = _make_model(start_balance=10_000.0)
        prices   = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result   = strategy.run(prices=prices, model=model)
        assert np.allclose(result.portfolio_value.values, 10_000.0, atol=1e-6)

    def test_rising_prices_positive_portfolio_growth(self):
        model = _make_model(
            start_date=date(2003, 1, 1),
            end_date=date(2012, 12, 31),
            start_balance=10_000.0,
        )
        # Start prices one month before model start so pct_change has a prior value
        n = 3683  # ~10 years + 1 month daily
        daily_index = pd.date_range(start="2002-12-01", periods=n, freq="D")
        # Steadily rising prices: 1% per month ≈ ~0.033% per day compounded
        prices_arr = [100.0 * (1.0003302) ** i for i in range(n)]
        prices_df = pd.DataFrame({"VFINX": prices_arr, "CASH": [100.0] * n}, index=daily_index)
        returns_df = prices_df.pct_change(1)
        prices = PriceData(
            prices=prices_df,
            returns=returns_df,
            availability=pd.DataFrame(True, index=daily_index, columns=["VFINX", "CASH"]),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["VFINX", "CASH"],
            source_frequencies={"VFINX": "D", "CASH": "D"},
        )
        strategy = _make_strategy()
        result   = strategy.run(prices=prices, model=model)
        assert result.portfolio_value.iloc[-1] > 10_000.0

    def test_single_period_backtest(self):
        model = _make_model(
            start_date=date(2003, 1, 1),
            end_date=date(2003, 1, 31),
        )
        prices = _make_prices(["VFINX", "CASH"], start="2003-01-01", periods=31)
        result = _make_strategy().run(prices=prices, model=model)
        assert len(result.portfolio_value) == 1

    def test_correct_ticker_used(self):
        model    = _make_model(ticker="CASH")
        prices   = _make_prices(["CASH"], start="2003-01-01", periods=365)
        strategy = _make_strategy()
        result   = strategy.run(prices=prices, model=model)
        assert list(result.allocations.weights.columns) == ["CASH"]

    def test_unused_layers_accepted(self):
        # _build_strategy() passes all five layers; BuyAndHoldAsset must accept them
        strategy = BuyAndHoldAsset(
            simulation_layer=SimulationLayer(),
            indicator_layer=object(),
            signal_layer=object(),
            decision_layer=object(),
            allocation_layer=object(),
        )
        assert strategy.simulation_layer is not None
