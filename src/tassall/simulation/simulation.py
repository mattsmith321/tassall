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
  - Build four unified derived DataFrames for the Presentation layer:
      period_returns_df   — date × column key period returns
      portfolio_values_df — date × column key compounded values
      drawdown_df         — date × column key drawdown series
      annual_returns_df   — year × column key annual compound returns

## What this layer does NOT do

  - Apply shift(1). That was the Allocation layer's job.
  - Compute transaction costs or slippage — explicitly deferred.
  - Implement TIMEOUT/CASH special-casing — the dot product handles it for
    free once the Decision layer emits CASH weights.
  - Truncate warmup rows in any other layer or dataclass.
  - Define any dataclasses — all imports from tassall.contracts.
  - Resample PriceData.returns.

## BacktestResult contract

  portfolio_value   — date → float Series. Compounded from model.start_balance.
  period_returns    — date → float Series. Same index as portfolio_value.
  period_returns_df    — date × column key DataFrame of period returns.
  portfolio_values_df  — date × column key DataFrame of compounded values.
  drawdown_df          — date × column key DataFrame of drawdown series.
  annual_returns_df    — year (int) × column key DataFrame of annual compound returns.
  allocations       — AllocationSeries carried forward unchanged.
  price_data        — PriceData carried forward unchanged.
  indicator_data    — IndicatorData carried forward unchanged.
  signal_data       — SignalData carried forward unchanged.
  decision_data     — DecisionData carried forward unchanged.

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
from datetime import date

