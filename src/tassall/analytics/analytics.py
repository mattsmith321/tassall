"""
analytics.py — Analytics layer entry point.

The Analytics layer is "The Scoreboard": it consumes BacktestResult and Model,
computes summary performance metrics for both the model portfolio and an optional
benchmark, and produces MetricsResult.

## Responsibilities

  - Compute all performance metrics from BacktestResult.portfolio_value and
    BacktestResult.period_returns.
  - Derive rf period returns from result.price_data for Sharpe/Sortino.
  - Derive monthly inflation returns from result.price_data for real End
    Balance, real CAGR, and annual inflation reference values.
  - Read the benchmark value/returns from the unified frames (they are
    pre-computed in the Simulation layer — never recompounded here) and
    compute a parallel MetricsResult for the benchmark.
  - Thread the Orchestrator-supplied RunContext onto MetricsResult so the
    Presentation layer has execution metadata; synthesise a minimal
    fallback only when called without one (tests).

## What this layer does NOT do

  - Perform any I/O.
  - Mutate any upstream contract.
  - Define any dataclasses — all imports from tassall.contracts.
  - Pass Model to the Presentation layer.
  - Hardcode annualisation factors — all derived from trading_frequency via
    _get_periods_per_year().

## Metric conventions

  - All return metrics are decimal floats (0.10 = 10%).
  - max_drawdown is a negative float (-0.35 = 35% drawdown).
  - Sharpe/Sortino/Calmar/UPI are annualised.
  - annualised_volatility = std(period_returns, ddof=1) * sqrt(periods_per_year).
  - CAGR is the annualised geometric mean of period returns (PV-matching).
  - active_return and beta are 0.0 on benchmark_metrics (no recursive benchmark).
  - Model ticker strings are bare symbols; only the benchmark MetricsResult
    name is decorated as "SOURCE:TICKER" for display.

## Patterns

  - AnalyticsLayer class with a single compute() method.
  - Internal helpers as module-level functions for testability.
  - DEBUG logging via logging.getLogger("tassall.analytics").
  - No dataclasses defined here — all imports from tassall.contracts.
  - analytics/__init__.py exports AnalyticsLayer.
"""

from __future__ import annotations

import enum
import logging
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from fractions import Fraction
from typing import NamedTuple, cast

import numpy as np
import pandas as pd
from pandas.tseries.frequencies import to_offset

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    LBP_WEIGHTING_PERF,
    POSSESSION_MODE_BREADTH,
    TRADE_EXECUTION_NEXT_CLOSE,
    AllocationStats,
    BacktestResult,
    BlendAllocation,
    BlendSignals,
    CurrentModelSignal,
    DrawdownEpisode,
    FundAllocation,
    MetricsResult,
    Model,
    ModelSignals,
    ModelTrade,
    ModelTradesReport,
    PeriodSignal,
    PeriodSignalRow,
    PeriodSignalTable,
    PriceData,
    RollingReturnWindow,
    RunContext,
    SignalContextTable,
    SignalScoreRow,
    SleeveMove,
    SleeveRun,
    SleeveSignal,
    TickerConfig,
    Universe,
    UpDownMarketRow,
)

logger = logging.getLogger("tassall.analytics")


# ===========================================================================
# Annualisation lookup
# ===========================================================================

_PERIODS_PER_YEAR: dict[str, float] = {
    "ME": 12.0,
    "MS": 12.0,
    "W-MON": 52.0,
    "W-TUE": 52.0,
    "W-WED": 52.0,
    "W-THU": 52.0,
    "W-FRI": 52.0,
    "W": 52.0,
    "QS": 4.0,
    "Q": 4.0,
    "D": 252.0,
    "B": 252.0,
}


class _InflationCoverage(enum.Enum):
    """Coverage state for the monthly CPI grid over a backtest window."""

    FULL = "full"
    TRAILING_LAG = "trailing_lag"
    TRAILING_STALE = "trailing_stale"
    BROKEN = "broken"


# ===========================================================================
# Public entry point
# ===========================================================================


class AnalyticsLayer:
    """
    Transforms BacktestResult into MetricsResult.

    Consumes: BacktestResult, Model
    Produces: MetricsResult

    No side effects. No I/O.
    """

    def compute(
        self,
        result: BacktestResult,
        model: Model,
        run_context: "RunContext | None" = None,
        *,
        sleeves: Sequence[SleeveRun] = (),
    ) -> MetricsResult:
        """
        Main entry point. Called by the Orchestrator after SimulationLayer.run().

        Parameters
        ----------
        result : BacktestResult
            Output of the Simulation layer.
        model : Model
            Hydrated model config. Used for trading_frequency, start_balance,
            risk_free_ticker, and benchmark_ticker.
        run_context : RunContext | None
            Execution metadata created by the Orchestrator. If None (e.g. in
            tests), a minimal RunContext is synthesised from model.name.
        sleeves : Sequence[SleeveRun]
            MODEL ticker runs retained during composite price assembly.

        Returns
        -------
        MetricsResult
        """
        logger.debug(
            "AnalyticsLayer.compute() starting — model=%s, periods=%d",
            model.name,
            len(result.portfolio_value),
        )

        ppy = _get_periods_per_year(model.trading_frequency)
        logger.debug(
            "periods_per_year=%.1f for trading_frequency=%s",
            ppy,
            model.trading_frequency,
        )

        # --- Risk-free returns ---
        rf_returns = result.rf_period_returns.reindex(result.portfolio_value.index)
        if rf_returns.isna().any():
            missing = [value.date() for value in rf_returns.index[rf_returns.isna()]]
            logger.debug("Missing risk-free periods for %s: %s", model.name, missing)
            raise ValueError(
                f"Risk-free execution returns contain missing periods: "
                f"{len(missing)} periods, {missing[0]} to {missing[-1]}"
            )
        logger.debug(
            "RF returns computed: %d periods, mean=%.6f",
            len(rf_returns),
            rf_returns.mean(),
        )

        # --- Monthly inflation returns and coverage ---
        baseline_month, window_end_month = _calendar_window(
            result.portfolio_value.index, model.trading_frequency
        )
        inflation_bounds = result.price_data.observation_bounds.get(
            model.inflation_ticker.ticker
        )
        monthly_inflation = _compute_monthly_inflation(
            price_data=result.price_data,
            inflation_ticker=model.inflation_ticker.ticker,
            baseline_month=baseline_month,
            window_end_month=window_end_month,
        )
        inflation_coverage = _classify_inflation_coverage(
            monthly_inflation,
            inflation_bounds,
            baseline_month,
            window_end_month,
        )
        _log_inflation_coverage(
            model.inflation_ticker.ticker,
            inflation_coverage,
            inflation_bounds,
            baseline_month,
            window_end_month,
        )

        # --- Benchmark portfolio value and returns (pre-computed in SimulationLayer) ---
        bm_ticker = model.benchmark_ticker.ticker
        # These unified frames are populated by the Simulation layer before
        # analytics runs (Optional in the contract only for partial results).
        assert result.portfolio_values_df is not None
        assert result.period_returns_df is not None
        bm_portfolio_value_full = result.portfolio_values_df[bm_ticker]
        bm_period_returns = result.period_returns_df[bm_ticker]
        bm_valid_returns = bm_period_returns.dropna()
        bm_portfolio_value = bm_portfolio_value_full.reindex(bm_valid_returns.index)
        bm_rf_returns = rf_returns.reindex(bm_valid_returns.index)
        logger.debug(
            "Benchmark '%s' portfolio value: start=%.2f, end=%.2f",
            bm_ticker,
            bm_portfolio_value.iloc[0],
            bm_portfolio_value.iloc[-1],
        )

        # --- RunContext — supplied by Orchestrator; synthesise minimal fallback for tests ---
        run_context = _resolve_run_context(run_context, model)

        # --- Strategy metrics ---
        metrics = _compute_metrics(
            portfolio_value=result.portfolio_value,
            period_returns=result.period_returns,
            rf_returns=rf_returns,
            benchmark_returns=bm_period_returns,
            periods_per_year=ppy,
            start_balance=model.start_balance,
            model_name=model.name,
            run_context=run_context,
            is_benchmark=False,
            monthly_inflation=monthly_inflation,
            coverage=inflation_coverage,
            inflation_bounds=inflation_bounds,
        )

        # --- Benchmark metrics ---
        bm_source = model.benchmark_ticker.source
        bm_name = f"{bm_source}:{bm_ticker}"
        bm_metrics = _compute_metrics(
            portfolio_value=bm_portfolio_value,
            period_returns=bm_valid_returns,
            rf_returns=bm_rf_returns,
            benchmark_returns=bm_valid_returns,
            periods_per_year=ppy,
            start_balance=model.start_balance,
            model_name=bm_name,
            run_context=run_context,
            is_benchmark=True,
            monthly_inflation=monthly_inflation,
            coverage=inflation_coverage,
            inflation_bounds=inflation_bounds,
        )

        metrics.benchmark_metrics = bm_metrics
        _attach_report_figures(
            metrics,
            bm_metrics,
            result,
            bm_portfolio_value,
            bm_period_returns,
            bm_valid_returns,
            rf_returns,
            model.trading_frequency,
        )
        metrics.annual_inflation = _compute_annual_inflation(
            monthly_inflation, inflation_coverage
        )

        # --- Per-universe MetricsResult ---
        metrics.universe_metrics = _compute_universe_metrics(
            result=result,
            rf_returns=rf_returns,
            bm_period_returns=bm_period_returns,
            ppy=ppy,
            start_balance=model.start_balance,
            run_context=run_context,
        )

        # --- Per-asset MetricsResult ---
        metrics.asset_metrics = _compute_asset_metrics(
            result=result,
            rf_returns=rf_returns,
            bm_period_returns=bm_period_returns,
            bm_ticker=bm_ticker,
            ppy=ppy,
            start_balance=model.start_balance,
            run_context=run_context,
        )

        # --- Held-period allocation stats (assets + universes) ---
        metrics.allocation_stats = _compute_allocation_stats(
            result=result,
            model=model,
            num_periods=metrics.num_periods,
        )

        # --- Trading activity (semantic single-held-asset models only) ---
        if _supports_activity_metrics(model):
            (
                metrics.trade_count,
                metrics.annualized_turnover,
                metrics.average_turnover_per_period,
            ) = _compute_activity_metrics(
                result.allocations.weights,
                pd.DatetimeIndex(result.period_returns.index),
                ppy,
            )

        # --- Model Trades surface (monthly TAA only) ---
        as_of = min(model.end_date, run_context.timestamp.date())
        metrics.trades_report = _compute_gated_trades_report(result, model, as_of=as_of)
        metrics.blend_signals = _build_blend_report(result, model, sleeves, as_of)

        logger.debug(
            "AnalyticsLayer.compute() complete — CAGR=%.4f, Sharpe=%.4f, MaxDD=%.4f, "
            "universe_metrics=%s, asset_metrics=%s, allocation_stats=%s",
            metrics.cagr,
            metrics.sharpe,
            metrics.max_drawdown,
            list(metrics.universe_metrics.keys()) if metrics.universe_metrics else [],
            list(metrics.asset_metrics.keys()) if metrics.asset_metrics else [],
            list(metrics.allocation_stats.keys()) if metrics.allocation_stats else [],
        )
        return metrics


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


