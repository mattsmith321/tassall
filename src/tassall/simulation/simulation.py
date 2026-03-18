"""
simulation.py — Simulation layer entry point.

The Simulation layer is "The Game Clock": it consumes AllocationSeries,
PriceData, and Model, applies portfolio weights to asset period returns,
and produces BacktestResult — the time series of portfolio value and
period returns.

## Responsibilities

  - Truncate warmup rows. This is the single truncation point in the entire
    pipeline. All upstream layers operate on the full window including warmup.
    Dropping rows where date < model.start_date happens here and only here.
    This is a hard architectural invariant documented in ARCHITECTURE.md —
    do not move truncation to any other layer.
  - Resample PriceData.prices to trading_frequency to compute period returns.
    Never resample PriceData.returns — daily return compounding would be lost.
  - Align resampled price returns to the weights index (authoritative).
  - Compute portfolio period return as the dot product of weights and asset
    returns. This handles multi-asset and future CASH/TIMEOUT rows for free —
    no special-case logic needed.
  - Compound portfolio value from model.start_balance.
  - Carry AllocationSeries, PriceData, SignalData, DecisionData forward into
    BacktestResult unchanged — this layer does not modify upstream outputs.

## What this layer does NOT do

  - Apply shift(1). That was the Allocation layer's job.
  - Compute transaction costs or slippage — explicitly deferred.
  - Implement TIMEOUT/CASH special-casing — the dot product handles it for
    free once the Decision layer emits CASH weights.
  - Truncate warmup rows in any other layer or dataclass.
  - Define any dataclasses — all imports from tassall.contracts.
  - Resample PriceData.returns.

## BacktestResult contract

  portfolio_value — date → float Series. First value is model.start_balance
                    on model.start_date. Subsequent values compound via
                    portfolio_value[t] = portfolio_value[t-1] * (1 + period_return[t]).
  period_returns  — date → float Series. Same index as portfolio_value.
                    First value is the return for the first live rebalance period
                    (start_date month-end). NaN returns in the live period are
                    filled with 0.0 (hold-at-prior-value) with a WARNING logged.
  allocations     — AllocationSeries carried forward unchanged.
  price_data      — PriceData carried forward unchanged.
  signal_data     — SignalData carried forward unchanged.
  decision_data   — DecisionData carried forward unchanged.

## Patterns

  - SimulationLayer class with a single run() method.
  - Internal helpers as module-level functions for testability.
  - DEBUG logging via logging.getLogger("tassall.simulation").
  - No dataclasses defined here — all imports from tassall.contracts.
  - List comprehensions rather than np.where for any mixed-type construction
    (NumPy 2.x DTypePromotionError avoidance — see DECISIONS.md).
"""

from __future__ import annotations

import logging

import pandas as pd

from tassall.contracts import (
    AllocationSeries,
    BacktestResult,
    DecisionData,
    Model,
    PriceData,
    SignalData,
)

logger = logging.getLogger("tassall.simulation")


# ===========================================================================
# Public entry point
# ===========================================================================


