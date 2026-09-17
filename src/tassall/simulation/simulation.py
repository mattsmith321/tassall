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
  - Clip leading/trailing dead periods (entire traded universe dark) and
    record the effective window on BacktestResult (effective_start /
    effective_end + shortfall flags). Part of the same single-truncation-
    point ownership — see 2026-07-19 effective-window bugfix spec.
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

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    TRADE_EXECUTION_NEXT_CLOSE,
    AllocationSeries,
    AssetLeadingShortfall,
    BacktestResult,
    DecisionData,
    IndicatorData,
    Model,
    PriceData,
    SignalData,
    TickerConfig,
    Universe,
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
            unchanged. Used by Presentation for the three signal-tab LBP scores.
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
        window_index = live_weights.index
        logger.debug(
            "Warmup truncation: %d rows dropped, %d live periods remain (first=%s)",
            len(allocation.weights) - len(live_weights),
            len(live_weights),
            live_weights.index[0].date() if not live_weights.empty else "n/a",
        )

        # Step 2 — Resample daily prices to trading_frequency (last price of period).
        execution_clipped = False
        if model.trade_execution != TRADE_EXECUTION_NEXT_CLOSE:
            period_prices = _compute_period_prices(
                prices.prices, model.trading_frequency
            )
            asset_returns = _compute_asset_returns(period_prices, live_weights.index)
        else:
            period_prices = _compute_execution_period_prices(prices, model)
            live_weights, execution_clipped, execution_returns = (
                _clip_unexecutable_tail(
                    live_weights,
                    period_prices,
                    model.risk_free_ticker.ticker,
                )
            )
            asset_returns = execution_returns.reindex(live_weights.index)
        logger.debug(
            "Period prices: %d rows after resample to %s",
            len(period_prices),
            model.trading_frequency,
        )

        # Step 3 — Compute asset period returns and align to the weights index.
        logger.debug("Asset returns (head):\n%s", asset_returns.head())

        # Step 3b — Clip leading/trailing dead periods: runs at either edge of
        # the live window where the ENTIRE traded universe is dark (no traded
        # ticker available per PriceData.availability, or the weights row
        # all-NaN). Distinct from the late-join feature: a single late ticker
        # in an otherwise-covered model clips nothing. Internal dead periods
        # are kept (NaN → 0.0, logged at DEBUG, per DECISIONS.md).
        live_weights, asset_returns = _clip_dead_periods(
            live_weights, asset_returns, prices.availability, model.trading_frequency
        )

        leading_asset_shortfalls = _leading_asset_shortfalls(
            model, indicators, prices.availability, window_index
        )

        # Effective simulation window + shortfall flags vs the requested
        # model window, at trading-frequency granularity.
        effective_start = (
            live_weights.index[0].date() if not live_weights.empty else None
        )
        effective_end = (
            live_weights.index[-1].date() if not live_weights.empty else None
        )
        start_shortfall, window_end_shortfall = _window_shortfalls(
            model, effective_start, effective_end
        )
        end_shortfall = _resolve_end_shortfall(
            window_end_shortfall,
            execution_clipped,
            model.open_run,
        )
        # Demoted to DEBUG: a redundant restatement of the orchestrator's
        # per-asset DATA GAP warning (the user-facing signal) and the Run
        # Summary's asterisked effective dates. See DECISIONS.md.
        if start_shortfall:
            logger.debug(
                "Effective window starts %s — later than requested start_date %s",
                effective_start,
                model.start_date,
            )
        if end_shortfall:
            logger.debug(
                "Effective window ends %s — earlier than requested end_date %s",
                effective_end,
                model.end_date,
            )

        # Step 4 — Dot product of weights × asset returns → portfolio period returns.
        period_returns = _compute_period_returns(live_weights, asset_returns)
        rf_ticker = model.risk_free_ticker.ticker
        if rf_ticker in asset_returns.columns:
            rf_period_returns = asset_returns[rf_ticker].copy()
        else:
            rf_period_returns = pd.Series(
                float("nan"), index=asset_returns.index, dtype=float
            )
        rf_period_returns.name = "rf_period_return"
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
            allocation=allocation,
            model=model,
            asset_tickers=asset_tickers,
            model_period_returns=period_returns,
            preserve_trailing_benchmark_nan=(
                model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE
            ),
        )
        portfolio_vals = _compute_all_portfolio_values(
            period_ret_df, model.start_balance
        )
        drawdown_df = _compute_all_drawdowns(portfolio_vals)
        annual_ret_df = _compute_all_annual_returns(period_ret_df)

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
            rf_period_returns=rf_period_returns,
            allocations=allocation,
            price_data=prices,
            indicator_data=indicators,
            signal_data=signals,
            decision_data=decisions,
            period_returns_df=period_ret_df,
            portfolio_values_df=portfolio_vals,
            drawdown_df=drawdown_df,
            annual_returns_df=annual_ret_df,
            effective_start=effective_start,
            effective_end=effective_end,
            start_shortfall=start_shortfall,
            end_shortfall=end_shortfall,
            leading_asset_shortfalls=leading_asset_shortfalls,
        )

        logger.debug("SimulationLayer.run() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _leading_unavailable_periods(usable: pd.Series) -> int:
    """Return the length of the leading False run in a period-availability series."""
    count = 0
    for value in usable:
        if bool(value):
            break
        count += 1
    return count


def _universe_lbp_scores(
    indicators: IndicatorData,
    universe: Universe,
) -> pd.DataFrame:
    """Return one universe's flat LBP score frame, or an empty frame if absent."""
    frame = indicators.by_universe.get(universe.value)
    if frame is None:
        return pd.DataFrame()
    try:
        scores = frame.xs("lbp_score", axis=1, level=1)
    except (KeyError, TypeError):
        return pd.DataFrame(index=frame.index)
    return scores.loc[:, ~scores.columns.duplicated()]


def _effective_universe_members(
    model: Model,
) -> list[tuple[Universe, list[TickerConfig]]]:
    """Return de-duplicated effective ticker membership for each TAA role.

    When the possession universe is derived from the offensive tickers
    (possession_tickers empty) AND possession is scored with the same effective
    LBP as offensive, the possession-role scores are identical to the offensive
    scores, so the possession-role shortfalls would duplicate the offensive ones
    exactly; the possession role is dropped in that case. It is kept whenever
    possession_lbp diverges (a genuinely different score, hence a real
    possession-specific shortfall) or when possession_tickers is explicit.
    """
    taa = model.taa_config
    collapse_possession = (
        not model.possession_tickers
        and taa is not None
        and taa.lbp(Universe.POSSESSION) == taa.lbp(Universe.OFFENSIVE)
    )
    possession: list[TickerConfig] = (
        []
        if collapse_possession
        else (model.possession_tickers or model.offensive_tickers)
    )
    configured = (
        (Universe.POSSESSION, possession),
        (Universe.OFFENSIVE, model.offensive_tickers),
        (Universe.DEFENSIVE, model.defensive_tickers),
    )
    return [
        (universe, list({tc.ticker: tc for tc in ticker_configs}.values()))
        for universe, ticker_configs in configured
    ]


def _membership_periods(
    index: pd.DatetimeIndex, config: TickerConfig
) -> pd.DatetimeIndex:
    """Return periods inside any membership window, or the original index."""
    if config.membership is None:
        return index
    active = pd.Series(False, index=index, dtype=bool)
    for start, end in config.membership:
        in_window = index >= pd.Timestamp(start)
        if end is not None:
            in_window &= index <= pd.Timestamp(end)
        active |= in_window
    return index[active]


def _taa_leading_asset_shortfalls(
    model: Model,
    indicators: IndicatorData,
    window_index: pd.DatetimeIndex,
) -> list[AssetLeadingShortfall]:
    """Compute per-role leading score unavailability for a TAA strategy."""
    shortfalls: list[AssetLeadingShortfall] = []
    for universe, configs in _effective_universe_members(model):
        scores = _universe_lbp_scores(indicators, universe)
        for config in configs:
            ticker = config.ticker
            active_index = _membership_periods(window_index, config)
            if ticker in scores.columns:
                usable = scores[ticker].reindex(active_index).notna()
                periods = _leading_unavailable_periods(usable)
            else:
                periods = len(active_index)
            if periods > 0:
                shortfalls.append(
                    AssetLeadingShortfall(
                        ticker,
                        universe.value,
                        periods,
                        membership_explained=(
                            config.membership is not None
                            and periods < len(active_index)
                        ),
                    )
                )
    return shortfalls


def _buy_and_hold_leading_asset_shortfalls(
    model: Model,
    availability: pd.DataFrame,
    window_index: pd.DatetimeIndex,
) -> list[AssetLeadingShortfall]:
    """Compute leading price unavailability for a buy-and-hold strategy."""
    shortfalls: list[AssetLeadingShortfall] = []
    configs = {tc.ticker: tc for tc in model.tickers}
    for ticker, config in configs.items():
        active_index = _membership_periods(window_index, config)
        if ticker in availability.columns:
            usable = (
                availability[ticker]
                .resample(model.trading_frequency)
                .max()
                .reindex(active_index)
                .fillna(False)
                .astype(bool)
            )
            periods = _leading_unavailable_periods(usable)
        else:
            periods = len(active_index)
        if periods > 0:
            shortfalls.append(
                AssetLeadingShortfall(
                    ticker,
                    None,
                    periods,
                    membership_explained=(
                        config.membership is not None and periods < len(active_index)
                    ),
                )
            )
    return shortfalls


def _leading_asset_shortfalls(
    model: Model,
    indicators: IndicatorData,
    availability: pd.DataFrame,
    window_index: pd.DatetimeIndex,
) -> list[AssetLeadingShortfall]:
    """Compute leading asset unavailability on Simulation's live period grid."""
    if indicators.by_universe:
        return _taa_leading_asset_shortfalls(model, indicators, window_index)
    return _buy_and_hold_leading_asset_shortfalls(model, availability, window_index)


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


def _clip_dead_periods(
    weights: pd.DataFrame,
    asset_returns: pd.DataFrame,
    availability: pd.DataFrame,
    trading_frequency: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Drop leading and trailing runs of dead periods from the live window.

    A period is dead when the model holds no live position at all: no
    traded (weights-column) ticker has any genuine data in the period per
    PriceData.availability, or the weights row itself is all-NaN. This
    happens when the entire traded universe starts after model.start_date
    (e.g. a single-asset model on a fund with a late inception) or ends
    before model.end_date.

    availability — not asset returns — is the dead signal because it is
    captured before the market-data ffill: a leading NaN return can also
    mean "no warmup anchor for pct_change" (a normal condition handled by
    the NaN → 0.0 rule), and a trailing stale-ffilled price yields 0.0
    returns, not NaN. Availability distinguishes genuinely absent data
    from both.

    Only the leading and trailing dead runs are clipped — internal dead
    periods are preserved and handled by _compute_period_returns's
    NaN → 0.0 rule. A single late-joining ticker in a model where any
    other traded asset has data clips nothing.

    Parameters
    ----------
    weights : pd.DataFrame
        Live-period weights (post-warmup-truncation), date × ticker.
    asset_returns : pd.DataFrame
        Output of _compute_asset_returns — aligned to weights.index.
    availability : pd.DataFrame
        PriceData.availability — date × ticker bool mask, source-native
        (typically daily) index. False = no genuine data that day.
    trading_frequency : str
        Pandas offset alias for the period grid, e.g. "ME".

    Returns
    -------
    (weights, asset_returns) — both clipped to the same alive span.

    Raises
    ------
    ValueError
        If every live period is dead — the run would be a flat, meaningless
        series; failing fast surfaces the data problem instead.
    """
    if weights.empty:
        return weights, asset_returns

    # Per-period availability: True if any traded ticker has data on any
    # day inside the period. Aligned to the weights index the same way as
    # asset returns (ffill for PV/YF calendar divergence); dates before the
    # first availability row stay NaN → not available.
    period_avail = (
        availability.reindex(columns=weights.columns)
        .fillna(False)
        .resample(trading_frequency)
        .max()
        .any(axis=1)
        .reindex(weights.index, method="ffill")
        .fillna(False)
    )

    dead = ~period_avail | weights.isna().all(axis=1)
    alive = ~dead

    if not alive.any():
        raise ValueError(
            "No traded asset has any data in any live period "
            f"({weights.index[0].date()}..{weights.index[-1].date()}) — "
            "the model's traded universe has no coverage inside the "
            "simulation window. Check ticker coverage against the model "
            "start/end dates."
        )

    alive_positions = alive.to_numpy().nonzero()[0]
    first, last = alive_positions[0], alive_positions[-1]
    n_leading = first
    n_trailing = len(weights) - 1 - last
    if n_leading or n_trailing:
        # DEBUG: mechanical echo of the orchestrator DATA GAP warning; see
        # DECISIONS.md. The user-facing signal stays at the orchestrator.
        logger.debug(
            "_clip_dead_periods: dropped %d leading / %d trailing dead "
            "period(s) — effective window %s..%s",
            n_leading,
            n_trailing,
            weights.index[first].date(),
            weights.index[last].date(),
        )
    return weights.iloc[first : last + 1], asset_returns.iloc[first : last + 1]


def _window_shortfalls(
    model: Model,
    effective_start: date | None,
    effective_end: date | None,
) -> tuple[bool, bool]:
    """
    Compare the effective simulation window against the requested model
    window at trading-frequency granularity.

    Granularity mirrors market_data._check_coverage's convention:
      ME  — (year, month) comparison, so a month-end first period does not
            flag against a start_date on the 1st of the same month.
      W-* — ISO (year, week) comparison.
      D/B — flags only when the difference exceeds 4 calendar days
            (weekend + holiday tolerance).

    Parameters
    ----------
    model : Model
        Supplies start_date, end_date, trading_frequency.
    effective_start / effective_end : date | None
        First / last simulated period. None (empty window) → no flags.

    Returns
    -------
    (start_shortfall, end_shortfall) — True when the effective bound falls
    short of the requested window.
    """
    if effective_start is None or effective_end is None:
        return False, False

    freq = model.trading_frequency
    if freq == "ME":
        start_short = (effective_start.year, effective_start.month) > (
            model.start_date.year,
            model.start_date.month,
        )
        end_short = (effective_end.year, effective_end.month) < (
            model.end_date.year,
            model.end_date.month,
        )
    elif freq.startswith("W"):
        start_short = (
            effective_start.isocalendar()[:2] > model.start_date.isocalendar()[:2]
        )
        end_short = effective_end.isocalendar()[:2] < model.end_date.isocalendar()[:2]
    else:  # D / B
        start_short = (effective_start - model.start_date).days > 4
        end_short = (model.end_date - effective_end).days > 4

    return start_short, end_short


def _resolve_end_shortfall(
    window_end_shortfall: bool,
    execution_clipped: bool,
    open_run: bool,
) -> bool:
    """Preserve real execution clips while relaxing an open future window."""
    return execution_clipped or (window_end_shortfall and not open_run)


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


def _execution_prices_for_ticker(
    native: pd.Series,
    signal_end: pd.Timestamp,
    boundaries: pd.DatetimeIndex,
    execution_prices: pd.DataFrame,
    signal_period_prices: pd.DataFrame,
    ticker: str,
    open_run: bool,
) -> NDArray[np.float64]:
    """
    Sample all boundaries for one ticker.

    Native and execution indexes must be sorted, unique DatetimeIndex instances.
    """
    samples = np.full(len(boundaries), np.nan, dtype=float)
    if boundaries.empty:
        return samples

    n_signal = native.index.searchsorted(signal_end, side="right")
    anchor_positions = native.index.searchsorted(boundaries, side="right") - 1
    anchor_positions = np.minimum(anchor_positions, n_signal - 1)
    no_anchor = anchor_positions < 0
    execution_positions = anchor_positions + 1
    no_successor = execution_positions >= len(native)

    valid_positions = np.flatnonzero(~no_anchor & ~no_successor)
    execution_dates = native.index.take(execution_positions[valid_positions])
    execution_rows = execution_prices.index.get_indexer(execution_dates)
    present = execution_rows >= 0
    sample_positions = valid_positions[present]
    execution_rows = execution_rows[present]
    values = execution_prices[ticker].to_numpy()[execution_rows]
    usable = pd.notna(values)
    samples[sample_positions[usable]] = np.asarray(values[usable], dtype=float)

    if open_run and no_successor[-1]:
        samples[-1] = float(signal_period_prices.at[boundaries[-1], ticker])
    return samples


def _compute_execution_period_prices(
    prices: PriceData,
    model: Model,
) -> pd.DataFrame:
    """Sample each ticker one genuine session after signal-period anchors."""
    if prices.execution_prices is None:
        raise ValueError("execution price frame is required for next_close")

    signal_period_prices = _compute_period_prices(
        prices.prices, model.trading_frequency
    )
    boundaries = signal_period_prices.index
    assert isinstance(boundaries, pd.DatetimeIndex)
    sampled = pd.DataFrame(
        float("nan"),
        index=boundaries,
        columns=prices.execution_prices.columns,
        dtype=float,
    )
    signal_end = pd.Timestamp(prices.prices.index.max())
    for ticker in sampled.columns:
        native = prices.native_observations.get(ticker)
        if native is None or native.empty:
            continue
        sampled[ticker] = _execution_prices_for_ticker(
            native,
            signal_end,
            boundaries,
            prices.execution_prices,
            signal_period_prices,
            ticker,
            model.open_run,
        )
    return sampled


def _compute_execution_asset_returns(
    period_prices: pd.DataFrame,
    weights_index: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Compute next-close returns without filling missing endpoints."""
    raw_returns = period_prices.pct_change(1, fill_method=None)
    return raw_returns.reindex(weights_index, method="ffill")


def _execution_period_is_valid(
    weights: pd.Series,
    returns: pd.Series,
    risk_free_ticker: str,
) -> bool:
    """Return whether every held ticker plus risk-free executed this period."""
    required = set(weights.index[weights.fillna(0.0).ne(0.0)])
    required.add(risk_free_ticker)
    return all(
        ticker in returns.index and pd.notna(returns[ticker]) for ticker in required
    )


def _clip_unexecutable_tail(
    weights: pd.DataFrame,
    period_prices: pd.DataFrame,
    risk_free_ticker: str,
) -> tuple[pd.DataFrame, bool, pd.DataFrame]:
    """Clip trailing periods lacking a required-set execution return.

    Returns the clipped weights, whether any trailing period was dropped, and the
    aligned execution returns (over the pre-clip index) so the caller can reuse
    them instead of recomputing the pct_change.
    """
    aligned = _compute_execution_asset_returns(period_prices, weights.index)
    if weights.empty:
        return weights, False, aligned
    valid = pd.Series(
        [
            _execution_period_is_valid(
                weights.loc[dt], aligned.loc[dt], risk_free_ticker
            )
            for dt in weights.index
        ],
        index=weights.index,
    )
    positions = valid.to_numpy().nonzero()[0]
    if not len(positions):
        raise ValueError(
            "No live period has executable held-ticker and risk-free prices"
        )
    last = int(positions[-1])
    clipped = last < len(weights) - 1
    return weights.iloc[: last + 1], clipped, aligned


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
        logger.debug(
            "_compute_period_returns: NaN asset return(s) in %d live period(s), "
            "%s..%s — treating as 0.0 (hold at prior value). Periods: %s",
            len(nan_periods),
            nan_periods[0].date(),
            nan_periods[-1].date(),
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
    allocation: AllocationSeries,
    model: Model,
    asset_tickers: list[str],
    model_period_returns: pd.Series,
    preserve_trailing_benchmark_nan: bool = False,
) -> pd.DataFrame:
    """
    Build the full period_returns_df with all column keys.

    Columns
    -------
    COL_KEY_MODEL     — the model portfolio period returns (pre-computed, no NaN).
    COL_KEY_OFFENSIVE - return of the shifted offensive pick held each period.
                        NaN if the shifted pick is NaN (Decision 7).
    COL_KEY_DEFENSIVE - return of the shifted defensive pick held each period.
                        NaN if the shifted pick is NaN (Decision 7).
    bm_ticker         — raw period return of the benchmark ticker; NaN filled
                        0.0 so the benchmark series compounds gap-free (same
                        hold-at-prior-value treatment as the model column).
    asset_tickers     — raw buy-and-hold period return for each ticker; NaN stays NaN.

    Parameters
    ----------
    period_prices : pd.DataFrame
        Period-end prices at trading_frequency.
    weights_index : pd.DatetimeIndex
        Live (post-warmup) rebalance date sequence.
    allocation : AllocationSeries
        Allocation layer output carrying shifted offensive/defensive picks.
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
    raw_returns = _raw_period_returns(period_prices, preserve_trailing_benchmark_nan)
    aligned = raw_returns.reindex(weights_index, method="ffill")

    bm_ticker = model.benchmark_ticker.ticker
    data: dict[str, pd.Series] = {}

    # Model column (pre-computed, no NaN)
    data[COL_KEY_MODEL] = model_period_returns

    # Offensive universe hypothetical - from shifted allocation picks
    off_univ = allocation.chosen_universe_assets.get(
        "offensive", pd.DataFrame(index=weights_index)
    )
    if "next_asset_1" in off_univ.columns:
        off_picks = off_univ["next_asset_1"].reindex(weights_index)
        data[COL_KEY_OFFENSIVE] = _lookup_per_period_returns(off_picks, aligned)

    # Defensive universe hypothetical - from shifted allocation picks
    def_univ = allocation.chosen_universe_assets.get(
        "defensive", pd.DataFrame(index=weights_index)
    )
    if "next_asset_1" in def_univ.columns:
        def_picks = def_univ["next_asset_1"].reindex(weights_index)
        data[COL_KEY_DEFENSIVE] = _lookup_per_period_returns(def_picks, aligned)

    # Benchmark — fill NaN with 0.0 (hold at prior value) so it compounds
    # gap-free. Note: because the benchmark is inserted first, its per-asset
    # column shows the same filled series, not the raw NaN one.
    if bm_ticker in aligned.columns:
        data[bm_ticker] = _benchmark_period_returns(
            aligned[bm_ticker], preserve_trailing_benchmark_nan
        )

    # Per-asset tickers — raw buy-and-hold, NaN stays NaN
    for ticker in asset_tickers:
        if ticker in aligned.columns and ticker not in data:
            data[ticker] = aligned[ticker]

    return pd.DataFrame(data, index=weights_index)


def _raw_period_returns(
    period_prices: pd.DataFrame,
    preserve_trailing_benchmark_nan: bool,
) -> pd.DataFrame:
    """Compute legacy or strict-endpoint raw returns for unified outputs."""
    if preserve_trailing_benchmark_nan:
        return period_prices.pct_change(1, fill_method=None)
    return period_prices.pct_change(1)


def _benchmark_period_returns(
    returns: pd.Series,
    preserve_trailing_nan: bool,
) -> pd.Series:
    """Fill legacy/internal gaps while retaining an execution-tail gap."""
    result = returns.copy()
    if not preserve_trailing_nan:
        return result.fillna(0.0)
    valid = result.dropna()
    if not valid.empty:
        result.loc[: valid.index[-1]] = result.loc[: valid.index[-1]].fillna(0.0)
    return result


def _compute_all_portfolio_values(
    period_returns_df: pd.DataFrame,
    start_balance: float,
) -> pd.DataFrame:
    """
    For each column in period_returns_df, compound from start_balance.

    portfolio_values[t] = start_balance * product(1 + r_i for i in 0..t)

    NaN entries stay NaN in place; compounding resumes at the next valid
    period (cumprod skips NaN factors). A column whose asset starts
    mid-window therefore begins compounding from start_balance at its first
    valid period. The COL_KEY_MODEL column is guaranteed NaN-free.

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

    Formula: (1 + period_returns_df).resample("YE").prod(min_count=1) - 1
    Index is converted to integer years.

    NaN policy: a year with SOME valid periods compounds over just those
    periods (partial-year return, e.g. mid-year inception). A year with NO
    valid periods is NaN — min_count=1 is load-bearing here: without it,
    .prod() returns an empty product of 1.0 and an all-NaN year would be
    reported as a fabricated 0.0% annual return.

    Parameters
    ----------
    period_returns_df : pd.DataFrame

    Returns
    -------
    pd.DataFrame — year (int) × column key.
    """
    annual = (1 + period_returns_df).resample("YE").prod(min_count=1) - 1
    annual.index = annual.index.year
    return annual