_CanonicalAllocation = tuple[tuple[str, Fraction], ...]
_Holdings = tuple[tuple[str, float], ...]
_HoldingEpisode = tuple[str, _Holdings, pd.DatetimeIndex]
_ACTIVITY_EPSILON = 1e-9


def _resolve_run_context(run_context: RunContext | None, model: Model) -> RunContext:
    """Return the supplied context or synthesize the test-friendly fallback."""
    if run_context is not None:
        return run_context

    from datetime import datetime as _dt

    return RunContext(run_id=f"{model.name}_Results", timestamp=_dt.now())


def _supports_activity_metrics(model: Model) -> bool:
    """Return whether the model semantically holds one asset at a time."""
    return model.strategy == "ASSET" or (
        model.taa_config is not None and model.max_asset_slots == 1
    )


def _compute_activity_metrics(
    weights: pd.DataFrame,
    live_index: pd.DatetimeIndex,
    ppy: float,
) -> tuple[int, float, float]:
    """Return trade count, annualized turnover, and mean period turnover."""
    live_weights = weights.reindex(live_index)
    valid_pairs = live_weights.notna().all(axis=1) & live_weights.shift().notna().all(
        axis=1
    )
    one_way_turnover = live_weights.diff().abs().sum(axis=1) / 2.0
    valid_turnover = one_way_turnover.loc[valid_pairs]
    if valid_turnover.empty:
        return 0, 0.0, 0.0

    average_turnover = float(valid_turnover.mean())
    trade_count = int((valid_turnover > _ACTIVITY_EPSILON).sum())
    return trade_count, average_turnover * ppy, average_turnover


def _period_finished(as_of: date, label: pd.Timestamp) -> bool:
    return bool(as_of >= label.date())


def _compute_gated_trades_report(
    result: BacktestResult, model: Model, *, as_of: date | None = None
) -> ModelTradesReport | None:
    """Return the report only for a monthly TAA signal pipeline."""
    if _supports_trades_report(result, model):
        return _compute_trades_report(result, model, as_of=as_of)
    return None


def _supports_trades_report(result: BacktestResult, model: Model) -> bool:
    return (
        model.taa_config is not None
        and result.indicator_data is not None
        and bool(result.indicator_data.by_universe)
        and model.trading_frequency == "ME"
    )


def _sleeve_signal(
    ticker: TickerConfig,
    weight: int,
    run: SleeveRun | None,
    as_of: date,
    final_end: date,
    current_end: date,
) -> SleeveSignal:
    reference = ticker.ticker
    if ticker.source != "MODEL":
        return SleeveSignal(reference, reference, weight, "fixed", None, None)
    if run is None:
        return SleeveSignal(reference, reference, weight, "tactical", None, None)

    title = run.model.title or run.model.name
    if not _supports_trades_report(run.result, run.model):
        kind = "fixed" if run.model.strategy in {"ASSET", "PORTFOLIO"} else "tactical"
        return SleeveSignal(reference, title, weight, kind, None, None)

    signals = _build_model_signals(run.result, run.model, as_of)
    started = {}
    if signals is not None:
        started = {
            p.period_end: p
            for p in (signals.final, signals.current)
            if p is not None and p.is_started
        }
    return SleeveSignal(
        reference,
        title,
        weight,
        "signal",
        started.get(final_end),
        started.get(current_end),
    )


def _shared_prices_through(
    signals: Sequence[PeriodSignal], *, current: bool
) -> date | None:
    if current and any(p.prices_ahead for p in signals):
        return None
    stamps = {p.prices_through for p in signals}
    return stamps.pop() if len(stamps) == 1 else None


def _build_blend_signals(
    model: Model, sleeves: Sequence[SleeveRun], as_of: date
) -> BlendSignals | None:
    portfolio = model.portfolio_config
    if (
        model.strategy != "PORTFOLIO"
        or model.trading_frequency != "ME"
        or portfolio is None
        or len(portfolio.weights) != len(model.tickers)
    ):
        return None

    offset = to_offset(model.trading_frequency)
    cutoff = offset.rollforward(pd.Timestamp(as_of))
    finished = _period_finished(as_of, cutoff)
    final = cutoff if finished else cutoff - offset
    current = final + offset
    runs = {run.reference: run for run in sleeves}
    rows = tuple(
        _sleeve_signal(
            ticker, weight, runs.get(ticker.ticker), as_of, final.date(), current.date()
        )
        for ticker, weight in zip(model.tickers, portfolio.weights, strict=True)
    )
    if not any(row.kind == "signal" for row in rows):
        return None
    return _blend_cards(
        rows, final, current, (current + offset).date(), finished, model.open_run
    )


def _blend_cards(
    rows: tuple[SleeveSignal, ...],
    final: pd.Timestamp,
    current: pd.Timestamp,
    current_target: date,
    finished: bool,
    open_run: bool,
) -> BlendSignals:
    return BlendSignals(
        final_end=final.date(),
        final_target=current.date(),
        current_end=current.date(),
        current_target=current_target,
        is_finished=finished,
        is_upcoming=finished and open_run,
        final_through=_shared_prices_through(
            [row.final for row in rows if row.final is not None], current=False
        ),
        current_through=_shared_prices_through(
            [row.current for row in rows if row.current is not None], current=True
        ),
        sleeves=rows,
    )


class _SleevePosition(NamedTuple):
    move: SleeveMove
    closing_weight: float
    held: dict[str, float]
    target: dict[str, float]


def _build_blend_report(
    result: BacktestResult, model: Model, sleeves: Sequence[SleeveRun], as_of: date
) -> BlendSignals | None:
    signals = _build_blend_signals(model, sleeves, as_of)
    if signals is None:
        return None
    allocation = _build_blend_allocation(result, model, sleeves, signals)
    return replace(signals, allocation=allocation)


def _has_closing_weights(closing: pd.DataFrame | None, signals: BlendSignals) -> bool:
    balance = pd.Timestamp(signals.final_end)
    if closing is None or balance not in closing.index:
        return False
    row = closing.loc[balance]
    included = [s.reference for s in signals.sleeves if s.weight]
    return not row.isna().any() and bool(row.reindex(included).gt(0).all())


def _host_block(
    result: BacktestResult, model: Model, signals: BlendSignals, card: BlendAllocation
) -> BlendAllocation | None:
    if any(s.weight < 0 for s in signals.sleeves):
        return replace(card, blocked_reason="unsupported_weights")
    if any(t.membership is not None for t in model.tickers):
        return replace(card, blocked_reason="membership")
    if not _has_closing_weights(result.allocations.closing_weights, signals):
        return replace(
            card, blocked_reason="no_weights", blocked_month=card.balance_end
        )
    schedule = result.allocations.rebalance_due
    if schedule is None or pd.Timestamp(card.target_end) not in schedule.index:
        return replace(
            card, blocked_reason="no_schedule", blocked_month=card.target_end
        )
    return None


def _tactical_holdings(
    row: SleeveSignal, run: SleeveRun, previous: pd.Timestamp, card: BlendAllocation
) -> tuple[dict[str, float], dict[str, float]] | BlendAllocation:
    final = row.final
    if final is not None and final.awaiting:
        return replace(card, blocked_reason="waiting", blocked_tickers=final.awaiting)
    if final is None or final.stance is None:
        return replace(card, blocked_reason="no_signal", blocked_month=card.balance_end)
    decision = run.result.decision_data
    if pd.isna(decision.final_possession.get(previous)):
        return replace(card, blocked_reason="no_signal", blocked_month=previous.date())
    if not final.holdings:
        return replace(card, blocked_reason="no_holding", blocked_month=card.target_end)
    slots = decision.final_assets.reindex(index=[previous]).loc[previous].tolist()
    held = _canonicalize_holdings(slots)
    if held is None:
        return replace(
            card, blocked_reason="no_holding", blocked_month=card.balance_end
        )
    return dict(held[1]), dict(final.holdings)


def _sleeve_position(
    ticker: TickerConfig,
    row: SleeveSignal,
    run: SleeveRun | None,
    closing: float,
    previous: pd.Timestamp,
    card: BlendAllocation,
) -> _SleevePosition | BlendAllocation:
    execution = "signal_close"
    if ticker.source != "MODEL":
        held = target = {ticker.ticker: 1.0}
    elif run is None:
        return replace(card, blocked_reason="no_run")
    elif run.model.strategy == "PORTFOLIO":
        return replace(card, blocked_reason="nested_blend")
    elif row.kind == "tactical":
        return replace(card, blocked_reason="not_monthly")
    else:
        execution = run.model.trade_execution
        if run.model.strategy == "ASSET":
            held = target = {run.model.tickers[0].ticker: 1.0}
        else:
            holdings = _tactical_holdings(row, run, previous, card)
            if isinstance(holdings, BlendAllocation):
                return holdings
            held, target = holdings
    move = SleeveMove(
        row.title, row.weight, execution, tuple(held), tuple(target), held != target
    )
    return _SleevePosition(move, closing, held, target)