class SimulationLayer:
    """
    Applies AllocationSeries weights to asset period returns and compounds
    portfolio value from model.start_balance.

    Consumes: AllocationSeries, PriceData, SignalData, DecisionData, Model
    Produces: BacktestResult

    This layer is the single truncation point for warmup rows.
    """

    def run(
        self,
        allocation: AllocationSeries,
        prices: PriceData,
        signals: SignalData,
        decisions: DecisionData,
        model: Model,
    ) -> BacktestResult:
        """
        Main entry point. Called by the Orchestrator after AllocationLayer.compute().

        Parameters
        ----------
        allocation : AllocationSeries
            Output of the Allocation layer — weights indexed at trading_frequency
            dates, including warmup NaN rows.
        prices : PriceData
            Output of the Market Data layer — daily adj_close prices for all tickers.
        signals : SignalData
            Output of the Signal layer — carried forward into BacktestResult unchanged.
        decisions : DecisionData
            Output of the Decision layer — carried forward into BacktestResult unchanged.
        model : Model
            Hydrated model config. Used for start_date, start_balance,
            and trading_frequency.

        Returns
        -------
        BacktestResult
        """
        logger.debug(
            "SimulationLayer.run() starting — start_date=%s, start_balance=%.2f, "
            "trading_frequency=%s",
            model.start_date,
            model.start_balance,
            model.trading_frequency,
        )

        # Step 1 — Drop all rows where date < model.start_date.
        # This is the single truncation point in the entire pipeline.
        live_weights = _truncate_weights(allocation.weights, model.start_date)
        logger.debug(
            "Warmup truncation: %d rows dropped, %d live periods remain (first=%s)",
            len(allocation.weights) - len(live_weights),
            len(live_weights),
            live_weights.index[0].date() if not live_weights.empty else "n/a",
        )

        # Step 2 — Resample daily prices to trading_frequency (last price of period).
        period_prices = _compute_period_prices(prices.prices, model.trading_frequency)
        logger.debug(
            "Period prices: %d rows after resample to %s",
            len(period_prices),
            model.trading_frequency,
        )

        # Step 3 — Compute asset period returns and align to the weights index.
        asset_returns = _compute_asset_returns(period_prices, live_weights.index)
        logger.debug("Asset returns (head):\n%s", asset_returns.head())

        # Step 4 — Dot product of weights × asset returns → portfolio period returns.
        period_returns = _compute_period_returns(live_weights, asset_returns)
        logger.debug("Period returns (head):\n%s", period_returns.head())

        # Step 5 — Compound portfolio value from start_balance.
        portfolio_value = _compute_portfolio_value(
            period_returns, model.start_balance
        )
        logger.debug(
            "Portfolio value: start=%.2f, end=%.2f, periods=%d",
            portfolio_value.iloc[0],
            portfolio_value.iloc[-1],
            len(portfolio_value),
        )

        result = BacktestResult(
            portfolio_value=portfolio_value,
            period_returns=period_returns,
            allocations=allocation,
            price_data=prices,
            signal_data=signals,
            decision_data=decisions,
        )

        logger.debug("SimulationLayer.run() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _truncate_weights(
    weights: pd.DataFrame,
    start_date: "date",  # noqa: F821 — date imported via __future__ annotations
) -> pd.DataFrame:
    """
    Drop all rows where the index date is strictly before start_date.

    The resulting DataFrame starts on the first trading_frequency date that
    falls on or after start_date. This is the single warmup truncation point
    for the entire pipeline.

    Parameters
    ----------
    weights : pd.DataFrame
        AllocationSeries.weights — date × ticker, includes warmup NaN rows.
        Index is a DatetimeIndex at trading_frequency granularity.
    start_date : date
        model.start_date — first live rebalance period.

    Returns
    -------
    pd.DataFrame — same columns as weights, rows with index.date < start_date removed.
    """
    mask = weights.index.date >= start_date
    return weights.loc[mask]


def _compute_period_prices(
    prices: pd.DataFrame,
    trading_frequency: str,
) -> pd.DataFrame:
    """
    Resample daily adj_close prices to trading_frequency by taking the last
    price of each period.

    This is the correct approach for computing period returns: resample prices
    first, then compute pct_change. Never resample PriceData.returns directly —
    that loses daily compounding accuracy.

    Parameters
    ----------
    prices : pd.DataFrame
        PriceData.prices — date × ticker, daily adj_close.
    trading_frequency : str
        Pandas offset alias, e.g. "ME", "W-FRI".

    Returns
    -------
    pd.DataFrame — period-end prices at trading_frequency granularity.
    """
    return prices.resample(trading_frequency).last()


