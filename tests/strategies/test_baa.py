"""
test_baa.py — Unit tests for BoldAssetAllocation strategy.

Tests use synthetic price data only — no live data fetched.

## Test classes

  TestBAARegistry      — BAA key registered, class correct
  TestBAAStructure     — run() return type, result shape, contracts
  TestBAABreadthSignal — canary logic drives offensive/defensive correctly
  TestBAAVsXDM         — BAA with BREADTH gives different results than
                         equivalent ABSOLUTE config (validates mode matters)
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from tassall.allocation.allocation import AllocationLayer
from tassall.contracts import BacktestResult, Model, PriceData, TickerConfig
from tassall.decisions.decisions import DecisionLayer
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies import STRATEGY_REGISTRY
from tassall.strategies.bold_asset_allocation import BoldAssetAllocation

# ===========================================================================
# Shared helpers
# ===========================================================================

_ALL_TICKERS = ["VWO", "BND", "SPY", "IEF", "BIL"]


def _make_baa_model(possession_mode: str = "BREADTH") -> Model:
    from tassall.contracts import LbpConfig, TaaConfig

    lbp_cfg = LbpConfig(
        lengths=[1, 3, 6, 12],
        units=["M", "M", "M", "M"],
        weights=[63, 21, 11, 5],
        weighting="PERF",
    )
    taa = TaaConfig(
        possession_mode=possession_mode,
        possession_breadth_threshold=1,
        default_lbp=lbp_cfg,
    )
    return Model(
        name="BAA-SYNTH",
        description="BAA synthetic test",
        strategy="BAA",
        start_date=date(2010, 1, 1),
        end_date=date(2011, 12, 31),
        start_balance=10_000.0,
        trading_frequency="ME",
        possession_tickers=[
            TickerConfig(ticker="VWO", source="YF"),
            TickerConfig(ticker="BND", source="YF"),
        ],
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="IEF", source="YF")],
        risk_free_ticker=TickerConfig(ticker="BIL", source="YF"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        num_assets=1,
        indicators=["LBP"],
        taa_config=taa,
        warmup_periods=12,
    )


def _make_baa_strategy() -> BoldAssetAllocation:
    return BoldAssetAllocation(
        indicator_layer=IndicatorLayer(),
        signal_layer=SignalLayer(),
        decision_layer=DecisionLayer(),
        allocation_layer=AllocationLayer(),
        simulation_layer=SimulationLayer(),
    )


def _make_prices(monthly_returns: dict[str, float]) -> PriceData:
    """Generate daily synthetic prices covering warmup + full backtest window."""
    daily_index = pd.date_range(start="2007-01-01", end="2012-01-31", freq="D")
    n = len(daily_index)

    prices_dict: dict[str, list[float]] = {}
    for ticker in _ALL_TICKERS:
        r = monthly_returns.get(ticker, 0.005)
        daily_r = (1 + r) ** (1 / 21) - 1
        prices_dict[ticker] = [100.0 * (1 + daily_r) ** i for i in range(n)]

    prices_df = pd.DataFrame(prices_dict, index=daily_index, dtype=float)
    returns_df = prices_df.pct_change(1)
    availability_df = pd.DataFrame(True, index=daily_index, columns=_ALL_TICKERS)
    return PriceData(
        prices=prices_df,
        returns=returns_df,
        availability=availability_df,
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=_ALL_TICKERS,
        source_frequencies={t: "D" for t in _ALL_TICKERS},
    )


def _make_baa_prices_positive() -> PriceData:
    """Both canaries consistently rising → all scores positive in BREADTH mode."""
    return _make_prices(
        {
            "VWO": 0.02,
            "BND": 0.02,
            "SPY": 0.01,
            "IEF": 0.005,
            "BIL": 0.001,
        }
    )


def _make_baa_prices_negative() -> PriceData:
    """Both canaries consistently falling → all scores negative in BREADTH mode."""
    return _make_prices(
        {
            "VWO": -0.02,
            "BND": -0.02,
            "SPY": 0.01,
            "IEF": 0.005,
            "BIL": 0.001,
        }
    )


def _make_baa_prices_mixed() -> PriceData:
    """Canaries negative but above rf: BREADTH → defensive, ABSOLUTE → offensive."""
    return _make_prices(
        {
            "VWO": -0.01,
            "BND": -0.01,
            "SPY": 0.01,
            "IEF": 0.005,
            "BIL": -0.04,
        }
    )


# ===========================================================================
# TestBAARegistry
# ===========================================================================


class TestBAARegistry:
    def test_baa_in_registry(self):
        assert "BAA" in STRATEGY_REGISTRY

    def test_baa_maps_to_bold_asset_allocation(self):
        assert STRATEGY_REGISTRY["BAA"] is BoldAssetAllocation


# ===========================================================================
# TestBAAStructure
# ===========================================================================


class TestBAAStructure:
    def setup_method(self):
        self.model = _make_baa_model()
        self.prices = _make_baa_prices_positive()
        self.strategy = _make_baa_strategy()
        self.result = self.strategy.run(prices=self.prices, model=self.model)

    def test_returns_backtest_result(self):
        assert isinstance(self.result, BacktestResult)

    def test_portfolio_value_nonempty(self):
        assert len(self.result.portfolio_value) > 0

    def test_one_asset_held_per_period(self):
        """With num_assets=1, exactly 1 ticker has nonzero weight each live period."""
        live = self.result.allocations.weights.loc[self.result.portfolio_value.index]
        nonzero = (live > 0).sum(axis=1)
        assert (nonzero == 1).all()

    def test_weights_sum_to_one(self):
        live = self.result.allocations.weights.loc[self.result.portfolio_value.index]
        sums = live.sum(axis=1)
        assert np.allclose(sums.values, 1.0, atol=1e-10)

    def test_possession_values_valid(self):
        poss = self.result.allocations.possession.dropna()
        assert poss.isin(["offensive", "defensive"]).all()

    def test_period_returns_same_index_as_portfolio_value(self):
        assert self.result.period_returns.index.equals(
            self.result.portfolio_value.index
        )


# ===========================================================================
# TestBAABreadthSignal
# ===========================================================================


class TestBAABreadthSignal:
    def test_all_negative_canaries_all_defensive(self):
        """Both canaries always negative → all periods defensive in BREADTH mode."""
        model = _make_baa_model()
        prices = _make_baa_prices_negative()
        result = _make_baa_strategy().run(prices=prices, model=model)
        poss = result.allocations.possession.dropna()
        assert (poss == "defensive").all()

    def test_all_positive_canaries_all_offensive(self):
        """Both canaries always positive → all periods offensive in BREADTH mode."""
        model = _make_baa_model()
        prices = _make_baa_prices_positive()
        result = _make_baa_strategy().run(prices=prices, model=model)
        poss = result.allocations.possession.dropna()
        assert (poss == "offensive").all()


# ===========================================================================
# TestBAAVsXDM
# ===========================================================================


class TestBAAVsXDM:
    def test_breadth_mode_differs_from_absolute_on_same_config(self):
        """BREADTH and ABSOLUTE modes produce different possession on mixed prices."""
        prices = _make_baa_prices_mixed()

        model_breadth = _make_baa_model(possession_mode="BREADTH")
        model_absolute = _make_baa_model(possession_mode="ABSOLUTE")

        strat = _make_baa_strategy()
        result_breadth = strat.run(prices=prices, model=model_breadth)
        result_absolute = strat.run(prices=prices, model=model_absolute)

        poss_b = result_breadth.allocations.possession.dropna()
        poss_a = result_absolute.allocations.possession.dropna()

        assert not (poss_b == poss_a).all(), (
            "BREADTH and ABSOLUTE modes produced identical possession — "
            "possession_mode is not being applied"
        )