def _block_priority(card: BlendAllocation) -> tuple[int, int]:
    reasons = (
        "no_run",
        "nested_blend",
        "not_monthly",
        "waiting",
        "no_signal",
        "no_holding",
    )
    assert card.blocked_reason is not None
    # For each decision check the newer label has precedence.
    ordinal = card.blocked_month.toordinal() if card.blocked_month else 0
    return reasons.index(card.blocked_reason), -ordinal


def _balance_distribution(
    fund: str, positions: list[_SleevePosition], expected: float
) -> tuple[tuple[tuple[str, float], ...], tuple[tuple[str, float], ...]]:
    moves: dict[str, float] = {}
    owners = []
    for position in positions:
        share = position.closing_weight * position.held[fund] / expected
        owners.append((position.move.title, share))
        destinations = position.target if position.move.changed else {fund: 1.0}
        for dest, weight in destinations.items():
            moves[dest] = moves.get(dest, 0.0) + share * weight
    if not any(p.move.changed for p in positions):
        return ((fund, 1.0),), ()
    return tuple(moves.items()), tuple(owners) if len(owners) > 1 else ()


def _fund_allocations(positions: list[_SleevePosition]) -> tuple[FundAllocation, ...]:
    targets: dict[str, float] = {}
    holders: dict[str, list[_SleevePosition]] = {}
    for position in positions:
        for fund, weight in position.target.items():
            targets[fund] = targets.get(fund, 0.0) + position.move.weight / 100 * weight
        for fund in position.held:
            holders.setdefault(fund, []).append(position)
    rows = []
    for fund in dict.fromkeys((*targets, *holders)):
        owners = holders.get(fund, [])
        expected = sum(p.closing_weight * p.held[fund] for p in owners)
        moves, split = (
            _balance_distribution(fund, owners, expected)
            if owners
            else (((fund, 1.0),), ())
        )
        rows.append(
            FundAllocation(
                fund,
                expected if owners else None,
                targets.get(fund, 0.0),
                bool(owners),
                moves,
                split,
            )
        )
    return tuple(rows)


def _calculator_price_day(signals: BlendSignals) -> tuple[str, date | None]:
    stamps = {
        s.final.prices_through
        for s in signals.sleeves
        if s.weight and s.kind == "signal" and s.final is not None
    }
    if not stamps:
        return "none", None
    if len(stamps) == 1 and None not in stamps:
        return "shared", stamps.pop()
    return "mixed", None


def _build_blend_allocation(
    result: BacktestResult,
    model: Model,
    sleeves: Sequence[SleeveRun],
    signals: BlendSignals,
) -> BlendAllocation:
    card = BlendAllocation(
        signals.final_end, signals.final_target, False, "none", None, (), ()
    )
    blocked = _host_block(result, model, signals, card)
    if blocked is not None:
        return blocked
    balance = pd.Timestamp(card.balance_end)
    previous = balance - to_offset(model.trading_frequency)
    closing = result.allocations.closing_weights
    schedule = result.allocations.rebalance_due
    assert closing is not None and schedule is not None
    runs = {run.reference: run for run in sleeves}
    positions = []
    blocks = []
    for ticker, row in zip(model.tickers, signals.sleeves, strict=True):
        if not row.weight:
            continue
        position = _sleeve_position(
            ticker,
            row,
            runs.get(row.reference),
            float(closing.at[balance, row.reference]),
            previous,
            card,
        )
        if isinstance(position, BlendAllocation):
            blocks.append(replace(position, blocked_sleeve=row.title))
        else:
            positions.append(position)
    if blocks:
        return min(blocks, key=_block_priority)
    basis, day = _calculator_price_day(signals)
    return replace(
        card,
        funds=_fund_allocations(positions),
        sleeves=tuple(p.move for p in positions),
        prices_basis=basis,
        prices_through=day,
        rebalance_due=bool(schedule.at[pd.Timestamp(card.target_end)]),
    )


def _compute_trades_report(
    result: BacktestResult, model: Model, *, as_of: date | None = None
) -> ModelTradesReport:
    """Build the monthly TAA Model Trades surface."""
    as_of = as_of or model.end_date
    live_index = pd.DatetimeIndex(result.period_returns.index)
    hold_possession = result.allocations.possession.reindex(live_index)
    hold_assets = result.allocations.chosen_assets.reindex(live_index)
    episodes = _segment_holding_episodes(live_index, hold_possession, hold_assets)
    trades = _build_model_trades(episodes, result, model)
    # Mark the final episode open only when it actually covers the terminal live
    # period. A NaN-key gap in the terminal period (possession/asset NaN, which is
    # possible even though period_returns is NaN-free) leaves the last real episode
    # genuinely closed — and _build_current_model_signal returns None for the same
    # terminal NaN — so the two surfaces stay consistent instead of showing a phantom
    # open/partial row for an episode that already ended.
    if trades and episodes[-1][2][-1] == live_index[-1]:
        price_end = result.price_data.prices.index[-1].date()
        period_partial = not _period_finished(as_of, live_index[-1])
        open_partial = (
            model.open_run
            and model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE
            and price_end <= live_index[-1].date()
        )
        is_partial = period_partial or open_partial
        trades[-1].is_open = True
        trades[-1].is_partial = is_partial
        trades[-1].as_of = price_end if is_partial else None
    return ModelTradesReport(
        trades=trades,
        current_signal=_build_current_model_signal(result, model),
        signals=_build_model_signals(result, model, as_of),
    )


def _segment_holding_episodes(
    live_index: pd.DatetimeIndex,
    hold_possession: pd.Series,
    hold_assets: pd.DataFrame,
) -> list[_HoldingEpisode]:
    """Group periods by possession and canonical per-ticker allocation."""
    episodes: list[_HoldingEpisode] = []
    current_key: tuple[str, _CanonicalAllocation] | None = None
    current_holdings: _Holdings = ()
    current_dates: list[pd.Timestamp] = []

    for period, possession, asset_slots in zip(
        live_index,
        hold_possession,
        hold_assets.itertuples(index=False, name=None),
        strict=True,
    ):
        allocation = _canonicalize_holdings(list(asset_slots))
        if pd.isna(possession) or allocation is None:
            if current_key is not None:
                episodes.append(
                    (current_key[0], current_holdings, pd.DatetimeIndex(current_dates))
                )
            current_key = None
            current_holdings = ()
            current_dates = []
            continue

        canonical_allocation, holdings = allocation
        key = (str(possession), canonical_allocation)
        if current_key != key:
            if current_key is not None:
                episodes.append(
                    (current_key[0], current_holdings, pd.DatetimeIndex(current_dates))
                )
            current_key = key
            current_holdings = holdings
            current_dates = [pd.Timestamp(period)]
        else:
            current_dates.append(pd.Timestamp(period))

    if current_key is not None:
        episodes.append(
            (current_key[0], current_holdings, pd.DatetimeIndex(current_dates))
        )
    return episodes


def _canonicalize_holdings(
    asset_slots: list[object],
) -> tuple[_CanonicalAllocation, _Holdings] | None:
    """Return exact comparison weights and display-ordered float holdings.

    The k-slots-of-n-filled weight rule here must mirror Allocation's
    `_build_weights` (allocation.py) - the Trades surface reports what the
    simulation actually held. If the Allocation weighting rule ever changes,
    this canonicalization changes with it.
    """
    slot_counts: dict[str, int] = {}
    for value in asset_slots:
        if pd.isna(value):
            continue
        ticker = str(value)
        slot_counts[ticker] = slot_counts.get(ticker, 0) + 1

    total_filled = sum(slot_counts.values())
    if total_filled == 0:
        return None

    exact_weights = {
        ticker: Fraction(count, total_filled) for ticker, count in slot_counts.items()
    }
    canonical = tuple(sorted(exact_weights.items()))
    holdings = tuple((ticker, float(exact_weights[ticker])) for ticker in slot_counts)
    return canonical, holdings


def _build_model_trades(
    episodes: list[_HoldingEpisode],
    result: BacktestResult,
    model: Model,
) -> list[ModelTrade]:
    """Compound model and benchmark returns for each holding episode."""
    assert result.period_returns_df is not None
    benchmark = result.period_returns_df[model.benchmark_ticker.ticker]
    trades: list[ModelTrade] = []
    for number, (possession, holdings, episode_index) in enumerate(episodes, start=1):
        model_return, benchmark_return, excess_return = _episode_returns(
            result.period_returns, benchmark, episode_index
        )
        trades.append(
            ModelTrade(
                number=number,
                start_date=episode_index[0].date().replace(day=1),
                end_date=episode_index[-1].date(),
                duration=len(episode_index),
                possession=possession,
                assets=tuple(ticker for ticker, _ in holdings),
                weights=tuple(weight for _, weight in holdings),
                model_return=model_return,
                benchmark_return=benchmark_return,
                excess_return=excess_return,
            )
        )
    return trades


def _episode_returns(
    model_returns: pd.Series,
    benchmark_returns: pd.Series,
    episode_index: pd.DatetimeIndex,
) -> tuple[float, float, float]:
    """Return compounded model, benchmark, and excess returns for one episode."""
    model_return = float((1.0 + model_returns.reindex(episode_index)).prod() - 1.0)
    benchmark = benchmark_returns.reindex(episode_index)
    if benchmark.isna().any():
        return model_return, float("nan"), float("nan")
    benchmark_return = float((1.0 + benchmark).prod() - 1.0)
    return model_return, benchmark_return, model_return - benchmark_return


def _build_model_signals(
    result: BacktestResult, model: Model, as_of: date
) -> ModelSignals | None:
    labels = pd.DatetimeIndex(result.decision_data.final_possession.index)
    offset = to_offset(model.trading_frequency)
    cutoff = offset.rollforward(pd.Timestamp(as_of))
    eligible = labels[labels <= cutoff]
    if eligible.empty:
        return None
    terminal = eligible[-1]
    if _period_finished(as_of, terminal):
        return ModelSignals(
            final=_decision_signal(result, model, terminal, as_of, is_final=True),
            # "Not started" is only true of a live run: a run pinned to a past
            # end date has no later decision because it stops there.
            current=_empty_period_signal(
                model,
                terminal + offset,
                upcoming=model.open_run and as_of <= terminal.date(),
            ),
        )
    final = None
    if len(eligible) > 1:
        final = _decision_signal(result, model, eligible[-2], as_of, is_final=True)
    return ModelSignals(
        final, _decision_signal(result, model, terminal, as_of, is_final=False)
    )


