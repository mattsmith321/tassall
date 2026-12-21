"""
buy_and_hold.py — Buy & Hold strategy implementations.

BuyAndHoldAsset: single-ticker, 100% weight, no rebalancing.
  Registry key: "ASSET"
  Config: ticker = <symbol>  (or a single-entry tickers: — ModelStore
  enforces exactly one)

BuyAndHoldPortfolio: multi-ticker fixed weights, periodic rebalance.
  Registry key: "PORTFOLIO"
  Config: tickers = <tickers>, portfolio_weights = <int list summing to 100>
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

    Holds 100% in a single asset (model.tickers[0]) for the full
    backtest period with no rebalancing, no indicators, no signals.

    Bypasses Indicator, Signal, Decision, and Allocation layers entirely.
    Calls SimulationLayer.run() directly with a constant-weight allocation.
    """

    def __init__(
        self,
        simulation_layer: SimulationLayer,
        indicator_layer: object = None,  # accepted but unused — required by _build_strategy()
        signal_layer: object = None,  # accepted but unused
        decision_layer: object = None,  # accepted but unused
        allocation_layer: object = None,  # accepted but unused
    ) -> None:
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """
        Execute a buy-and-hold backtest for a single asset.

        Builds a constant-weight AllocationSeries and minimal stub contracts
        for indicator_data, signal_data, and decision_data, then delegates
        to SimulationLayer.run() to produce a standard BacktestResult.
        """
        ticker = model.tickers[0].ticker
        logger.debug("BuyAndHoldAsset.run(): ticker=%s, model=%s", ticker, model.name)

        index = _build_trading_index(prices, model)

        allocation = _build_allocation(ticker, index)
        indicator_data = _build_indicator_stub(model)
        signal_data = _build_signal_stub(index, model)
        decision_data = _build_decision_stub(ticker, index, model)

        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicator_data,
            signals=signal_data,
            decisions=decision_data,
            model=model,
        )


class BuyAndHoldPortfolio(BaseStrategy):
    """
    Buy & Hold — Fixed-Weight Portfolio strategy (PORTFOLIO).

    Holds N assets at fixed target weights (model.portfolio_weights) and
    rebalances to those targets at model.rebalance_frequency intervals.

    Config convention:
        tickers   = VTSMX VGTSX VBMFX
        portfolio_weights   = 50 30 20
        rebalance_frequency = ME

    Bypasses Indicator, Signal, Decision, and Allocation layers entirely.
    Calls SimulationLayer.run() directly with target-weight allocation.
    """

    def __init__(
        self,
        simulation_layer: SimulationLayer,
        indicator_layer: object = None,
        signal_layer: object = None,
        decision_layer: object = None,
        allocation_layer: object = None,
    ) -> None:
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        # PORTFOLIO strategy always carries a portfolio_config.
        assert model.portfolio_config is not None
        tickers = [tc.ticker for tc in model.tickers]
        weights_frac = [w / 100.0 for w in model.portfolio_config.weights]
        logger.debug(
            "BuyAndHoldPortfolio.run(): tickers=%s, model=%s", tickers, model.name
        )

        index = _build_trading_index(prices, model)

        allocation = _build_portfolio_allocation(
            tickers, weights_frac, index, model, prices
        )
        indicator_data = _build_indicator_stub(model)
        signal_data = _build_signal_stub(index, model)
        decision_data = _build_portfolio_decision_stub(tickers, index, model)

        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicator_data,
            signals=signal_data,
            decisions=decision_data,
            model=model,
        )


def _build_trading_index(prices: PriceData, model: Model) -> pd.DatetimeIndex:
    return prices.prices.resample(model.trading_frequency).last().index


def _build_allocation(ticker: str, index: pd.DatetimeIndex) -> AllocationSeries:
    weights = pd.DataFrame({ticker: 1.0}, index=index)
    possession = pd.Series("offensive", index=index, dtype=object)
    chosen_assets = pd.DataFrame({"final_asset_1": ticker}, index=index)
    signal_period = pd.Series(index, index=index)
    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        chosen_universe_assets={},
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
        universe_assets={},
        final_possession=pd.Series("offensive", index=index, dtype=object),
        trading_frequency=model.trading_frequency,
    )