def _compute_asset_returns(
    period_prices: pd.DataFrame,
    weights_index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """
    Compute period-over-period asset returns and align to the weights index.

    Steps:
      1. pct_change(1) on period_prices — gives return from period t-1 to t.
      2. reindex to weights_index using forward-fill — weights index is
         authoritative; any calendar misalignment (PV vs YF month-end dates)
         is resolved by carrying the nearest prior return forward.

    A DEBUG message is emitted for each date that required forward-filling,
    to surface PV/YF calendar divergence during development.

    Parameters
    ----------
    period_prices : pd.DataFrame
        Output of _compute_period_prices — period-end prices at trading_frequency.
    weights_index : pd.DatetimeIndex
        AllocationSeries.weights.index after truncation — the authoritative
        rebalance date sequence for the live period.

    Returns
    -------
    pd.DataFrame — date × ticker returns, aligned to weights_index. First row
    may be NaN if weights_index[0] predates the first available period return.
    """
    raw_returns = period_prices.pct_change(1)

    # Identify any weights_index dates not present in raw_returns before reindex.
    missing = weights_index.difference(raw_returns.index)
    if len(missing) > 0:
        logger.debug(
            "_compute_asset_returns: %d weights_index date(s) required ffill: %s",
            len(missing),
            [d.date() for d in missing],
        )

    aligned = raw_returns.reindex(weights_index, method="ffill")
    return aligned


def _compute_period_returns(
    weights: pd.DataFrame,
    asset_returns: pd.DataFrame,
) -> pd.Series:
    """
    Compute portfolio period returns as the weighted sum of asset returns.

    For each period t:
        portfolio_return[t] = sum(weights[t][ticker] * asset_return[t][ticker])

    This is a vectorised dot product: (weights * asset_returns).sum(axis=1).
    Because weights already sum to 1.0 per live row (zeros for non-held tickers),
    no special logic is needed for multi-asset or future CASH/TIMEOUT rows.

    NaN handling:
      - NaN asset returns in the live period (data gaps) are filled with 0.0
        before the dot product. A WARNING is logged per affected period.
      - The first period return will be NaN only if no prior period price
        exists to anchor pct_change — this is surfaced as a WARNING and filled.
        In normal operation (sufficient warmup) this does not occur.

    Parameters
    ----------
    weights : pd.DataFrame
        Live-period weights — date × ticker, sums to 1.0 per row, zeros for
        non-held tickers. Index is the authoritative rebalance date sequence.
    asset_returns : pd.DataFrame
        Output of _compute_asset_returns — aligned to weights.index.

    Returns
    -------
    pd.Series — date → float portfolio period return. No NaN values.
    """
    # Align asset_returns columns to weights columns.
    # Only tickers present in weights participate in the dot product.
    # Tickers in asset_returns but not in weights are ignored.
    # Tickers in weights but not in asset_returns receive NaN returns (filled below).
    returns_aligned = asset_returns.reindex(columns=weights.columns)

    # Detect and fill NaN returns in the live period.
    nan_mask = returns_aligned.isna().any(axis=1)
    nan_periods = returns_aligned.index[nan_mask]
    if len(nan_periods) > 0:
        logger.warning(
            "_compute_period_returns: NaN asset return(s) in %d live period(s) — "
            "treating as 0.0 (hold at prior value). Periods: %s",
            len(nan_periods),
            [d.date() for d in nan_periods],
        )
        returns_aligned = returns_aligned.fillna(0.0)

    period_returns = (weights * returns_aligned).sum(axis=1)
    period_returns.name = "period_return"
    return period_returns


def _compute_portfolio_value(
    period_returns: pd.Series,
    start_balance: float,
) -> pd.Series:
    """
    Compound portfolio value from start_balance using period returns.

    portfolio_value[t] = start_balance * product((1 + period_return[i]) for i in 0..t)

    Because period_returns has no NaN values after _compute_period_returns fills
    gaps, cumprod is safe. The first value of portfolio_value equals:
        start_balance * (1 + period_returns.iloc[0])

    In normal operation (sufficient warmup), period_returns.iloc[0] is the clean
    return for the first live rebalance period — not zero — so portfolio_value
    starts at start_balance * (1 + first_period_return), not start_balance itself.

    Parameters
    ----------
    period_returns : pd.Series
        Output of _compute_period_returns — date → float, no NaN values.
    start_balance : float
        model.start_balance — initial portfolio value.

    Returns
    -------
    pd.Series — date → float portfolio value. Same index as period_returns.
                Named "portfolio_value".
    """
    portfolio_value = start_balance * (1 + period_returns).cumprod()
    portfolio_value.name = "portfolio_value"
    return portfolio_value