def _empty_period_signal(
    model: Model, label: pd.Timestamp, *, upcoming: bool
) -> PeriodSignal:
    assert model.taa_config is not None
    return PeriodSignal(
        period_end=label.date(),
        target_end=(label + to_offset(model.trading_frequency)).date(),
        is_final=False,
        is_started=False,
        is_upcoming=upcoming,
        prices_through=None,
        prices_ahead=False,
        stance=None,
        holdings=(),
        possession_mode=model.taa_config.possession_mode,
        risk_free=model.risk_free_ticker.ticker,
        breadth_count=None,
        breadth_threshold=None,
        override_cause=None,
        screened_out=(),
        awaiting=(),
        tables=(),
    )


def _audit_text(
    frame: pd.DataFrame | None, label: pd.Timestamp, column: str
) -> str | None:
    if frame is None or column not in frame or label not in frame.index:
        return None
    value = frame.at[label, column]
    return None if pd.isna(value) else str(value)


def _period_contexts(
    result: BacktestResult,
    model: Model,
    label: pd.Timestamp,
    stance: str | None,
    holdings: _Holdings,
) -> list[SignalContextTable]:
    contexts = []
    selected = tuple(ticker for ticker, _ in holdings)
    for universe in Universe:
        frame = result.indicator_data.by_universe.get(universe.value)
        if frame is None or frame.empty or label not in frame.index:
            continue
        scores = frame.xs("lbp_score", axis=1, level="indicator").loc[label]
        contexts.append(
            _build_signal_context_table(scores, universe, model, stance or "", selected)
        )
    return contexts


def _period_score_table(
    context: SignalContextTable, winners: pd.Series
) -> PeriodSignalTable:
    possession = context.universe == Universe.POSSESSION.value
    rows = tuple(
        PeriodSignalRow(
            place,
            row.ticker,
            row.score,
            bool(winners.get(row.ticker, False)) if possession else row.is_selected,
        )
        for place, row in enumerate(context.rows, 1)
    )
    return PeriodSignalTable(context.universe, context.weighting, rows)


def _decision_signal(
    result: BacktestResult,
    model: Model,
    label: pd.Timestamp,
    as_of: date,
    *,
    is_final: bool,
) -> PeriodSignal:
    decision = result.decision_data
    start = label - to_offset(model.trading_frequency)
    calendar = result.price_data.trading_calendar
    in_period = calendar[(calendar > start) & (calendar <= label)]
    through = None if in_period.empty else in_period.max().date()
    value = decision.final_possession.at[label]
    stance = None if pd.isna(value) else str(value)
    allocation = _canonicalize_holdings(
        decision.final_assets.reindex(index=[label]).loc[label].tolist()
    )
    holdings = () if allocation is None else allocation[1]
    tables, count, threshold = _decision_tables(result, model, label, stance, holdings)
    screened = _audit_text(decision.offensive_screen, label, "screened_out")
    return replace(
        _empty_period_signal(model, label, upcoming=False),
        is_started=True,
        is_final=is_final,
        prices_through=through,
        prices_ahead=through is not None and through > as_of,
        stance=stance,
        holdings=holdings,
        breadth_count=count,
        breadth_threshold=threshold,
        override_cause=_audit_text(decision.decisions, label, "override_cause"),
        screened_out=tuple((screened or "").split()),
        awaiting=_period_awaiting(result.price_data, start, label),
        tables=tables,
    )


def _decision_tables(
    result: BacktestResult,
    model: Model,
    label: pd.Timestamp,
    stance: str | None,
    holdings: _Holdings,
) -> tuple[tuple[PeriodSignalTable, ...], int | None, int | None]:
    contexts = _period_contexts(result, model, label, stance, holdings)
    winners = _period_winners(result, label)
    tables = tuple(_period_score_table(context, winners) for context in contexts)
    for context in contexts:
        if context.universe == Universe.POSSESSION.value:
            return tables, context.breadth_count, context.breadth_threshold
    return tables, None, None


def _period_winners(result: BacktestResult, label: pd.Timestamp) -> pd.Series:
    frame = result.signal_data.possession_winners
    if frame is None or label not in frame.index:
        return pd.Series(dtype=bool)
    return frame.loc[label]


def _period_awaiting(
    prices: PriceData, start: pd.Timestamp, end: pd.Timestamp
) -> tuple[str, ...]:
    return tuple(
        gap.ticker
        for gap in prices.coverage_gaps
        if gap.gap_type == "partial" and start.date() < gap.window_end <= end.date()
    )


def _build_current_model_signal(
    result: BacktestResult, model: Model
) -> CurrentModelSignal | None:
    """Build the current signal from terminal DecisionData, with score context."""
    final_possession = result.decision_data.final_possession
    if final_possession.empty:
        return None
    stance_value = final_possession.iloc[-1]
    if pd.isna(stance_value):
        return None

    allocation = _canonicalize_holdings(
        result.decision_data.final_assets.iloc[-1].tolist()
    )
    holdings = () if allocation is None else allocation[1]
    selected_assets = tuple(ticker for ticker, _ in holdings)
    selected_weights = tuple(weight for _, weight in holdings)
    stance = str(stance_value)
    awaiting = [
        gap.ticker
        for gap in result.price_data.coverage_gaps
        if gap.gap_type == "partial"
    ]
    return CurrentModelSignal(
        signal_date=result.price_data.prices.index[-1].date(),
        stance=stance,
        selected_assets=selected_assets,
        selected_weights=selected_weights,
        context_tables=_build_signal_context_tables(
            result, model, stance, selected_assets
        ),
        awaiting=awaiting,
    )


def _build_signal_context_tables(
    result: BacktestResult,
    model: Model,
    stance: str,
    selected_assets: tuple[str, ...],
) -> list[SignalContextTable]:
    """Build terminal score context in possession/offensive/defensive order."""
    tables: list[SignalContextTable] = []
    for universe in Universe:
        frame = result.indicator_data.by_universe.get(universe.value)
        if frame is None or frame.empty:
            continue
        scores = frame.xs("lbp_score", axis=1, level="indicator").iloc[-1]
        tables.append(
            _build_signal_context_table(
                scores, universe, model, stance, selected_assets
            )
        )
    return tables


def _build_signal_context_table(
    terminal_scores: pd.Series,
    universe: Universe,
    model: Model,
    stance: str,
    selected_assets: tuple[str, ...],
) -> SignalContextTable:
    """Build one pre-sorted score context table."""
    assert model.taa_config is not None
    weighting = model.taa_config.lbp(universe).weighting
    eligible_scores = terminal_scores.dropna().sort_values(
        ascending=weighting != LBP_WEIGHTING_PERF,
        kind="stable",
    )
    selected_universe = universe.value == stance
    rows = [
        SignalScoreRow(
            ticker=str(ticker),
            score=float(score),
            is_selected=(selected_universe and ticker in selected_assets),
        )
        for ticker, score in eligible_scores.items()
    ]
    title = _signal_context_title(universe, model.taa_config.possession_mode)
    breadth_count, breadth_threshold = _breadth_context_values(
        terminal_scores, universe, model
    )
    return SignalContextTable(
        title=title,
        universe=universe.value,
        weighting=weighting,
        rows=rows,
        breadth_count=breadth_count,
        breadth_threshold=breadth_threshold,
    )


def _signal_context_title(universe: Universe, possession_mode: str) -> str:
    """Return the display title for one signal context universe."""
    if universe == Universe.POSSESSION:
        return (
            "Possession Gate"
            if possession_mode == POSSESSION_MODE_BREADTH
            else "Possession (Absolute Momentum)"
        )
    return cast(str, universe.value).capitalize() + " Selection"


def _breadth_context_values(
    terminal_scores: pd.Series,
    universe: Universe,
    model: Model,
) -> tuple[int | None, int | None]:
    """Return the exact Signal-layer BREADTH count and threshold."""
    assert model.taa_config is not None
    if (
        universe != Universe.POSSESSION
        or model.taa_config.possession_mode != POSSESSION_MODE_BREADTH
    ):
        return None, None
    ticker_configs = model.possession_tickers or model.offensive_tickers
    asset_tickers = [config.ticker for config in ticker_configs]
    breadth_count = int((terminal_scores.reindex(asset_tickers).dropna() > 0).sum())
    return breadth_count, model.taa_config.possession_breadth_threshold


def _get_periods_per_year(trading_frequency: str) -> float:
    """
    Return the number of rebalance periods per year for a given trading frequency.

    Parameters
    ----------
    trading_frequency : str
        Pandas offset alias, e.g. "ME", "W-FRI", "D".

    Returns
    -------
    float

    Raises
    ------
    ValueError
        If trading_frequency is not in the known mapping.
    """
    ppy = _PERIODS_PER_YEAR.get(trading_frequency)
    if ppy is None:
        raise ValueError(
            f"Unknown trading_frequency '{trading_frequency}' — cannot derive "
            f"periods_per_year for annualisation. "
            f"Known frequencies: {sorted(_PERIODS_PER_YEAR.keys())}"
        )
    return ppy


def _period_alias(trading_frequency: str) -> str:
    """Map a resample rule to a Period frequency, preserving weekly anchors."""
    if trading_frequency.startswith("W"):
        return trading_frequency
    aliases = {
        "ME": "M",
        "MS": "M",
        "M": "M",
        "QE": "Q",
        "Q": "Q",
        "QS": "Q",
        "D": "D",
        "B": "D",
    }
    try:
        return aliases[trading_frequency]
    except KeyError as exc:
        raise ValueError(
            f"Unknown trading_frequency '{trading_frequency}' for calendar window"
        ) from exc


