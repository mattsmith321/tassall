"""
buy_and_hold.py — Buy & Hold strategy implementations.

BuyAndHoldAsset: single-ticker, 100% weight, no rebalancing.
  Registry key: "ASSET"
  Config: offensive_tickers = <single ticker>

BuyAndHoldPortfolio: multi-ticker fixed weights, periodic rebalance.
  Registry key: "PORTFOLIO"
  Status: deferred — not implemented in this feature.
"""
from __future__ import annotations

import logging

import pandas as pd

from tassall.contracts import (
    AllocationSeries,
    BacktestResult,
    DecisionData,
    IndicatorData,
    Model,
    PriceData,
    SignalData,
)
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies.base_strategy import BaseStrategy

logger = logging.getLogger("tassall.strategies.buy_and_hold")


class BuyAndHoldAsset(BaseStrategy):
    """
    Buy & Hold — Single Asset strategy (ASSET).

    Holds 100% in a single asset (model.offensive_tickers[0]) for the
    full backtest period with no rebalancing, no indicators, no signals.

    Bypasses Indicator, Signal, Decision, and Allocation layers entirely.
    Calls SimulationLayer.run() directly with a constant-weight allocation.
    """

    def __init__(
        self,
        simulation_layer: SimulationLayer,
        indicator_layer=None,   # accepted but unused — required by _build_strategy()
        signal_layer=None,      # accepted but unused
        decision_layer=None,    # accepted but unused
        allocation_layer=None,  # accepted but unused
    ) -> None:
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """
        Execute a buy-and-hold backtest for a single asset.

        Builds a constant-weight AllocationSeries and minimal stub contracts
        for indicator_data, signal_data, and decision_data, then delegates
        to SimulationLayer.run() to produce a standard BacktestResult.
        """
        ticker = model.offensive_tickers[0].ticker
        logger.debug("BuyAndHoldAsset.run(): ticker=%s, model=%s", ticker, model.name)

        index = _build_trading_index(prices, model)

        allocation    = _build_allocation(ticker, index)
        indicator_data = _build_indicator_stub(model)
        signal_data    = _build_signal_stub(index, model)
        decision_data  = _build_decision_stub(ticker, index, model)

        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicator_data,
            signals=signal_data,
            decisions=decision_data,
            model=model,
        )


# ---------------------------------------------------------------------------
# PORTFOLIO: deferred — not implemented in this feature.
# ---------------------------------------------------------------------------


def _build_trading_index(prices: PriceData, model: Model) -> pd.DatetimeIndex:
    return prices.prices.resample(model.trading_frequency).last().index


def _build_allocation(ticker: str, index: pd.DatetimeIndex) -> AllocationSeries:
    weights       = pd.DataFrame({ticker: 1.0}, index=index)
    possession    = pd.Series("offensive", index=index, dtype=object)
    chosen_assets = pd.DataFrame({"final_asset_1": ticker}, index=index)
    signal_period = pd.Series(index, index=index)
    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        signal_period=signal_period,
    )


def _build_indicator_stub(model: Model) -> IndicatorData:
    return IndicatorData(by_universe={}, trading_frequency=model.trading_frequency)


def _build_signal_stub(index: pd.DatetimeIndex, model: Model) -> SignalData:
    return SignalData(
        by_universe={
            "possession": pd.DataFrame(
                {"next_possession": pd.Series(dtype=object)}, index=index
            ),
            "offensive": pd.DataFrame(index=index),
            "defensive": pd.DataFrame(index=index),
        },
        trading_frequency=model.trading_frequency,
    )


def _build_decision_stub(
    ticker: str, index: pd.DatetimeIndex, model: Model
) -> DecisionData:
    return DecisionData(
        decisions=pd.DataFrame(index=index),
        final_assets=pd.DataFrame({"final_asset_1": ticker}, index=index),
        final_possession=pd.Series("offensive", index=index, dtype=object),
        trading_frequency=model.trading_frequency,
    )