def _build_portfolio_allocation(
    tickers: list[str],
    weights_frac: list[float],
    index: pd.DatetimeIndex,
    model: Model,
    prices: PriceData,
) -> AllocationSeries:
    """
    Build an AllocationSeries for a B&H portfolio with periodic rebalancing.

    weights[t] = beginning-of-period weights for period t (state after any
    rebalancing and drift through period t-1). SimulationLayer dots weights[t]
    against asset_return[t] = price[t]/price[t-1]-1, so weights must reflect
    the pre-period state to avoid double-counting drift.

    Drift is computed using the same pct_change(1) on ME-resampled prices that
    SimulationLayer uses — guaranteeing consistency between weight drift and
    the return calculation.

    Rebalance dates use .first() — the first trading date of each new
    rebalance period — which with append-before-update matches PV.
    rebalance_frequency == "none" starts at target and drifts forever.

    No shift(1) — B&H has no look-ahead bias concern.
    """
    assert model.portfolio_config is not None  # PORTFOLIO strategy invariant
    period_prices = prices.prices[tickers].resample(model.trading_frequency).last()
    asset_returns = period_prices.pct_change(1).reindex(index, method="ffill")
    membership_mode = any(config.membership is not None for config in model.tickers)
    is_composite = any(config.source == "MODEL" for config in model.tickers)
    all_live = (
        _all_live_periods(tickers, index, model, prices) if is_composite else None
    )

    schedule = _rebalance_schedule(index, model)
    rebal_dates = set(schedule.index[schedule])
    closing_weights = None

    if membership_mode:
        eligibility = _membership_eligibility(tickers, index, prices)
        weights_rows = _membership_weight_rows(
            asset_returns, tickers, rebal_dates, eligibility
        )
    else:
        weights_rows, closing_rows = _portfolio_weight_rows(
            asset_returns,
            tickers,
            weights_frac,
            rebal_dates,
            all_live,
        )
        closing_weights = pd.DataFrame(closing_rows, index=index, columns=tickers)

    weights = pd.DataFrame(weights_rows, index=index, columns=tickers)
    possession = pd.Series("offensive", index=index, dtype=object)
    chosen_assets = pd.DataFrame(
        {f"final_asset_{i + 1}": ticker for i, ticker in enumerate(tickers)},
        index=index,
    )
    signal_period = pd.Series(index, index=index)

    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        chosen_universe_assets={},
        signal_period=signal_period,
        rebalance_due=schedule,
        closing_weights=closing_weights,
    )


def _rebalance_schedule(index: pd.DatetimeIndex, model: Model) -> pd.Series:
    """Mark the first trading label of each rebalance bucket, one label ahead."""
    assert model.portfolio_config is not None
    if index.empty:
        return pd.Series(index=index, dtype=bool)
    next_label = index[-1] + pd.tseries.frequencies.to_offset(model.trading_frequency)
    extended = index.append(pd.DatetimeIndex([next_label]))
    frequency = model.portfolio_config.rebalance_frequency
    dates = {index[0]}
    if frequency.lower() != "none":
        dates.update(extended.to_series().resample(frequency).first().dropna())
    return pd.Series(extended.isin(dates), index=extended)


def _portfolio_weight_rows(
    asset_returns: pd.DataFrame,
    tickers: list[str],
    target_weights: list[float],
    rebal_dates: set[object],
    all_live: pd.Series | None,
) -> tuple[list[list[float]], list[list[float]]]:
    """Record opening and closing weights, respecting composite cash gaps."""
    closing: list[list[float]] = []
    rows: list[list[float]] = []
    current = target_weights.copy()
    was_eligible = False
    for period, returns in asset_returns.iterrows():
        eligible = all_live is None or bool(all_live.loc[period])
        if not eligible:
            rows.append([float("nan")] * len(tickers))
            closing.append(rows[-1].copy())
            was_eligible = False
            continue
        if period in rebal_dates or (all_live is not None and not was_eligible):
            current = target_weights.copy()
        rows.append(current.copy())
        current = _drift_portfolio_weights(current, returns, tickers)
        closing.append(current.copy())
        was_eligible = True
    return rows, closing


def _drift_portfolio_weights(
    current: list[float],
    returns: pd.Series,
    tickers: list[str],
) -> list[float]:
    """Return next-period weights after one eligible period's asset returns."""
    if returns.isna().any():
        return current
    grown = [weight * (1 + returns[ticker]) for weight, ticker in zip(current, tickers)]
    total = sum(grown)
    return [value / total for value in grown] if total > 0 else current