def _calendar_window(
    portfolio_index: pd.DatetimeIndex, trading_frequency: str
) -> tuple[pd.Period, pd.Period]:
    """Return the CPI baseline month and last simulated period's ending month."""
    period_frequency = _period_alias(trading_frequency)
    first_period = pd.Period(portfolio_index[0], freq=period_frequency)
    last_period = pd.Period(portfolio_index[-1], freq=period_frequency)
    baseline_month = first_period.start_time.to_period("M") - 1
    window_end_month = last_period.end_time.to_period("M")
    return baseline_month, window_end_month


def _monthly_window_index(
    baseline_month: pd.Period, window_end_month: pd.Period
) -> pd.DatetimeIndex:
    """Return month-end timestamps in the half-open CPI window."""
    months = pd.period_range(baseline_month + 1, window_end_month, freq="M")
    return months.to_timestamp("M")


def _compute_monthly_inflation(
    price_data: PriceData,
    inflation_ticker: str,
    baseline_month: pd.Period,
    window_end_month: pd.Period,
) -> pd.Series:
    """
    Derive monthly inflation returns over the normalized backtest window.

    Missing inflation is nonfatal. Genuine native observation bounds mask trailing
    months that the forward-filled price matrix would otherwise make appear covered.
    """
    unavailable = pd.Series(
        np.nan,
        index=_monthly_window_index(baseline_month, window_end_month),
        name="inflation_return",
        dtype=float,
    )
    bounds = price_data.observation_bounds.get(inflation_ticker)
    if inflation_ticker not in price_data.prices.columns or bounds is None:
        return unavailable

    inflation_prices = price_data.prices[[inflation_ticker]]
    inflation_monthly = inflation_prices.resample("ME").last().ffill()
    inflation_raw = inflation_monthly.pct_change(1)[inflation_ticker]
    months_index = inflation_raw.index.to_period("M")
    in_window = (months_index > baseline_month) & (months_index <= window_end_month)
    monthly_inflation = inflation_raw.loc[in_window].reindex(unavailable.index)
    last_observation_month = bounds[1].to_period("M")
    after_coverage = monthly_inflation.index.to_period("M") > last_observation_month
    monthly_inflation.loc[after_coverage] = np.nan
    monthly_inflation.name = "inflation_return"
    return monthly_inflation


def _classify_inflation_coverage(
    monthly_inflation: pd.Series,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    baseline_month: pd.Period,
    window_end_month: pd.Period,
) -> _InflationCoverage:
    """Classify CPI coverage from native observation months and calendar bounds."""
    if inflation_bounds is None:
        return _InflationCoverage.BROKEN
    first_observation_month = inflation_bounds[0].to_period("M")
    last_observation_month = inflation_bounds[1].to_period("M")
    if baseline_month < first_observation_month:
        return _InflationCoverage.BROKEN
    months_index = monthly_inflation.index.to_period("M")
    covered = monthly_inflation[months_index <= last_observation_month]
    if covered.empty or covered.isna().any():
        return _InflationCoverage.BROKEN
    months_behind = (window_end_month - last_observation_month).n
    if months_behind <= 0:
        return _InflationCoverage.FULL
    return (
        _InflationCoverage.TRAILING_LAG
        if months_behind <= 2
        else _InflationCoverage.TRAILING_STALE
    )


def _log_inflation_coverage(
    ticker: str,
    coverage: _InflationCoverage,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    baseline_month: pd.Period,
    window_end_month: pd.Period,
) -> None:
    """Log CPI coverage once, with severity appropriate to its shape."""
    if coverage is _InflationCoverage.FULL:
        return
    if coverage is _InflationCoverage.TRAILING_LAG:
        assert inflation_bounds is not None
        months_behind = (window_end_month - inflation_bounds[1].to_period("M")).n
        logger.info(
            "Inflation data for '%s' is %d CPI %s behind the window end "
            "(within the publication-lag tolerance); real metrics use CPI "
            "through %s (window ends %s).",
            ticker,
            months_behind,
            "month" if months_behind == 1 else "months",
            inflation_bounds[1].date(),
            window_end_month,
        )
        return
    if coverage is _InflationCoverage.TRAILING_STALE:
        assert inflation_bounds is not None
        last_observation = inflation_bounds[1]
        months_behind = (window_end_month - last_observation.to_period("M")).n
        logger.warning(
            "Inflation data for '%s' is %d CPI months behind the window end; "
            "real metrics unavailable (NaN). Last observation %s, window ends %s. "
            "Refresh CPI to close the gap.",
            ticker,
            months_behind,
            last_observation.date(),
            window_end_month,
        )
        return
    bounds_text = (
        "None"
        if inflation_bounds is None
        else f"{inflation_bounds[0].date()} to {inflation_bounds[1].date()}"
    )
    logger.warning(
        "Inflation data for '%s' does not cover the backtest window "
        "(observation bounds %s, window %s to %s); real metrics unavailable "
        "(NaN). Nominal metrics remain valid.",
        ticker,
        bounds_text,
        baseline_month,
        window_end_month,
    )


def _drop_trailing_nans(series: pd.Series) -> pd.Series:
    """Remove only the maximal contiguous trailing run of NaN values."""
    last_valid = series.last_valid_index()
    if last_valid is None:
        return series.iloc[:0]
    return series.loc[:last_valid]


def _compute_annual_inflation(
    monthly_inflation: pd.Series,
    coverage: _InflationCoverage = _InflationCoverage.BROKEN,
) -> dict[int, float]:
    """Compound monthly CPI by year without skipping non-trailing gaps."""
    series = monthly_inflation
    if coverage in (_InflationCoverage.FULL, _InflationCoverage.TRAILING_LAG):
        series = _drop_trailing_nans(series)
    annual = series.resample("YE").apply(
        lambda values: (
            float("nan") if values.isna().any() else float((1.0 + values).prod() - 1.0)
        )
    )
    return {int(timestamp.year): float(value) for timestamp, value in annual.items()}


def _compute_cagr(period_returns: pd.Series, periods_per_year: float) -> float:
    """
    Compound Annual Growth Rate — PV-matching formulation.

    PV computes CAGR as the annualised geometric mean of period returns:
        geometric_mean_period = prod(1 + r_i)^(1/N) - 1
        cagr = (1 + geometric_mean_period)^periods_per_year - 1

    This is equivalent to the geometric mean annual return and matches
    PortfolioVisualizer exactly. A date-ratio approach (elapsed days / 365.25)
    does not match PV because PV does not anchor to calendar dates for CAGR.

    For N < 1, returns 0.0.

    Parameters
    ----------
    period_returns : pd.Series
        Portfolio period returns (no NaN).
    periods_per_year : float
        Annualisation factor from _get_periods_per_year().

    Returns
    -------
    float
    """
    n = len(period_returns)
    if n < 1:
        return 0.0
    gm_period = float(np.prod(1 + period_returns.values) ** (1.0 / n) - 1)
    return float((1.0 + gm_period) ** periods_per_year - 1.0)


def _compute_real_metrics(
    period_returns: pd.Series,
    monthly_inflation: pd.Series | None,
    coverage: _InflationCoverage,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    periods_per_year: float,
    start_balance: float,
) -> tuple[float, float]:
    """Return real CAGR and end balance when CPI is no more than two months stale."""
    nan_pair = (float("nan"), float("nan"))
    if (
        monthly_inflation is None
        or inflation_bounds is None
        or coverage not in (_InflationCoverage.FULL, _InflationCoverage.TRAILING_LAG)
    ):
        return nan_pair
    last_observation_month = inflation_bounds[1].to_period("M")
    months_index = monthly_inflation.index.to_period("M")
    covered = monthly_inflation[months_index <= last_observation_month].dropna()
    cpi_growth = float((1.0 + covered).prod())
    nominal_growth = float((1.0 + period_returns).prod())
    real_growth = nominal_growth / cpi_growth
    period_count = len(period_returns)
    real_cagr = (
        float(real_growth ** (periods_per_year / period_count) - 1.0)
        if period_count >= 1
        else 0.0
    )
    real_end_balance = float(start_balance * real_growth)
    return real_cagr, real_end_balance


def _compute_sharpe(
    period_returns: pd.Series,
    rf_returns: pd.Series,
    periods_per_year: float,
) -> float:
    """
    Annualised Sharpe ratio.

    sharpe = mean(excess) / std(excess, ddof=1) * sqrt(periods_per_year)
    where excess = period_returns - rf_returns.

    Parameters
    ----------
    period_returns : pd.Series
        Portfolio period returns.
    rf_returns : pd.Series
        Risk-free period returns, aligned to period_returns.index.
    periods_per_year : float
        Annualisation factor.

    Returns
    -------
    float
    """
    if len(period_returns) < 2:
        return 0.0
    excess = period_returns - rf_returns
    std = excess.std(ddof=1)
    if abs(std) < 1e-14:
        return 0.0
    return float((excess.mean() / std) * np.sqrt(periods_per_year))


def _compute_sortino(
    period_returns: pd.Series,
    rf_returns: pd.Series,
    periods_per_year: float,
) -> float:
    """
    Annualised Sortino ratio — PV-matching formulation.

    Uses mean(excess) / sqrt(mean(L_i^2)) * sqrt(periods_per_year)
    where L_i = min(0, period_return - rf_return).

    The denominator divides by N (all periods), not only negative periods.
    This matches PortfolioVisualizer's implementation.

    Parameters
    ----------
    period_returns : pd.Series
    rf_returns : pd.Series
    periods_per_year : float

    Returns
    -------
    float
    """
    if len(period_returns) < 2:
        return 0.0
    excess = period_returns - rf_returns
    L_i = np.minimum(0.0, excess.values)
    downside_dev = np.sqrt(np.mean(L_i**2))
    if downside_dev == 0.0:
        return 0.0
    return float((excess.mean() / downside_dev) * np.sqrt(periods_per_year))


def _compute_drawdown_series(portfolio_value: pd.Series) -> pd.Series:
    """
    Compute the drawdown series from portfolio_value.

    drawdown[t] = (portfolio_value[t] - running_max[t]) / running_max[t]

    Values are zero at new peaks and negative during drawdown periods.

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    pd.Series — date → float, values <= 0.
    """
    running_max = portfolio_value.cummax()
    return (portfolio_value - running_max) / running_max


_ROLLING_YEARS = (1, 3, 5, 7, 10, 15)