import pandas as pd

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    AllocationSeries,
    BacktestResult,
    DecisionData,
    IndicatorData,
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
        indicators: IndicatorData,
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
        indicators : IndicatorData
            Output of the Indicator layer — carried forward into BacktestResult
            unchanged. Used by the Presentation layer (Possession tab LBP scores).
        signals : SignalData
            Output of the Signal layer — carried forward into BacktestResult unchanged.
        decisions : DecisionData
            Output of the Decision layer — carried forward into BacktestResult unchanged.
        model : Model
            Hydrated model config. Used for start_date, start_balance,
            trading_frequency, and benchmark_ticker.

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
        portfolio_value = _compute_portfolio_value(period_returns, model.start_balance)
        logger.debug(
            "Portfolio value: start=%.2f, end=%.2f, periods=%d",
            portfolio_value.iloc[0],
            portfolio_value.iloc[-1],
            len(portfolio_value),
        )

        # Step 6 — Build unified derived DataFrames.
        asset_tickers = _resolve_asset_tickers(model)
        period_ret_df = _compute_all_period_returns(
            period_prices=period_prices,
            weights_index=live_weights.index,
            signals=signals,
            model=model,
            asset_tickers=asset_tickers,
            model_period_returns=period_returns,
        )
        portfolio_vals = _compute_all_portfolio_values(period_ret_df, model.start_balance)
        drawdown_df    = _compute_all_drawdowns(portfolio_vals)
        annual_ret_df  = _compute_all_annual_returns(period_ret_df)

        logger.debug(
            "Unified DataFrames: period_returns_df=%s cols, portfolio_values_df=%s cols, "
            "annual_returns_df=%d years",
            list(period_ret_df.columns),
            list(portfolio_vals.columns),
            len(annual_ret_df),
        )

        result = BacktestResult(
            portfolio_value=portfolio_value,
            period_returns=period_returns,
            allocations=allocation,
            price_data=prices,
            indicator_data=indicators,
            signal_data=signals,
            decision_data=decisions,
            period_returns_df=period_ret_df,
            portfolio_values_df=portfolio_vals,
            drawdown_df=drawdown_df,
            annual_returns_df=annual_ret_df,
        )

        logger.debug("SimulationLayer.run() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _truncate_weights(
    weights: pd.DataFrame,
    start_date: date,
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

    NaN handling:
      - NaN asset returns in the live period (data gaps) are filled with 0.0
        before the dot product. A WARNING is logged per affected period.

    Parameters
    ----------
    weights : pd.DataFrame
        Live-period weights — date × ticker, sums to 1.0 per row.
    asset_returns : pd.DataFrame
        Output of _compute_asset_returns — aligned to weights.index.

    Returns
    -------
    pd.Series — date → float portfolio period return. No NaN values.
    """
    returns_aligned = asset_returns.reindex(columns=weights.columns)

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


def _compute_benchmark_value(
    period_prices: pd.DataFrame,
    benchmark_ticker: str,
    live_index: pd.DatetimeIndex,
    start_balance: float,
) -> pd.Series:
    """
    Construct a benchmark portfolio_value series compounded from start_balance.

    Uses the same pct_change + reindex approach as the main portfolio.
    The benchmark starts at start_balance * (1 + first_period_return).

    Parameters
    ----------
    period_prices : pd.DataFrame
        Output of _compute_period_prices — period-end prices at trading_frequency.
        Must contain benchmark_ticker as a column.
    benchmark_ticker : str
        Bare ticker string (without source prefix), e.g. "VFINX".
    live_index : pd.DatetimeIndex
        The live portfolio_value index — authoritative date sequence.
    start_balance : float
        model.start_balance — anchor value.

    Returns
    -------
    pd.Series — date → float benchmark portfolio value, same index as live_index.
                Named "benchmark_value".

    Raises
    ------
    KeyError
        If benchmark_ticker is not present in period_prices.
    """
    if benchmark_ticker not in period_prices.columns:
        raise KeyError(
            f"Benchmark ticker '{benchmark_ticker}' not found in period_prices. "
            f"Available: {list(period_prices.columns)}"
        )

    bm_raw_returns = period_prices[benchmark_ticker].pct_change(1)
    bm_aligned = bm_raw_returns.reindex(live_index, method="ffill")

    if bm_aligned.isna().any():
        nan_idx = bm_aligned[bm_aligned.isna()].index
        logger.debug(
            "_compute_benchmark_value: %d NaN return(s) after ffill — "
            "filling with 0.0. Dates: %s",
            len(nan_idx),
            [d.date() for d in nan_idx],
        )
        bm_aligned = bm_aligned.fillna(0.0)

    bm_value = start_balance * (1 + bm_aligned).cumprod()
    bm_value.name = "benchmark_value"
    return bm_value


def _compute_drawdown_series(portfolio_value: pd.Series) -> pd.Series:
    """
    Compute the per-period drawdown series from portfolio_value.

    drawdown[t] = (portfolio_value[t] - running_max[t]) / running_max[t]

    Values are zero at new equity peaks and negative during drawdown periods.

    Parameters
    ----------
    portfolio_value : pd.Series
        date → float portfolio value series.

    Returns
    -------
    pd.Series — date → float, values <= 0. Named "drawdown".
    """
    running_max = portfolio_value.cummax()
    dd = (portfolio_value - running_max) / running_max
    dd.name = "drawdown"
    return dd


def _compute_annual_asset_returns(
    period_prices: pd.DataFrame,
    live_index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """
    Compute calendar-year compound returns for all tickers in period_prices,
    restricted to the live backtest period.

    Steps:
      1. Compute period returns from period_prices via pct_change(1).
      2. Align to live_index (same ffill approach as asset_returns).
      3. Resample to calendar year via (1 + r).resample("YE").prod() - 1.
      4. Re-index to integer years for presentation clarity.

    Parameters
    ----------
    period_prices : pd.DataFrame
        date × ticker period-end prices at trading_frequency.
    live_index : pd.DatetimeIndex
        Authoritative live period date sequence (post-warmup).

    Returns
    -------
    pd.DataFrame — year (int) × ticker compound returns.
                   Columns = all tickers in period_prices.
    """
    raw_returns = period_prices.pct_change(1)
    aligned = raw_returns.reindex(live_index, method="ffill").fillna(0.0)

    annual = (1 + aligned).resample("YE").prod() - 1

    # Convert DatetimeIndex of year-end timestamps to integer years
    annual.index = annual.index.year

    return annual


# ===========================================================================
# Unified DataFrame helpers — Step 6 of SimulationLayer.run()
# ===========================================================================


def _resolve_asset_tickers(model: Model) -> list[str]:
    """
    Return de-duped sorted union of all model ticker categories.

    Includes tickers (the ASSET/PORTFOLIO traded list), risk_free_ticker,
    possession_tickers, offensive_tickers, defensive_tickers, and
    benchmark_ticker (Decision 4).

    Parameters
    ----------
    model : Model

    Returns
    -------
    list[str] — sorted unique ticker strings.
    """
    tickers: set[str] = set()
    tickers.update(tc.ticker for tc in model.tickers)
    tickers.add(model.risk_free_ticker.ticker)
    tickers.update(tc.ticker for tc in model.possession_tickers)
    tickers.update(tc.ticker for tc in model.offensive_tickers)
    tickers.update(tc.ticker for tc in model.defensive_tickers)
    tickers.add(model.benchmark_ticker.ticker)
    return sorted(tickers)


def _lookup_per_period_returns(
    ticker_series: pd.Series,
    aligned_returns: pd.DataFrame,
) -> pd.Series:
    """
    For each period, look up the return of the ticker named in ticker_series.

    Returns NaN if the ticker itself is NaN or not found in aligned_returns.
    This preserves NaN per Decision 7 — do not fill with 0.0.

    Parameters
    ----------
    ticker_series : pd.Series
        date → ticker string (or NaN).
    aligned_returns : pd.DataFrame
        date × ticker returns, aligned to the same index as ticker_series.

    Returns
    -------
    pd.Series — date → float, NaN where ticker is NaN or missing.
    """
    result = pd.Series(float("nan"), index=ticker_series.index, dtype=float)
    for dt, ticker in ticker_series.items():
        if pd.isna(ticker):
            continue  # leave NaN
        if ticker not in aligned_returns.columns:
            continue  # leave NaN
        if dt not in aligned_returns.index:
            continue  # leave NaN
        result[dt] = aligned_returns.loc[dt, ticker]
    return result


def _compute_all_period_returns(
    period_prices: pd.DataFrame,
    weights_index: pd.DatetimeIndex,
    signals: SignalData,
    model: Model,
    asset_tickers: list[str],
    model_period_returns: pd.Series,
) -> pd.DataFrame:
    """
    Build the full period_returns_df with all column keys.

    Columns
    -------
    COL_KEY_MODEL     — the model portfolio period returns (pre-computed, no NaN).
    COL_KEY_OFFENSIVE — return of the signal-layer offensive pick each period.
                        NaN if signal pick is NaN (Decision 7).
    COL_KEY_DEFENSIVE — return of the signal-layer defensive pick each period.
                        NaN if signal pick is NaN (Decision 7).
    bm_ticker         — raw period return of the benchmark ticker; NaN filled 0.0
                        (matches _compute_benchmark_value behavior).
    asset_tickers     — raw buy-and-hold period return for each ticker; NaN stays NaN.

    Parameters
    ----------
    period_prices : pd.DataFrame
        Period-end prices at trading_frequency.
    weights_index : pd.DatetimeIndex
        Live (post-warmup) rebalance date sequence.
    signals : SignalData
        Signal layer output carrying per-universe offensive/defensive picks.
    model : Model
    asset_tickers : list[str]
        Sorted unique union of all model ticker categories.
    model_period_returns : pd.Series
        Pre-computed model portfolio period returns (from _compute_period_returns).

    Returns
    -------
    pd.DataFrame — date × column key.
    """
    # Raw returns aligned to weights_index — preserve NaN (no fillna)
    raw_returns = period_prices.pct_change(1)
    aligned = raw_returns.reindex(weights_index, method="ffill")

    bm_ticker = model.benchmark_ticker.ticker
    data: dict[str, pd.Series] = {}

    # Model column (pre-computed, no NaN)
    data[COL_KEY_MODEL] = model_period_returns

    # Offensive universe hypothetical — from signal layer, gap-free
    off_univ = signals.by_universe.get("offensive", pd.DataFrame(index=weights_index))
    if "next_asset_1" in off_univ.columns:
        off_picks = off_univ["next_asset_1"].reindex(weights_index)
        data[COL_KEY_OFFENSIVE] = _lookup_per_period_returns(off_picks, aligned)

    # Defensive universe hypothetical — from signal layer, gap-free
    def_univ = signals.by_universe.get("defensive", pd.DataFrame(index=weights_index))
    if "next_asset_1" in def_univ.columns:
        def_picks = def_univ["next_asset_1"].reindex(weights_index)
        data[COL_KEY_DEFENSIVE] = _lookup_per_period_returns(def_picks, aligned)

    # Benchmark — fill NaN with 0.0 to match existing _compute_benchmark_value behavior
    if bm_ticker in aligned.columns:
        bm_rets = aligned[bm_ticker].copy()
        if bm_rets.isna().any():
            bm_rets = bm_rets.fillna(0.0)
        data[bm_ticker] = bm_rets

    # Per-asset tickers — raw buy-and-hold, NaN stays NaN
    for ticker in asset_tickers:
        if ticker in aligned.columns and ticker not in data:
            data[ticker] = aligned[ticker]

    return pd.DataFrame(data, index=weights_index)


def _compute_all_portfolio_values(
    period_returns_df: pd.DataFrame,
    start_balance: float,
) -> pd.DataFrame:
    """
    For each column in period_returns_df, compound from start_balance.

    portfolio_values[t] = start_balance * product(1 + r_i for i in 0..t)

    NaN in a column propagates through cumprod — acceptable; surfaces gaps.
    The COL_KEY_MODEL column is guaranteed NaN-free (from _compute_period_returns).

    Parameters
    ----------
    period_returns_df : pd.DataFrame
    start_balance : float

    Returns
    -------
    pd.DataFrame — same shape and columns as period_returns_df.
    """
    return (1 + period_returns_df).cumprod() * start_balance


def _compute_all_drawdowns(portfolio_values_df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply _compute_drawdown_series() to each column of portfolio_values_df.

    Columns with NaN (from cumprod propagation) are handled by computing
    drawdown on the non-NaN portion and reindexing back to the full index.

    Parameters
    ----------
    portfolio_values_df : pd.DataFrame

    Returns
    -------
    pd.DataFrame — same columns as portfolio_values_df.
    """
    result: dict[str, pd.Series] = {}
    for col in portfolio_values_df.columns:
        series = portfolio_values_df[col]
        valid = series.dropna()
        if valid.empty:
            result[col] = pd.Series(float("nan"), index=series.index)
        else:
            dd = _compute_drawdown_series(valid)
            result[col] = dd.reindex(series.index)
    return pd.DataFrame(result, index=portfolio_values_df.index)


def _compute_all_annual_returns(period_returns_df: pd.DataFrame) -> pd.DataFrame:
    """
    Compound period_returns_df into calendar-year returns.

    Formula: (1 + period_returns_df).resample("YE").prod() - 1
    Index is converted to integer years.

    NaN in a column propagates through the product for that year — acceptable.

    Parameters
    ----------
    period_returns_df : pd.DataFrame

    Returns
    -------
    pd.DataFrame — year (int) × column key.
    """
    annual = (1 + period_returns_df).resample("YE").prod() - 1
    annual.index = annual.index.year
    return annual