def _membership_eligibility(
    tickers: list[str],
    index: pd.DatetimeIndex,
    prices: PriceData,
) -> pd.DataFrame:
    """Build prior-period canonical availability snapshots for each period."""
    rows: list[list[bool]] = []
    available = prices.availability.reindex(columns=tickers, fill_value=False)
    for position, _period in enumerate(index):
        label = index[position - 1] if position else index[0]
        canonical = prices.trading_calendar[prices.trading_calendar <= label]
        rows.append(
            [False] * len(tickers)
            if canonical.empty
            else available.loc[canonical[-1]].fillna(False).astype(bool).tolist()
        )
    return pd.DataFrame(rows, index=index, columns=tickers, dtype=bool)


def _membership_weight_rows(
    asset_returns: pd.DataFrame,
    tickers: list[str],
    rebal_dates: set[object],
    eligibility: pd.DataFrame,
) -> list[list[float]]:
    """Evolve equal weights, forcing a reset whenever eligibility changes."""
    rows: list[list[float]] = []
    current = [0.0] * len(tickers)
    previous: frozenset[str] | None = None
    for period, returns in asset_returns.iterrows():
        eligible = _eligible_tickers(eligibility.loc[period], tickers)
        if not eligible:
            rows.append([float("nan")] * len(tickers))
            previous = eligible
            continue
        if period in rebal_dates or eligible != previous:
            current = _equal_membership_weights(tickers, eligible)
        rows.append(current.copy())
        current = _drift_membership_weights(current, returns, tickers)
        previous = eligible
    return rows


def _eligible_tickers(row: pd.Series, tickers: list[str]) -> frozenset[str]:
    """Return the ticker set enabled by one Boolean eligibility row."""
    return frozenset(ticker for ticker in tickers if bool(row[ticker]))


def _equal_membership_weights(
    tickers: list[str], eligible: frozenset[str]
) -> list[float]:
    """Return equal target weights over an eligibility set."""
    target = 1.0 / len(eligible)
    return [target if ticker in eligible else 0.0 for ticker in tickers]


def _drift_membership_weights(
    current: list[float], returns: pd.Series, tickers: list[str]
) -> list[float]:
    """Drift each membership weight independently through missing returns."""
    grown = [
        weight if pd.isna(returns[ticker]) else weight * (1.0 + float(returns[ticker]))
        for weight, ticker in zip(current, tickers, strict=True)
    ]
    total = sum(grown)
    return [weight / total for weight in grown] if total > 0 else current


def _all_live_periods(
    tickers: list[str],
    index: pd.DatetimeIndex,
    model: Model,
    prices: PriceData,
) -> pd.Series:
    """Return composite eligibility and fail clearly on an empty live overlap."""
    period_availability = (
        prices.availability.reindex(columns=tickers, fill_value=False)
        .fillna(False)
        .resample(model.trading_frequency)
        .max()
        .reindex(index, fill_value=False)
        .astype(bool)
    )
    all_live = period_availability.all(axis=1)
    requested = all_live.loc[all_live.index.date >= model.start_date]
    if requested.any():
        return all_live

    spans: list[str] = []
    requested_availability = period_availability.loc[requested.index]
    for ticker in tickers:
        live_index = requested_availability.index[requested_availability[ticker]]
        if live_index.empty:
            spans.append(f"{ticker}=none")
        else:
            spans.append(f"{ticker}={live_index[0].date()}..{live_index[-1].date()}")
    raise ValueError(
        f"Model '{model.name}' has no all-live constituent period inside the "
        f"requested window; live spans: {', '.join(spans)}"
    )


def _build_portfolio_decision_stub(
    tickers: list[str],
    index: pd.DatetimeIndex,
    model: Model,
) -> DecisionData:
    """Minimal DecisionData stub for B&H portfolio — all assets held always."""
    final_assets = pd.DataFrame(
        {f"final_asset_{i + 1}": ticker for i, ticker in enumerate(tickers)},
        index=index,
    )
    return DecisionData(
        decisions=pd.DataFrame(index=index),
        final_assets=final_assets,
        universe_assets={},
        final_possession=pd.Series("offensive", index=index, dtype=object),
        trading_frequency=model.trading_frequency,
    )