def _compute_drawdown_episodes(
    portfolio_value: pd.Series,
) -> tuple[DrawdownEpisode, ...]:
    """Find negative runs in the existing drawdown series, deepest first."""
    depths = _compute_drawdown_series(portfolio_value).to_numpy(dtype=float)
    below_high = depths < 0
    # Padding supplies both boundaries even when the last fall is still open.
    boundaries = np.flatnonzero(np.diff(below_high, prepend=False, append=False))
    runs = []
    for start, stop in boundaries.reshape(-1, 2):
        trough = start + depths[start:stop].argmin()
        runs.append((float(depths[trough]), int(start), int(trough), int(stop)))

    dates = portfolio_value.index
    episodes = []
    for rank, (depth, start, trough, stop) in enumerate(sorted(runs)[:10], 1):
        recovered = stop < len(dates)
        episodes.append(
            DrawdownEpisode(
                rank=rank,
                depth=depth,
                start=pd.Timestamp(dates[start]).date(),
                trough=pd.Timestamp(dates[trough]).date(),
                recovery=pd.Timestamp(dates[stop]).date() if recovered else None,
                length=trough - start + 1,
                recovery_periods=stop - trough if recovered else None,
                underwater=stop - start + int(recovered),
            )
        )
    return tuple(episodes)


def _compute_rolling_returns(
    period_returns: pd.Series,
) -> tuple[RollingReturnWindow, ...]:
    factors = 1 + period_returns.to_numpy(dtype=float)
    windows = []
    for years in _ROLLING_YEARS:
        periods = 12 * years
        if len(factors) < periods:
            break
        stretches = np.lib.stride_tricks.sliding_window_view(factors, periods)
        values = stretches.prod(axis=1) ** (1 / years) - 1
        series = pd.Series(values, index=period_returns.index[periods - 1 :])
        windows.append(
            RollingReturnWindow(
                years,
                float(series.mean()),
                float(series.max()),
                float(series.min()),
                series,
            )
        )
    return tuple(windows)


def _compute_up_down_markets(
    common: pd.DataFrame,
) -> tuple[UpDownMarketRow, ...] | None:
    if common.empty:
        return None
    active = common["portfolio"] - common["benchmark"]
    up = common["benchmark"] >= 0
    rows = []
    for market, returns in (("up", active[up]), ("down", active[~up]), ("all", active)):
        periods = len(returns)
        ahead = int((returns > 0).sum())
        rows.append(
            UpDownMarketRow(
                market,
                periods,
                ahead,
                ahead / periods if periods else None,
                float(returns.mean()) if periods else None,
            )
        )
    return tuple(rows)


def _attach_report_figures(
    metrics: MetricsResult,
    benchmark: MetricsResult,
    result: BacktestResult,
    bm_portfolio_value: pd.Series,
    bm_period_returns: pd.Series,
    bm_valid_returns: pd.Series,
    rf_returns: pd.Series,
    frequency: str,
) -> None:
    metrics.drawdown_episodes = _compute_drawdown_episodes(result.portfolio_value)
    benchmark.drawdown_episodes = _compute_drawdown_episodes(bm_portfolio_value)
    if frequency == "ME":
        metrics.rolling_returns = _compute_rolling_returns(result.period_returns)
        benchmark.rolling_returns = _compute_rolling_returns(bm_valid_returns)
    common = _align_benchmark_frame(
        result.period_returns, bm_period_returns, rf_returns
    )
    metrics.up_down_markets = _compute_up_down_markets(common)


def _compute_max_drawdown(portfolio_value: pd.Series) -> float:
    """
    Maximum peak-to-trough decline in portfolio_value.

    Returns a negative float, e.g. -0.35 = 35% drawdown.

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    float
    """
    return float(_compute_drawdown_series(portfolio_value).min())


def _compute_max_drawdown_start(portfolio_value: pd.Series) -> date:
    """
    Date of the peak that precedes the maximum drawdown trough.

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    date — the first period after the peak (start of the decline).
    """
    dd_series = _compute_drawdown_series(portfolio_value)
    trough_idx = dd_series.idxmin()
    # Peak is the last date with value == running max before the trough
    peak_idx = portfolio_value.loc[:trough_idx].idxmax()
    # Start of drawdown is the period after the peak
    peak_loc = portfolio_value.index.get_loc(peak_idx)
    if peak_loc + 1 < len(portfolio_value.index):
        return cast(date, pd.Timestamp(portfolio_value.index[peak_loc + 1]).date())
    return cast(date, pd.Timestamp(peak_idx).date())


def _compute_max_drawdown_end(portfolio_value: pd.Series) -> date:
    """
    Date of the maximum drawdown trough.

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    date
    """
    dd_series = _compute_drawdown_series(portfolio_value)
    return cast(date, pd.Timestamp(dd_series.idxmin()).date())


def _compute_max_drawdown_duration(portfolio_value: pd.Series) -> int:
    """
    Number of periods from the start of the maximum drawdown to recovery
    (first period where portfolio_value exceeds the prior peak), or to the
    end of the series if recovery has not occurred.

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    int
    """
    dd_series = _compute_drawdown_series(portfolio_value)
    trough_idx = dd_series.idxmin()
    peak_idx = portfolio_value.loc[:trough_idx].idxmax()
    peak_val = portfolio_value.loc[peak_idx]

    # Start of drawdown: period after the peak
    peak_loc = portfolio_value.index.get_loc(peak_idx)
    if peak_loc + 1 >= len(portfolio_value.index):
        return 0
    start_idx = portfolio_value.index[peak_loc + 1]

    # Recovery: first period after trough where value > peak
    post_trough = portfolio_value.loc[trough_idx:]
    recovery_mask = post_trough > peak_val
    if recovery_mask.any():
        recovery_idx = recovery_mask.idxmax()
    else:
        recovery_idx = portfolio_value.index[-1]

    return len(portfolio_value.loc[start_idx:recovery_idx])


def _compute_ulcer_index(portfolio_value: pd.Series) -> float:
    """
    Ulcer Index — root mean square of all drawdowns.

    UI = sqrt(mean(drawdown^2))
    where drawdown[t] = (running_max[t] - value[t]) / running_max[t]  (positive values)

    Parameters
    ----------
    portfolio_value : pd.Series

    Returns
    -------
    float
    """
    running_max = portfolio_value.cummax()
    drawdowns = (running_max - portfolio_value) / running_max
    return float(np.sqrt(np.mean(drawdowns.values**2)))


def _compute_yearly_returns(
    period_returns: pd.Series,
    trading_frequency: str,
) -> pd.Series:
    """
    Compound period_returns into annual returns.

    For frequencies coarser than daily, resample to year-end and compound.
    The resampling rule "YE" captures the full calendar year regardless of
    trading_frequency.

    Parameters
    ----------
    period_returns : pd.Series
        date → float portfolio period returns.
    trading_frequency : str
        Not used for resampling but kept for future frequency-aware logic.

    Returns
    -------
    pd.Series — year-end Timestamp → float annual compound return.
    """
    return (1 + period_returns).resample("YE").prod() - 1


def _compute_calmar(
    period_returns: pd.Series,
    periods_per_year: float,
) -> float:
    """
    Calmar Ratio — CAGR over the most recent 36 periods divided by the
    absolute max drawdown over the same window.

    If fewer than 36 periods are available, uses the full series.
    If max drawdown is zero, returns 0.0.

    Parameters
    ----------
    period_returns : pd.Series
    periods_per_year : float
        Used to annualise CAGR on the 36-period slice.

    Returns
    -------
    float
    """
    window = period_returns.iloc[-36:]
    cagr_val = _compute_cagr(window, periods_per_year)
    pv_window = (1 + window).cumprod()
    dd_val = _compute_max_drawdown(pv_window)
    if dd_val == 0.0:
        return 0.0
    return cagr_val / abs(dd_val)


def _compute_active_return(
    portfolio_returns: pd.Series,
    benchmark_returns: pd.Series,
    periods_per_year: float,
) -> float:
    """
    Active return — annualised geometric mean excess return vs benchmark.

    active_return = geo_mean_annual(portfolio) - geo_mean_annual(benchmark)

    Parameters
    ----------
    portfolio_returns : pd.Series
    benchmark_returns : pd.Series
    periods_per_year : float

    Returns
    -------
    float
    """

    def _geo_mean_annual(r: pd.Series, ppy: float) -> float:
        gm_period = float(np.prod(1 + r) ** (1.0 / len(r)) - 1)
        return float((1 + gm_period) ** ppy - 1)

    return _geo_mean_annual(portfolio_returns, periods_per_year) - _geo_mean_annual(
        benchmark_returns, periods_per_year
    )


def _compute_beta(
    portfolio_returns: pd.Series,
    benchmark_returns: pd.Series,
) -> float:
    """
    Portfolio beta relative to benchmark.

    beta = cov(portfolio, benchmark, ddof=1) / var(benchmark, ddof=1)

    Parameters
    ----------
    portfolio_returns : pd.Series
    benchmark_returns : pd.Series

    Returns
    -------
    float
    """
    if len(portfolio_returns) < 2:
        return 0.0
    bm_var = float(np.var(benchmark_returns.values, ddof=1))
    if bm_var == 0.0:
        return 0.0
    cov = float(
        np.cov(portfolio_returns.values, benchmark_returns.values, ddof=1)[0, 1]
    )
    return cov / bm_var


def _compute_alpha_treynor(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
    periods_per_year: float,
) -> tuple[float, float]:
    """
    Compute annualised alpha and Treynor ratio via OLS regression.

    Alpha = OLS intercept * periods_per_year  (arithmetic annualisation — matches PV)
    Treynor = mean(period_returns - rf_returns) / beta * periods_per_year

    Returns (alpha, treynor_ratio). Both are 0.0 for n < 2.
    """
    n = len(period_returns)
    if n < 2:
        return 0.0, 0.0
    x = benchmark_returns.values
    y = period_returns.values
    # OLS: y = slope*x + intercept
    A = np.column_stack([x, np.ones(n)])
    result = np.linalg.lstsq(A, y, rcond=None)
    slope, intercept = result[0]
    alpha = intercept * periods_per_year

    beta_val = slope
    if abs(beta_val) < 1e-14:
        treynor = 0.0
    else:
        mean_excess = float((period_returns - rf_returns).mean())
        treynor = mean_excess / beta_val * periods_per_year

    return alpha, treynor


def _compute_r_squared(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
) -> float:
    """
    OLS R-squared of portfolio returns regressed on benchmark returns.

    R^2 = 1 - SS_res / SS_tot  (equivalently, Pearson corr^2 from OLS).
    Returns 0.0 for n < 2.
    """
    n = len(period_returns)
    if n < 2:
        return 0.0
    x = benchmark_returns.values
    y = period_returns.values
    A = np.column_stack([x, np.ones(n)])
    result = np.linalg.lstsq(A, y, rcond=None)
    slope, intercept = result[0]
    y_hat = A @ np.array([slope, intercept])
    ss_res = np.sum((y - y_hat) ** 2)
    ss_tot = np.sum((y - y.mean()) ** 2)
    if ss_tot < 1e-14:
        return 0.0
    return float(1.0 - ss_res / ss_tot)


def _compute_market_correlation(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
) -> float:
    """
    Pearson correlation of portfolio returns vs benchmark returns.

    Note: PV's 'Stock Market Correlation' is computed against a broad market
    index (e.g. S&P 500) which may differ from the model benchmark. This
    function computes correlation against the model benchmark and will differ
    from PV's figure when the benchmark is not a broad market index.

    Returns 0.0 for n < 2.
    """
    n = len(period_returns)
    if n < 2:
        return 0.0
    # Guard against constant series — np.corrcoef emits RuntimeWarning on zero std.
    if abs(period_returns.std()) < 1e-14 or abs(benchmark_returns.std()) < 1e-14:
        return 0.0
    return float(np.corrcoef(period_returns.values, benchmark_returns.values)[0, 1])


def _compute_tracking_error(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    periods_per_year: float,
) -> float:
    """
    Annualised tracking error = std(active_returns, ddof=1) * sqrt(periods_per_year).

    Active returns = portfolio_returns - benchmark_returns.
    Returns 0.0 for n < 2.
    """
    n = len(period_returns)
    if n < 2:
        return 0.0
    active = period_returns - benchmark_returns
    return float(active.std(ddof=1) * np.sqrt(periods_per_year))


def _tier1_metrics(
    period_returns: pd.Series,
    n: int,
    avg_gain: float,
    avg_loss: float,
    periods_per_year: float,
) -> tuple[float, float, float, float, float]:
    """Compute Tier 1 arithmetic, volatility, downside, and gain/loss metrics."""
    arith_mean_period = float(period_returns.mean()) if n > 0 else 0.0
    arith_mean_annual = (1.0 + arith_mean_period) ** periods_per_year - 1.0
    vol_period = float(period_returns.std(ddof=1)) if n >= 2 else 0.0
    L_i = np.minimum(0.0, period_returns.values)
    dd_period = float(np.sqrt(np.mean(L_i**2))) if n > 0 else 0.0
    gl_ratio = avg_gain / avg_loss if avg_loss > 0.0 else 0.0
    return arith_mean_period, arith_mean_annual, vol_period, dd_period, gl_ratio


def _benchmark_relative_metrics(
    is_benchmark: bool,
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
    periods_per_year: float,
) -> tuple[float, float, float, float, float, float, float, float]:
    """Compute Tier 2 benchmark-relative metrics."""
    if is_benchmark:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0

    common = _align_benchmark_frame(period_returns, benchmark_returns, rf_returns)
    if common.empty:
        return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    period_returns = common["portfolio"]
    benchmark_returns = common["benchmark"]
    rf_returns = common["risk_free"]

    active_ret = _compute_active_return(
        period_returns, benchmark_returns, periods_per_year
    )
    beta_val = _compute_beta(period_returns, benchmark_returns)
    alpha_val, treynor_val = _compute_alpha_treynor(
        period_returns, benchmark_returns, rf_returns, periods_per_year
    )
    r2_val = _compute_r_squared(period_returns, benchmark_returns)
    corr_val = _compute_market_correlation(period_returns, benchmark_returns)
    te_val = _compute_tracking_error(
        period_returns, benchmark_returns, periods_per_year
    )
    ir_val = active_ret / te_val if abs(te_val) > 1e-14 else 0.0
    return (
        active_ret,
        beta_val,
        alpha_val,
        treynor_val,
        r2_val,
        corr_val,
        te_val,
        ir_val,
    )


def _align_benchmark_frame(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
) -> pd.DataFrame:
    """Inner-join portfolio, benchmark, and risk-free returns; drop NaNs."""
    return pd.concat(
        {
            "portfolio": period_returns,
            "benchmark": benchmark_returns,
            "risk_free": rf_returns,
        },
        axis=1,
        join="inner",
    ).dropna()


def _compute_active_series(
    is_benchmark: bool,
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
) -> tuple[pd.Series | None, dict[int, float] | None]:
    """Return period and calendar-year active returns on the shared frame."""
    if is_benchmark:
        return None, None

    common = _align_benchmark_frame(period_returns, benchmark_returns, rf_returns)
    if common.empty:
        return None, None

    active = common["portfolio"] - common["benchmark"]
    annual = _compute_yearly_returns(common["portfolio"], "") - _compute_yearly_returns(
        common["benchmark"], ""
    )
    # A calendar year inside the shared span with no shared periods (e.g. a
    # universe spoke held nowhere that year) resamples to an empty bin whose
    # prod() is 1.0, i.e. a spurious 0.0 active return; keep only years that
    # actually have shared periods.
    shared_counts = active.resample("YE").size()
    annual = annual[shared_counts.reindex(annual.index).fillna(0) > 0]
    return active, {
        int(timestamp.year): float(value) for timestamp, value in annual.items()
    }


def _compute_metrics(
    portfolio_value: pd.Series,
    period_returns: pd.Series,
    rf_returns: pd.Series,
    benchmark_returns: pd.Series,
    periods_per_year: float,
    start_balance: float,
    model_name: str,
    run_context: "RunContext",
    is_benchmark: bool,
    monthly_inflation: pd.Series | None = None,
    coverage: _InflationCoverage = _InflationCoverage.BROKEN,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None = None,
) -> MetricsResult:
    """
    Compute all MetricsResult fields from the provided series.

    Called twice by AnalyticsLayer.compute() — once for the strategy,
    once for the benchmark. When is_benchmark=True, active_return and
    beta are set to 0.0 (no recursive benchmark-of-benchmark).

    Parameters
    ----------
    portfolio_value : pd.Series
    period_returns : pd.Series
    rf_returns : pd.Series
    benchmark_returns : pd.Series
    periods_per_year : float
    start_balance : float
    model_name : str
    run_context : RunContext
    is_benchmark : bool
    monthly_inflation : pd.Series, optional
        Monthly inflation returns over the normalized calendar window.
    coverage : _InflationCoverage
        CPI coverage classification computed once by ``AnalyticsLayer.compute``.
    inflation_bounds : tuple[pd.Timestamp, pd.Timestamp], optional
        First and last genuine native CPI observations.

    Returns
    -------
    MetricsResult  (benchmark_metrics field left as None — caller sets it)
    """
    end_val = float(portfolio_value.iloc[-1])
    n = int(len(period_returns))

    # --- Geometric mean — computed first; cagr derives from it ---
    gm_period = (
        float(np.prod(1 + period_returns.values) ** (1.0 / n) - 1) if n > 0 else 0.0
    )
    gm_annual = (1 + gm_period) ** periods_per_year - 1

    # --- Core returns ---
    cagr = gm_annual  # PV-matching: CAGR = annualised geometric mean of period returns
    total_ret = (end_val / start_balance) - 1.0
    simple_ret = float(period_returns.sum())

    # --- Risk-adjusted ---
    sharpe = _compute_sharpe(period_returns, rf_returns, periods_per_year)
    sortino = _compute_sortino(period_returns, rf_returns, periods_per_year)
    calmar = _compute_calmar(period_returns, periods_per_year)
    ui = _compute_ulcer_index(portfolio_value)
    upi = cagr / ui if ui != 0.0 else 0.0

    # --- Volatility ---
    ann_vol = (
        float(period_returns.std(ddof=1)) * np.sqrt(periods_per_year)
        if len(period_returns) >= 2
        else 0.0
    )
    max_dd = _compute_max_drawdown(portfolio_value)

    # --- Drawdown detail ---
    dd_start = _compute_max_drawdown_start(portfolio_value)
    dd_end = _compute_max_drawdown_end(portfolio_value)
    dd_dur = _compute_max_drawdown_duration(portfolio_value)

    # --- Period statistics ---
    pos = int((period_returns > 0).sum())
    neg = int((period_returns < 0).sum())
    win = pos / n if n > 0 else 0.0
    avg_gain = float(period_returns[period_returns > 0].mean()) if pos > 0 else 0.0
    avg_loss = (
        float(period_returns[period_returns < 0].abs().mean()) if neg > 0 else 0.0
    )
    best_ret = float(period_returns.max())
    worst_ret = float(period_returns.min())
    best_date = period_returns.idxmax().date()
    worst_date = period_returns.idxmin().date()

    # --- Annual statistics ---
    yr_returns = _compute_yearly_returns(period_returns, "")
    best_yr_ret = float(yr_returns.max())
    worst_yr_ret = float(yr_returns.min())
    best_yr = int(yr_returns.idxmax().year)
    worst_yr = int(yr_returns.idxmin().year)

    # --- Tier 1 additions ---
    arith_mean_period, arith_mean_annual, vol_period, dd_period, gl_ratio = (
        _tier1_metrics(
            period_returns,
            n,
            avg_gain,
            avg_loss,
            periods_per_year,
        )
    )

    # --- Benchmark-relative (Tier 2) ---
    (
        active_ret,
        beta_val,
        alpha_val,
        treynor_val,
        r2_val,
        corr_val,
        te_val,
        ir_val,
    ) = _benchmark_relative_metrics(
        is_benchmark,
        period_returns,
        benchmark_returns,
        rf_returns,
        periods_per_year,
    )
    active_period_returns, active_annual_returns = _compute_active_series(
        is_benchmark,
        period_returns,
        benchmark_returns,
        rf_returns,
    )

    real_cagr, real_end_balance = _compute_real_metrics(
        period_returns,
        monthly_inflation,
        coverage,
        inflation_bounds,
        periods_per_year,
        start_balance,
    )

    return MetricsResult(
        model_name=model_name,
        run_context=run_context,
        cagr=cagr,
        total_return=total_ret,
        simple_return=simple_ret,
        arithmetic_mean_period=arith_mean_period,
        arithmetic_mean_annual=arith_mean_annual,
        sharpe=sharpe,
        sortino=sortino,
        calmar_ratio=calmar,
        ulcer_performance_index=upi,
        treynor_ratio=treynor_val,
        annualised_volatility=ann_vol,
        volatility_period=vol_period,
        downside_deviation_period=dd_period,
        max_drawdown=max_dd,
        gain_loss_ratio=gl_ratio,
        ulcer_index=ui,
        max_drawdown_start=dd_start,
        max_drawdown_end=dd_end,
        max_drawdown_duration=dd_dur,
        num_periods=n,
        positive_periods=pos,
        negative_periods=neg,
        win_rate=win,
        average_gain=avg_gain,
        average_loss=-avg_loss,
        best_period_return=best_ret,
        worst_period_return=worst_ret,
        best_period_date=best_date,
        worst_period_date=worst_date,
        best_year_return=best_yr_ret,
        worst_year_return=worst_yr_ret,
        best_year=best_yr,
        worst_year=worst_yr,
        geometric_mean_period=gm_period,
        geometric_mean_annual=gm_annual,
        active_return=active_ret,
        beta=beta_val,
        alpha=alpha_val,
        r_squared=r2_val,
        market_correlation=corr_val,
        tracking_error=te_val,
        information_ratio=ir_val,
        active_period_returns=active_period_returns,
        active_annual_returns=active_annual_returns,
        real_cagr=real_cagr,
        real_end_balance=real_end_balance,
        benchmark_metrics=None,  # caller sets this
    )


def _compute_universe_metrics(
    result: BacktestResult,
    rf_returns: pd.Series,
    bm_period_returns: pd.Series,
    ppy: float,
    start_balance: float,
    run_context: "RunContext",
) -> "dict[str, MetricsResult]":
    """
    Compute MetricsResult for COL_KEY_OFFENSIVE and COL_KEY_DEFENSIVE universe
    hypotheticals, if those columns exist in result.period_returns_df.

    Calls _compute_metrics() with the column's non-NaN return series and a
    recomputed portfolio value. NaN periods (Decision 7) are dropped before
    metric computation.

    Parameters
    ----------
    result : BacktestResult
    rf_returns : pd.Series
        Risk-free period returns aligned to portfolio index.
    bm_period_returns : pd.Series
        Benchmark period returns aligned to portfolio index.
    ppy : float
    start_balance : float
    run_context : RunContext

    Returns
    -------
    dict[str, MetricsResult] — keys are COL_KEY_OFFENSIVE and/or COL_KEY_DEFENSIVE.
    """
    universe_metrics: dict[str, MetricsResult] = {}

    if result.period_returns_df is None:
        return universe_metrics

    for key in (COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE):
        if key not in result.period_returns_df.columns:
            continue

        period_returns = result.period_returns_df[key].dropna()
        if period_returns.empty or len(period_returns) < 2:
            continue

        # Recompute portfolio value from non-NaN returns for consistent metrics
        portfolio_value = start_balance * (1 + period_returns).cumprod()

        # Align rf and benchmark to the non-NaN index
        rf_aligned = rf_returns.reindex(period_returns.index)
        bm_aligned = bm_period_returns.reindex(period_returns.index)

        universe_metrics[key] = _compute_metrics(
            portfolio_value=portfolio_value,
            period_returns=period_returns,
            rf_returns=rf_aligned,
            benchmark_returns=bm_aligned,
            periods_per_year=ppy,
            start_balance=start_balance,
            model_name=key,
            run_context=run_context,
            is_benchmark=False,
        )

    return universe_metrics


def _compute_asset_metrics(
    result: BacktestResult,
    rf_returns: pd.Series,
    bm_period_returns: pd.Series,
    bm_ticker: str,
    ppy: float,
    start_balance: float,
    run_context: "RunContext",
) -> "dict[str, MetricsResult]":
    """
    Compute MetricsResult for each ticker column in result.period_returns_df,
    excluding the three non-ticker keys (COL_KEY_MODEL, COL_KEY_OFFENSIVE,
    COL_KEY_DEFENSIVE).

    Keys match the DataFrame column names (bare ticker strings).

    Parameters
    ----------
    result : BacktestResult
    rf_returns : pd.Series
    bm_period_returns : pd.Series
    bm_ticker : str
        Benchmark column key. Its asset entry retains existing Tier-2 metrics
        but omits the two active-return series used by Presentation.
    ppy : float
    start_balance : float
    run_context : RunContext

    Returns
    -------
    dict[str, MetricsResult] — keys are ticker strings.
    """
    asset_metrics: dict[str, MetricsResult] = {}
    skip_keys = {COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE}

    if result.period_returns_df is None:
        return asset_metrics

    for ticker in result.period_returns_df.columns:
        if ticker in skip_keys:
            continue

        period_returns = result.period_returns_df[ticker].dropna()
        if period_returns.empty or len(period_returns) < 2:
            continue

        portfolio_value = start_balance * (1 + period_returns).cumprod()

        rf_aligned = rf_returns.reindex(period_returns.index)
        bm_aligned = bm_period_returns.reindex(period_returns.index)

        entry = _compute_metrics(
            portfolio_value=portfolio_value,
            period_returns=period_returns,
            rf_returns=rf_aligned,
            benchmark_returns=bm_aligned,
            periods_per_year=ppy,
            start_balance=start_balance,
            model_name=ticker,
            run_context=run_context,
            is_benchmark=False,
        )
        if ticker == bm_ticker:
            entry.active_period_returns = None
            entry.active_annual_returns = None
        asset_metrics[ticker] = entry

    return asset_metrics


def _compute_allocation_stats(
    result: BacktestResult,
    model: Model,
    num_periods: int,
) -> dict[str, AllocationStats]:
    """
    Compute held-period AllocationStats for every asset and universe.

    All return statistics are scoped exclusively to periods when the asset or
    universe was actually held, derived from the allocation record rather than
    from the full buy-and-hold return series.

    Asset masking
    -------------
    For each ticker, retain only periods where that ticker appears in any slot
    of allocations.chosen_assets on the same date. chosen_assets is already
    shift(1)-corrected — chosen_assets[t] is what was held during period t,
    aligning directly with period_returns_df[ticker][t].

    Universe masking
    ----------------
    For COL_KEY_OFFENSIVE, retain only periods where allocations.possession == "offensive".
    For COL_KEY_DEFENSIVE, retain only periods where allocations.possession == "defensive".
    The possession Series uses lowercase values matching the universe labels.

    Dict ordering
    -------------
    Possession tickers → offensive tickers → defensive tickers → universe keys.
    Duplicate tickers (same ticker in multiple universes) appear once at their
    first occurrence.

    Parameters
    ----------
    result : BacktestResult
    model : Model
    num_periods : int
        Total live periods — denominator for pct_of_periods.

    Returns
    -------
    dict[str, AllocationStats]
    """
    if result.period_returns_df is None:
        return {}

    stats: dict[str, AllocationStats] = {}
    safe_denom = num_periods if num_periods > 0 else 1

    chosen = result.allocations.chosen_assets  # date × slot, NaN = not held / warmup
    possession = result.allocations.possession  # date → "offensive"|"defensive"|NaN

    # --- Asset rows: possession → offensive → defensive, model order, deduplicated ---
    seen: set[str] = set()
    all_tickers = (
        model.possession_tickers + model.offensive_tickers + model.defensive_tickers
    )
    for tc in all_tickers:
        ticker = tc.ticker
        if ticker in seen:
            continue
        seen.add(ticker)

        if ticker not in result.period_returns_df.columns:
            continue

        # Boolean mask: True for dates where ticker appears in any chosen_assets slot
        held_mask = chosen.isin([ticker]).any(axis=1)
        raw_returns = result.period_returns_df[ticker]
        held_returns = raw_returns[held_mask].dropna()

        if held_returns.empty:
            continue

        stats[ticker] = _compute_single_allocation_stats(held_returns, safe_denom)

    # --- Universe rows: offensive then defensive ---
    for col_key, poss_label in (
        (COL_KEY_OFFENSIVE, "offensive"),
        (COL_KEY_DEFENSIVE, "defensive"),
    ):
        if col_key not in result.period_returns_df.columns:
            continue

        held_mask = possession == poss_label
        raw_returns = result.period_returns_df[col_key]
        held_returns = raw_returns[held_mask].dropna()

        if held_returns.empty:
            continue

        stats[col_key] = _compute_single_allocation_stats(held_returns, safe_denom)

    return stats


def _compute_single_allocation_stats(
    held_returns: pd.Series,
    safe_denom: int,
) -> AllocationStats:
    """
    Compute AllocationStats from a Series of held-period returns.

    Parameters
    ----------
    held_returns : pd.Series
        Period returns scoped to held periods only. Must be non-empty.
    safe_denom : int
        Total live periods — denominator for pct_of_periods. Caller guarantees > 0.

    Returns
    -------
    AllocationStats
    """
    n = len(held_returns)
    pos = held_returns[held_returns > 0]
    neg = held_returns[held_returns < 0]

    avg_gain = float(pos.mean()) if not pos.empty else 0.0
    avg_loss = -float(neg.abs().mean()) if not neg.empty else 0.0  # stored negative

    # Geometric mean per period: prod(1+r)^(1/n) - 1
    geo_mean = float((1 + held_returns).prod() ** (1.0 / n) - 1) if n > 0 else 0.0

    return AllocationStats(
        periods_held=n,
        pct_of_periods=n / safe_denom,
        average_gain=avg_gain,
        average_loss=avg_loss,
        geometric_mean_period=geo_mean,
    )
