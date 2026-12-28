"""
test_analytics.py — Analytics layer test suite.

Mirrors the structure of tests/simulation/test_simulation.py.

## Test classes

  TestGetPeriodsPerYear      — _get_periods_per_year lookup and error handling
  TestCAGR                   — _compute_cagr known-value and edge cases
  TestSharpe                 — _compute_sharpe known-value and ddof=1 convention
  TestSortino                — _compute_sortino PV-matching formulation
  TestMaxDrawdown            — _compute_max_drawdown, drawdown series, start/end/duration
  TestUlcerIndex             — _compute_ulcer_index known-value
  TestYearlyReturns          — _compute_yearly_returns compounding
  TestCalmar                 — _compute_calmar window and edge cases
  TestBenchmark              — benchmark value construction and parallel MetricsResult
  TestComputeMetrics         — _compute_metrics integration, is_benchmark flag
  TestEdgeCases              — single period, zero drawdown, all-negative returns,
                               zero std (Sharpe guard), zero downside deviation (Sortino guard)

## Conventions

  - Build minimal synthetic BacktestResult in helpers — do not call upstream layers.
  - np.isclose() for float comparisons, never pytest.approx on Series.
  - One class per logical group.
  - Known-value tests: construct series with exact arithmetic outcomes and assert
    against hand-computed expected values.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from tassall.analytics.analytics import (
    AnalyticsLayer,
    _align_benchmark_frame,
    _build_blend_allocation,
    _build_blend_signals,
    _calendar_window,
    _classify_inflation_coverage,
    _compute_active_series,
    _compute_activity_metrics,
    _compute_allocation_stats,
    _compute_alpha_treynor,
    _compute_annual_inflation,
    _compute_asset_metrics,
    _compute_cagr,
    _compute_calmar,
    _compute_drawdown_episodes,
    _compute_drawdown_series,
    _compute_max_drawdown,
    _compute_max_drawdown_duration,
    _compute_max_drawdown_end,
    _compute_max_drawdown_start,
    _compute_metrics,
    _compute_monthly_inflation,
    _compute_r_squared,
    _compute_real_metrics,
    _compute_rolling_returns,
    _compute_sharpe,
    _compute_single_allocation_stats,
    _compute_sortino,
    _compute_tracking_error,
    _compute_trades_report,
    _compute_ulcer_index,
    _compute_universe_metrics,
    _compute_up_down_markets,
    _compute_yearly_returns,
    _get_periods_per_year,
    _InflationCoverage,
    _log_inflation_coverage,
    _period_alias,
    _shared_prices_through,
)
from tassall.contracts import (
    AllocationSeries,
    AllocationStats,
    BacktestResult,
    CoverageGap,
    DecisionData,
    DrawdownEpisode,
    IndicatorData,
    LbpConfig,
    MetricsResult,
    Model,
    PortfolioConfig,
    PriceData,
    RunContext,
    SignalData,
    SleeveMove,
    SleeveRun,
    TaaConfig,
    TickerConfig,
    UpDownMarketRow,
)

# ===========================================================================
# Shared helpers
# ===========================================================================


def _monthly_index(n: int, start: str = "2000-01-31") -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_portfolio_value(
    returns: list[float], start: float = 10_000.0, index: pd.DatetimeIndex | None = None
) -> pd.Series:
    """Build portfolio_value from a list of period returns."""
    idx = index if index is not None else _monthly_index(len(returns))
    pv = start * pd.Series([1 + r for r in returns], index=idx).cumprod()
    pv.name = "portfolio_value"
    return pv


def _make_period_returns(
    returns: list[float], index: pd.DatetimeIndex | None = None
) -> pd.Series:
    idx = index if index is not None else _monthly_index(len(returns))
    s = pd.Series(returns, index=idx, name="period_return")
    return s


def _flat_rf(
    n: int, rate: float = 0.001, index: pd.DatetimeIndex | None = None
) -> pd.Series:
    """Return flat risk-free series at a fixed monthly rate."""
    idx = index if index is not None else _monthly_index(n)
    return pd.Series([rate] * n, index=idx, name="rf_return")


def _make_price_data(
    tickers: list[str], n_daily: int = 400, start: str = "1999-01-01"
) -> PriceData:
    """
    Build a minimal PriceData with flat prices (returns = 0 except first period).
    Sufficient for rf/benchmark price extraction in AnalyticsLayer.compute() tests.
    """
    daily_idx = pd.date_range(start=start, periods=n_daily, freq="B")
    # Grow prices slightly so period returns are non-zero
    prices_dict = {}
    for ticker in tickers:
        prices_dict[ticker] = [100.0 * (1.001**i) for i in range(n_daily)]
    prices_df = pd.DataFrame(prices_dict, index=daily_idx)
    returns_df = prices_df.pct_change().fillna(0.0)
    avail_df = pd.DataFrame(True, index=daily_idx, columns=tickers)
    return PriceData(
        prices=prices_df,
        returns=returns_df,
        availability=avail_df,
        date_range=(daily_idx[0].date(), daily_idx[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


def _make_cpi_price_data(
    index: pd.DatetimeIndex,
    values: list[float],
    bounds: tuple[pd.Timestamp, pd.Timestamp] | None = None,
) -> PriceData:
    """Build minimal CPI PriceData with explicit native observation bounds."""
    prices = pd.DataFrame({"CPIAUCSL": values}, index=index)
    observation_bounds = {"CPIAUCSL": bounds or (index[0], index[-1])}
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(index[0].date(), index[-1].date()),
        tickers=["CPIAUCSL"],
        source_frequencies={"CPIAUCSL": "ME"},
        observation_bounds=observation_bounds,
    )


def _make_model(
    key: str = "TEST",
    trading_frequency: str = "ME",
    start_balance: float = 10_000.0,
    start_date: date = date(2000, 1, 1),
    end_date: date = date(2001, 12, 31),
    rf_ticker: str = "CASH",
    rf_source: str = "PV",
    bm_ticker: str = "VFINX",
    bm_source: str = "YF",
) -> Model:
    from tassall.contracts import LbpConfig, TaaConfig

    lbp_cfg = LbpConfig(lengths=[12], units=["M"], weights=[100])
    return Model(
        key=key,
        description="test",
        strategy="XDM",
        trading_frequency=trading_frequency,
        start_balance=start_balance,
        start_date=start_date,
        end_date=end_date,
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="AGG", source="YF")],
        risk_free_ticker=TickerConfig(ticker=rf_ticker, source=rf_source),
        benchmark_ticker=TickerConfig(ticker=bm_ticker, source=bm_source),
        taa_config=TaaConfig(default_lbp=lbp_cfg),
    )


def _make_run_context(run_id: str = "TEST_Results") -> RunContext:
    from datetime import datetime

    return RunContext(run_id=run_id, timestamp=datetime(2026, 4, 20, 12, 0, 0))


def _make_stub_backtest_result(
    portfolio_value: pd.Series,
    period_returns: pd.Series,
    price_data: PriceData | None = None,
    bm_ticker: str = "VFINX",
    trading_frequency: str = "ME",
) -> BacktestResult:
    """
    Build a minimal BacktestResult sufficient for analytics tests.
    Includes period_returns_df and portfolio_values_df so that
    AnalyticsLayer.compute() can read benchmark data from them.
    """
    from tassall.contracts import COL_KEY_DEFENSIVE, COL_KEY_MODEL, COL_KEY_OFFENSIVE

    idx = portfolio_value.index
    if price_data is None:
        price_data = _make_price_data(["CASH", "VFINX"], n_daily=400)

    alloc = AllocationSeries(
        weights=pd.DataFrame({"SPY": [1.0] * len(idx)}, index=idx),
        possession=pd.Series(["offensive"] * len(idx), index=idx),
        chosen_assets=pd.DataFrame({"final_asset_1": ["SPY"] * len(idx)}, index=idx),
        chosen_universe_assets={},
        signal_period=pd.Series(idx, index=idx),
    )
    signal = SignalData(
        by_universe={
            "possession": pd.DataFrame(index=idx),
            "offensive": pd.DataFrame(index=idx),
            "defensive": pd.DataFrame(index=idx),
        },
        trading_frequency="ME",
    )
    decision = DecisionData(
        decisions=pd.DataFrame(index=idx),
        final_assets=pd.DataFrame(index=idx),
        universe_assets={},
        final_possession=pd.Series(["offensive"] * len(idx), index=idx),
        trading_frequency="ME",
    )

    # Build benchmark series from price_data
    if bm_ticker in price_data.prices.columns:
        bm_period = price_data.prices[[bm_ticker]].resample(trading_frequency).last()
        bm_raw = bm_period.pct_change(1)[bm_ticker]
        bm_aligned = bm_raw.reindex(idx, method="ffill").fillna(0.0)
        bm_value = 10_000.0 * (1 + bm_aligned).cumprod()
    else:
        bm_aligned = pd.Series([0.001] * len(idx), index=idx, dtype=float)
        bm_value = 10_000.0 * (1 + bm_aligned).cumprod()

    # Synthetic offensive/defensive returns for universe metrics tests
    off_rets = pd.Series([0.01] * len(idx), index=idx, dtype=float)
    def_rets = pd.Series([0.005] * len(idx), index=idx, dtype=float)

    period_returns_df = pd.DataFrame(
        {
            COL_KEY_MODEL: period_returns.values,
            COL_KEY_OFFENSIVE: off_rets.values,
            COL_KEY_DEFENSIVE: def_rets.values,
            bm_ticker: bm_aligned.values,
        },
        index=idx,
    )

    portfolio_values_df = pd.DataFrame(
        {
            COL_KEY_MODEL: portfolio_value.values,
            COL_KEY_OFFENSIVE: (10_000.0 * (1 + off_rets).cumprod()).values,
            COL_KEY_DEFENSIVE: (10_000.0 * (1 + def_rets).cumprod()).values,
            bm_ticker: bm_value.values,
        },
        index=idx,
    )

    rf_period_returns = (
        price_data.prices[["CASH"]]
        .resample(trading_frequency)
        .last()
        .pct_change()["CASH"]
        .reindex(idx, method="ffill")
    )

    return BacktestResult(
        portfolio_value=portfolio_value,
        period_returns=period_returns,
        rf_period_returns=rf_period_returns,
        allocations=alloc,
        price_data=price_data,
        indicator_data=IndicatorData(
            by_universe={}, trading_frequency=trading_frequency
        ),
        signal_data=signal,
        decision_data=decision,
        period_returns_df=period_returns_df,
        portfolio_values_df=portfolio_values_df,
    )


# ===========================================================================
# TDM Golden Constants — PV-verified (Jan 1998 – Feb 2026, n=338 periods)
#
# _TDM_PERIOD_RETURNS  : strategy monthly returns extracted from sim_period_returns
# _TDM_RF_RETURNS      : PV:CASHX monthly returns aligned to same index
# _TDM_BM_RETURNS      : YF:VFINX monthly returns aligned to same index
#                        (first period filled from prior price; matches Simulation layer)
#
# All PV golden values were taken directly from a PortfolioVisualizer
# backtest export of 2026-03-19. The export itself is not kept in the repo.
# Do not edit these constants — they are the immutable verification baseline.
# ===========================================================================


def _trades_score_frame(
    index: pd.DatetimeIndex, scores: dict[str, float]
) -> pd.DataFrame:
    columns = pd.MultiIndex.from_product(
        [list(scores), ["lbp_score"]], names=["ticker", "indicator"]
    )
    return pd.DataFrame(
        [[scores[ticker] for ticker in scores]] * len(index),
        index=index,
        columns=columns,
    )


def _make_trades_model(
    end_date: date,
    *,
    num_assets: int = 1,
    num_defensive_assets: int = 1,
    trade_execution: str = "signal_close",
    open_run: bool = False,
    possession_mode: str = "ABSOLUTE",
    possession_tickers: list[str] | None = None,
    offensive_tickers: list[str] | None = None,
    threshold: int = 1,
) -> Model:
    lbp = LbpConfig(lengths=[12], units=["M"], weights=[100], weighting="PERF")
    return Model(
        key="TRADES",
        description="trades test",
        strategy="XDM",
        start_date=date(2021, 1, 1),
        end_date=end_date,
        num_assets=num_assets,
        num_defensive_assets=num_defensive_assets,
        trade_execution=trade_execution,
        open_run=open_run,
        offensive_tickers=[
            TickerConfig(ticker=ticker, source="YF")
            for ticker in (offensive_tickers or ["SPY", "VEU"])
        ],
        defensive_tickers=[TickerConfig(ticker="BND", source="YF")],
        possession_tickers=[
            TickerConfig(ticker=ticker, source="YF")
            for ticker in (possession_tickers or [])
        ],
        risk_free_ticker=TickerConfig(ticker="TBIL", source="YF"),
        benchmark_ticker=TickerConfig(ticker="BM", source="YF"),
        taa_config=TaaConfig(
            possession_mode=possession_mode,
            possession_breadth_threshold=threshold,
            default_lbp=lbp,
        ),
    )


def _make_trades_result(
    live_index: pd.DatetimeIndex,
    possessions: list[object],
    assets: list[object],
    model_returns: list[float],
    benchmark_returns: list[float],
    *,
    last_close: str,
    decision_stance: object = "offensive",
    decision_asset: object = "SPY",
    additional_asset_slots: dict[str, list[object]] | None = None,
    decision_assets: list[object] | None = None,
    possession_scores: dict[str, float] | None = None,
    offensive_scores: dict[str, float] | None = None,
    defensive_scores: dict[str, float] | None = None,
) -> BacktestResult:
    full_index = live_index.insert(0, live_index[0] - pd.offsets.MonthEnd())
    full_index = full_index.append(
        pd.DatetimeIndex([live_index[-1] + pd.offsets.MonthEnd()])
    )
    chosen_columns = {
        "final_asset_1": ["OUTSIDE", *assets, "OUTSIDE"],
        **{
            column: ["OUTSIDE", *values, "OUTSIDE"]
            for column, values in (additional_asset_slots or {}).items()
        },
    }
    allocation = AllocationSeries(
        weights=pd.DataFrame({"SPY": 1.0}, index=full_index),
        possession=pd.Series(
            ["offensive", *possessions, "defensive"], index=full_index
        ),
        chosen_assets=pd.DataFrame(chosen_columns, index=full_index),
        chosen_universe_assets={},
        signal_period=pd.Series(full_index, index=full_index),
    )
    score_frames = {
        "possession": _trades_score_frame(
            live_index,
            possession_scores or {"TBIL": 0.01, "SPY": 0.10, "VEU": 0.05},
        ),
        "offensive": _trades_score_frame(
            live_index, offensive_scores or {"SPY": 0.10, "VEU": 0.05}
        ),
        "defensive": _trades_score_frame(live_index, defensive_scores or {"BND": 0.02}),
    }
    selected_slots = decision_assets or [decision_asset]
    decision = DecisionData(
        decisions=pd.DataFrame(index=live_index),
        final_assets=pd.DataFrame(
            {
                f"final_asset_{slot}": [value] * len(live_index)
                for slot, value in enumerate(selected_slots, start=1)
            },
            index=live_index,
        ),
        universe_assets={},
        final_possession=pd.Series(
            [decision_stance] * len(live_index), index=live_index
        ),
        trading_frequency="ME",
    )
    last_close_timestamp = pd.Timestamp(last_close)
    price_index = pd.date_range(end=last_close_timestamp, periods=10, freq="B")
    prices = pd.DataFrame(
        {
            ticker: np.linspace(100.0, 101.0, len(price_index))
            for ticker in ["SPY", "VEU", "BND", "TBIL", "BM"]
        },
        index=price_index,
    )
    price_data = PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(price_index[0].date(), price_index[-1].date()),
        tickers=list(prices.columns),
        source_frequencies={ticker: "D" for ticker in prices},
    )
    returns = pd.Series(model_returns, index=live_index, name="period_return")
    return BacktestResult(
        portfolio_value=10_000.0 * (1.0 + returns).cumprod(),
        period_returns=returns,
        rf_period_returns=pd.Series(0.0, index=live_index),
        allocations=allocation,
        price_data=price_data,
        indicator_data=IndicatorData(by_universe=score_frames, trading_frequency="ME"),
        signal_data=SignalData(by_universe={}, trading_frequency="ME"),
        decision_data=decision,
        period_returns_df=pd.DataFrame(
            {"model": model_returns, "BM": benchmark_returns}, index=live_index
        ),
    )


def _signal_result(index, **kwargs):
    n = len(index)
    return _make_trades_result(
        index,
        ["offensive"] * n,
        ["SPY"] * n,
        [0.01] * n,
        [0.005] * n,
        last_close="2020-03-13",
        **kwargs,
    )


def test_decision_labels_and_trade_clock_through_analytics():
    from tests.indicators.test_lbp import (
        IndicatorLayer,
        _make_metric_neutrality_case,
        _run_pipeline_from_indicators,
    )

    prices, model = _make_metric_neutrality_case("signal_close")
    model = replace(model, end_date=date(2020, 12, 31), open_run=True)
    result, _, _ = _run_pipeline_from_indicators(
        prices, model, IndicatorLayer().compute(prices, model)
    )
    as_of = datetime(2020, 3, 15)
    report = (
        AnalyticsLayer()
        .compute(result, model, RunContext("march", as_of))
        .trades_report
    )
    assert result.decision_data.final_possession.index[-1] == pd.Timestamp("2020-04-30")
    assert (
        report.trades[-1].is_partial
        and report.trades[-1].as_of == prices.prices.index[-1].date()
    )
    final, current = report.signals.final, report.signals.current
    assert final.is_final and final.period_end == date(2020, 2, 29)
    assert final.prices_through <= final.period_end <= as_of.date()
    assert current.is_started and not current.is_final
    assert current.period_end == final.target_end == date(2020, 3, 31)
    assert current.prices_ahead and current.prices_through == current.period_end
    assert current.target_end == date(2020, 4, 30)
    assert _compute_trades_report(result, model, as_of=date(2018, 1, 1)).signals is None
    assert not _compute_trades_report(result, model).trades[-1].is_partial


@pytest.mark.parametrize(
    "daily_universe, terminal",
    [("possession_lbp", date(2020, 4, 30)), ("offensive_lbp", date(2020, 5, 31))],
)
def test_mixed_lookbacks_and_stale_calendar(daily_universe, terminal):
    from tests.indicators.test_lbp import (
        IndicatorLayer,
        _make_metric_neutrality_case,
        _run_pipeline_from_indicators,
    )

    prices, model = _make_metric_neutrality_case("signal_close")
    as_of = date(2020, 5, 31)
    outer = prices.prices.index.append(pd.DatetimeIndex([as_of]))
    availability = prices.availability.reindex(outer, fill_value=False)
    availability.loc[outer[-1], "CPI"] = True
    values = prices.prices.reindex(outer).ffill()
    prices = replace(
        prices,
        prices=values,
        availability=availability,
        returns=values.pct_change(),
        date_range=(outer[0].date(), as_of),
    )
    daily = LbpConfig([1], ["D"], [100], "PERF")
    model = replace(
        model,
        end_date=as_of,
        open_run=True,
        taa_config=replace(model.taa_config, **{daily_universe: daily}),
    )
    result, _, _ = _run_pipeline_from_indicators(
        prices, model, IndicatorLayer().compute(prices, model)
    )
    signals = _compute_trades_report(result, model).signals
    assert signals.final.period_end == terminal
    assert signals.current.is_upcoming == (terminal == as_of)
    assert not signals.current.is_started
    if daily_universe == "possession_lbp":
        assert signals.final.prices_through == date(2020, 4, 17)
        assert signals.current.period_end == as_of
    else:
        assert signals.final.stance is None and signals.final.prices_through is None
        assert "offensive" not in [t.universe for t in signals.final.tables]


@pytest.mark.parametrize(
    "as_of,partial,upcoming",
    [
        (date(2020, 3, 30), True, False),
        (date(2020, 3, 31), False, True),
        (date(2020, 4, 1), False, False),
    ],
)
def test_signal_calendar_boundaries(as_of, partial, upcoming):
    index = pd.DatetimeIndex(["2020-03-31"])
    result = _signal_result(index)
    # PriceData defaults to the price index during construction.
    result.price_data.trading_calendar = pd.DatetimeIndex([])
    model = replace(_make_trades_model(as_of), open_run=True)
    report = _compute_trades_report(result, model)
    assert report.trades[-1].is_partial == partial
    assert report.signals.current.is_upcoming == upcoming
    # A run pinned to a past end date never calls its next period upcoming.
    pinned = _compute_trades_report(result, replace(model, open_run=False)).signals
    assert not pinned.current.is_upcoming
    assert replace(pinned.current, is_upcoming=upcoming) == report.signals.current
    assert pinned.final == report.signals.final
    assert report.signals.current.prices_through is None
    assert report.signals.current.is_started == partial
    assert (report.signals.final is None) == partial
    if not partial:
        assert not report.signals.current.tables
        assert report.signals.final.period_end <= as_of
    next_close = _compute_trades_report(
        result, replace(model, trade_execution="next_close")
    )
    assert next_close.trades[-1].is_partial
    assert next_close.signals == report.signals


def test_signal_facts_use_only_their_own_month():

    index = pd.date_range("2020-02-29", periods=2, freq="ME")
    feb, march = index
    as_of = date(2020, 3, 15)
    result = _signal_result(index, decision_assets=["SPY", "SPY", "VEU"])
    model = _make_trades_model(as_of, num_assets=3)
    decision = result.decision_data
    decision.decisions["override_cause"] = [
        "no_eligible_offensive",
        "period_loss_screen",
    ]
    decision.offensive_screen = pd.DataFrame({"screened_out": ["", "B C"]}, index=index)
    result.price_data.trading_calendar = pd.DatetimeIndex(["2020-02-28", "2020-03-13"])
    # A Saturday on the outer price grid is outside the canonical calendar.
    result.price_data.prices.loc[feb] = np.nan
    anchor = date(2020, 3, 13)
    result.price_data.coverage_gaps = [
        CoverageGap("C", "partial", anchor, anchor, anchor, anchor)
    ]
    result.signal_data.possession_winners = pd.DataFrame(
        {"SPY": [True, False], "VEU": [True, False], "TBIL": [False, True]}, index=index
    )
    frames = result.indicator_data.by_universe
    frames["defensive"] = frames["defensive"].drop(index=feb)
    frames["possession"].loc[feb, ("SPY", "lbp_score")] = 0.75
    decision.final_possession.loc[march] = "defensive"
    report = _compute_trades_report(result, model)
    final, current = report.signals.final, report.signals.current
    assert final.holdings == (("SPY", 2 / 3), ("VEU", 1 / 3))
    assert final.prices_through == date(2020, 2, 28) <= final.period_end <= as_of
    assert not final.prices_ahead and current.prices_through == anchor
    assert final.override_cause == "no_eligible_offensive"
    assert current.override_cause == "period_loss_screen" and current.screened_out == (
        "B",
        "C",
    )
    assert not final.awaiting and current.awaiting == ("C",)
    assert [t.universe for t in final.tables] == ["possession", "offensive"]
    assert [t.universe for t in current.tables] == [
        "possession",
        "offensive",
        "defensive",
    ]
    assert (
        final.tables[0].rows[0].score == 0.75
        and current.tables[0].rows[0].score != 0.75
    )
    assert [r.ticker for r in final.tables[0].rows if r.is_marked] == ["SPY", "VEU"]
    assert [r.ticker for r in current.tables[0].rows if r.is_marked] == ["TBIL"]
    assert [r.place for r in final.tables[1].rows if r.is_marked] == [1, 2]


@pytest.mark.parametrize("threshold,stance", [(1, "offensive"), (3, "defensive")])
def test_period_breadth_and_rank_marks(threshold, stance):
    index = pd.DatetimeIndex(["2020-03-31"])
    result = _signal_result(
        index,
        decision_stance=stance,
        possession_scores={"TBIL": 0.01, "SPY": 0.1, "VEU": -0.1},
    )
    result.signal_data.possession_winners = pd.DataFrame(
        {"TBIL": [True], "SPY": [True], "VEU": [False]}, index=index
    )
    model = _make_trades_model(
        date(2020, 3, 31),
        possession_mode="BREADTH",
        possession_tickers=["TBIL", "SPY", "VEU"],
        threshold=threshold,
    )
    model.taa_config.offensive_lbp = LbpConfig([1], ["M"], [100], "RANK")
    final = _compute_trades_report(result, model).signals.final
    assert (final.breadth_count, final.breadth_threshold) == (2, threshold)
    gate, picks, _ = final.tables
    assert {r.ticker for r in gate.rows if r.is_marked} == {"TBIL", "SPY"}
    assert picks.weighting == "RANK" and [r.ticker for r in picks.rows] == [
        "VEU",
        "SPY",
    ]


def test_historical_next_close_cards_use_unclipped_decisions():
    from tests.simulation.test_simulation import (
        _make_bounded_execution_case,
        _run_bounded_execution_case,
    )

    end = date(2024, 3, 31)
    prices, model, allocation = _make_bounded_execution_case(
        signal_end="2024-03-29", requested_end=end, open_run=False
    )
    model = replace(model, taa_config=_make_trades_model(end).taa_config)
    result = _run_bounded_execution_case(prices, model, allocation)
    # Simulation's pass-through fixture uses a dummy indicator name.
    frame = result.indicator_data.by_universe["offensive"]
    result.indicator_data.by_universe["offensive"] = frame.rename(
        columns={"LBP": "lbp_score"}, level="indicator"
    )
    report = _compute_trades_report(result, model)
    assert result.period_returns.index[-1].date() == date(2024, 2, 29)
    assert report.signals.final.period_end == end
    assert report.signals.final.prices_through == date(2024, 3, 29)
    # A historical run is pinned to its end date, so April is not "upcoming".
    assert not report.signals.current.is_started
    assert not report.signals.current.is_upcoming
    assert report.signals.current.period_end == date(2024, 4, 30)


def test_empty_trades_and_missing_comparison_still_report_decision():
    index = pd.DatetimeIndex(["2020-03-31"])
    result = _signal_result(
        index,
        decision_stance="defensive",
        possession_scores={"TBIL": np.nan, "SPY": 0.1},
    )
    result.allocations.possession.loc[index] = np.nan
    report = _compute_trades_report(result, _make_trades_model(date(2020, 3, 31)))
    assert not report.trades and report.signals.final.stance == "defensive"
    assert not any(row.is_marked for row in report.signals.final.tables[0].rows)
    assert report.signals.final.override_cause is None
    result.decision_data.final_possession = result.decision_data.final_possession.iloc[
        :0
    ]
    assert (
        _compute_trades_report(result, _make_trades_model(date(2020, 3, 31))).signals
        is None
    )


class TestModelTradesReport:
    def test_live_window_segmentation_dates_and_returns(self):
        live_index = pd.date_range("2021-01-31", periods=5, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive", "offensive", "offensive", "defensive", "defensive"],
            ["SPY", "SPY", "VEU", "BND", "BND"],
            [0.10, -0.05, 0.02, 0.03, 0.01],
            [0.04, 0.01, -0.02, 0.02, 0.01],
            last_close="2021-05-28",
        )
        report = _compute_trades_report(result, _make_trades_model(date(2021, 5, 31)))

        assert [(trade.possession, trade.assets) for trade in report.trades] == [
            ("offensive", ("SPY",)),
            ("offensive", ("VEU",)),
            ("defensive", ("BND",)),
        ]
        assert [trade.weights for trade in report.trades] == [(1.0,), (1.0,), (1.0,)]
        assert [trade.duration for trade in report.trades] == [2, 1, 2]
        assert report.trades[0].start_date == date(2021, 1, 1)
        assert report.trades[0].end_date == date(2021, 2, 28)
        assert np.isclose(report.trades[0].model_return, 1.10 * 0.95 - 1.0)
        assert np.isclose(report.trades[0].benchmark_return, 1.04 * 1.01 - 1.0)
        assert report.trades[1].start_date == date(2021, 3, 1)
        assert report.trades[1].end_date == date(2021, 3, 31)
        assert report.trades[1].duration == 1
        assert np.isclose(report.trades[1].model_return, 0.02)
        assert np.isclose(report.trades[1].benchmark_return, -0.02)
        assert np.isclose(report.trades[1].excess_return, 0.04)
        assert report.trades[-1].is_open
        assert not report.trades[-1].is_partial

    def test_multi_asset_allocation_keying_and_weights(self):
        live_index = pd.date_range("2021-01-31", periods=5, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive"] * 5,
            ["SPY", "VEU", "SPY", "SPY", "SPY"],
            [0.01] * 5,
            [0.005] * 5,
            last_close="2021-05-28",
            additional_asset_slots={"final_asset_2": ["VEU", "SPY", "BND", None, None]},
            decision_assets=["SPY", "VEU"],
        )
        model = _make_trades_model(date(2021, 5, 31), num_assets=2)

        report = _compute_trades_report(result, model)

        assert [trade.assets for trade in report.trades] == [
            ("SPY", "VEU"),
            ("SPY", "BND"),
            ("SPY",),
        ]
        assert [trade.weights for trade in report.trades] == [
            (0.5, 0.5),
            (0.5, 0.5),
            (1.0,),
        ]
        assert [trade.duration for trade in report.trades] == [2, 1, 2]
        assert report.current_signal is not None
        assert report.current_signal.selected_assets == ("SPY", "VEU")
        assert report.current_signal.selected_weights == (0.5, 0.5)
        offensive = next(
            table
            for table in report.current_signal.context_tables
            if table.universe == "offensive"
        )
        assert [row.is_selected for row in offensive.rows] == [True, True]

    def test_duplicate_slots_use_canonical_per_ticker_weights(self):
        live_index = pd.date_range("2021-01-31", periods=3, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive"] * 3,
            ["SPY"] * 3,
            [0.01] * 3,
            [0.005] * 3,
            last_close="2021-03-31",
            additional_asset_slots={
                "final_asset_2": ["SPY", "SPY", None],
                "final_asset_3": ["VEU", None, None],
            },
            decision_assets=["SPY", "SPY", "VEU"],
        )
        model = _make_trades_model(date(2021, 3, 31), num_assets=3)

        report = _compute_trades_report(result, model)

        assert [trade.assets for trade in report.trades] == [
            ("SPY", "VEU"),
            ("SPY",),
        ]
        assert np.allclose(report.trades[0].weights, (2 / 3, 1 / 3))
        assert report.trades[1].weights == (1.0,)
        assert [trade.duration for trade in report.trades] == [1, 2]

    def test_sparse_slots_and_independent_gaps_break_continuity(self):
        live_index = pd.date_range("2021-01-31", periods=5, freq="ME")
        result = _make_trades_result(
            live_index,
            ["defensive", "defensive", np.nan, "defensive", "defensive"],
            [None] * 5,
            [0.01] * 5,
            [0.005] * 5,
            last_close="2021-05-28",
            additional_asset_slots={
                "final_asset_2": ["BND", None, "BND", "BND", "BND"],
                "final_asset_3": [None] * 5,
            },
            decision_stance="defensive",
            decision_assets=[None, "BND", None],
        )
        model = _make_trades_model(date(2021, 5, 31), num_defensive_assets=3)

        report = _compute_trades_report(result, model)

        assert [trade.assets for trade in report.trades] == [
            ("BND",),
            ("BND",),
        ]
        assert [trade.duration for trade in report.trades] == [1, 2]
        assert report.current_signal is not None
        assert report.current_signal.selected_assets == ("BND",)
        assert report.current_signal.selected_weights == (1.0,)

    def test_possession_flip_gap_and_configured_cash_symbol(self):
        live_index = pd.date_range("2021-01-31", periods=5, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive", "defensive", np.nan, "cash", "cash"],
            ["SPY", "SPY", np.nan, "TBIL", "TBIL"],
            [0.01] * 5,
            [0.005] * 5,
            last_close="2021-05-28",
        )
        report = _compute_trades_report(result, _make_trades_model(date(2021, 5, 31)))

        assert [(trade.possession, trade.assets) for trade in report.trades] == [
            ("offensive", ("SPY",)),
            ("defensive", ("SPY",)),
            ("cash", ("TBIL",)),
        ]
        assert [trade.duration for trade in report.trades] == [1, 1, 2]

    def test_terminal_gap_leaves_last_episode_closed_and_signal_none(self):
        # A NaN-key gap in the FINAL live period must not relabel the prior,
        # already-closed episode as the current open/partial holding. The current
        # signal is None for the same terminal NaN, so the two surfaces agree.
        live_index = pd.date_range("2021-01-31", periods=5, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive", "offensive", "offensive", "offensive", np.nan],
            ["SPY", "SPY", "SPY", "SPY", np.nan],
            [0.01] * 5,
            [0.005] * 5,
            last_close="2021-05-28",
            decision_stance=np.nan,
            decision_asset=np.nan,
        )
        report = _compute_trades_report(result, _make_trades_model(date(2021, 5, 31)))

        assert [(t.possession, t.assets) for t in report.trades] == [
            ("offensive", ("SPY",))
        ]
        assert report.trades[-1].end_date == date(2021, 4, 30)
        assert not report.trades[-1].is_open
        assert not report.trades[-1].is_partial
        assert report.trades[-1].as_of is None
        assert report.current_signal is None
        assert report.signals is not None

    def test_missing_benchmark_period_invalidates_episode_excess(self):
        live_index = pd.date_range("2021-01-31", periods=2, freq="ME")
        result = _make_trades_result(
            live_index,
            ["offensive", "offensive"],
            ["SPY", "SPY"],
            [0.01, 0.02],
            [0.005, np.nan],
            last_close="2021-02-26",
        )
        trade = _compute_trades_report(
            result, _make_trades_model(date(2021, 2, 28))
        ).trades[0]

        assert np.isclose(trade.model_return, 1.01 * 1.02 - 1.0)
        assert np.isnan(trade.benchmark_return)
        assert np.isnan(trade.excess_return)

    def test_partial_uses_model_end_date_not_last_daily_close(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        completed = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
        )
        completed_trade = _compute_trades_report(
            completed, _make_trades_model(date(2021, 5, 31))
        ).trades[0]
        assert not completed_trade.is_partial
        assert completed_trade.as_of is None

        partial = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-14",
        )
        partial_trade = _compute_trades_report(
            partial, _make_trades_model(date(2021, 5, 14))
        ).trades[0]
        assert partial_trade.is_partial
        assert partial_trade.as_of == date(2021, 5, 14)

    @pytest.mark.parametrize(
        ("trade_execution", "expected_partial"),
        [("signal_close", False), ("next_close", True)],
    )
    def test_exact_boundary_today_is_partial_only_for_next_close(
        self,
        trade_execution: str,
        expected_partial: bool,
    ):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-31",
        )
        model = _make_trades_model(
            date(2021, 5, 31),
            trade_execution=trade_execution,
            open_run=True,
        )

        trade = _compute_trades_report(result, model).trades[0]

        assert trade.is_partial is expected_partial
        assert trade.as_of == (date(2021, 5, 31) if expected_partial else None)

    @pytest.mark.parametrize(
        "end_date",
        [date(2021, 5, 14), date(2021, 12, 31)],
    )
    def test_blank_and_future_next_close_marks_are_partial(self, end_date: date):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-14",
        )
        model = _make_trades_model(
            end_date,
            trade_execution="next_close",
            open_run=True,
        )

        trade = _compute_trades_report(result, model).trades[0]

        assert trade.is_open
        assert trade.is_partial
        assert trade.as_of == date(2021, 5, 14)

    def test_dark_tail_clipped_open_run_ends_with_completed_trade(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-04-30")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-14",
        )
        model = _make_trades_model(
            date(2021, 5, 14),
            trade_execution="next_close",
            open_run=True,
        )

        trade = _compute_trades_report(result, model).trades[0]

        assert trade.is_open
        assert not trade.is_partial
        assert trade.as_of is None

    def test_current_signal_uses_decision_and_score_tables_are_context_only(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["defensive"],
            ["BND"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
            decision_stance="defensive",
            decision_asset="BND",
            possession_scores={"TBIL": 0.50, "SPY": 0.10, "VEU": np.nan},
            defensive_scores={"BND": 0.02},
        )
        signal = _compute_trades_report(
            result, _make_trades_model(date(2021, 5, 31))
        ).current_signal

        assert signal is not None
        assert signal.stance == "defensive"
        assert signal.selected_assets == ("BND",)
        assert signal.selected_weights == (1.0,)
        tables = {table.universe: table for table in signal.context_tables}
        assert set(tables) == {"possession", "offensive", "defensive"}
        assert [row.ticker for row in tables["possession"].rows] == ["TBIL", "SPY"]
        assert not any(row.is_selected for row in tables["possession"].rows)
        assert tables["defensive"].rows[0].is_selected

    def test_current_signal_carries_partial_tickers_without_changing_pick(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
            decision_stance="offensive",
            decision_assets=["SPY", "VEU"],
            offensive_scores={"SPY": 0.10, "VEU": 0.05},
        )
        result.price_data.coverage_gaps = [
            CoverageGap(
                ticker=ticker,
                gap_type="partial",
                data_start=date(2021, 1, 1),
                data_end=date(2021, 5, 27),
                window_start=date(2021, 1, 1),
                window_end=date(2021, 5, 28),
            )
            for ticker in ("VEU", "BND")
        ]

        signal = _compute_trades_report(
            result, _make_trades_model(date(2021, 5, 31))
        ).current_signal

        assert signal is not None
        assert signal.awaiting == ["VEU", "BND"]
        assert signal.selected_assets == ("SPY", "VEU")
        assert signal.selected_weights == (0.5, 0.5)
        offensive = next(
            table for table in signal.context_tables if table.universe == "offensive"
        )
        assert [row.is_selected for row in offensive.rows] == [True, True]

    def test_rank_context_sort_does_not_choose_the_display_winner(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
            decision_stance="offensive",
            decision_asset="SPY",
            offensive_scores={"SPY": 2.0, "VEU": 1.0},
        )
        model = _make_trades_model(date(2021, 5, 31))
        assert model.taa_config is not None
        assert model.taa_config.default_lbp is not None
        model.taa_config.default_lbp.weighting = "RANK"

        signal = _compute_trades_report(result, model).current_signal

        assert signal is not None
        offensive = next(
            table for table in signal.context_tables if table.universe == "offensive"
        )
        assert [row.ticker for row in offensive.rows] == ["VEU", "SPY"]
        assert [row.is_selected for row in offensive.rows] == [False, True]

    def test_non_nan_stance_with_empty_asset_keeps_current_signal(self):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
            decision_asset=np.nan,
            offensive_scores={"SPY": np.nan, "VEU": np.nan},
        )
        signal = _compute_trades_report(
            result, _make_trades_model(date(2021, 5, 31))
        ).current_signal

        assert signal is not None
        assert signal.stance == "offensive"
        assert signal.selected_assets == ()
        assert signal.selected_weights == ()
        assert not any(
            row.is_selected for table in signal.context_tables for row in table.rows
        )

    @pytest.mark.parametrize(
        ("possession_tickers", "offensive_tickers", "scores", "expected"),
        [
            ([], ["SPY", "VEU"], {"TBIL": 0.9, "SPY": 0.2, "VEU": -0.1}, 1),
            (["TBIL", "SPY"], ["SPY"], {"TBIL": 0.2, "SPY": -0.1}, 1),
        ],
    )
    def test_breadth_count_matches_signal_asset_basis(
        self,
        possession_tickers,
        offensive_tickers,
        scores,
        expected,
    ):
        live_index = pd.DatetimeIndex([pd.Timestamp("2021-05-31")])
        result = _make_trades_result(
            live_index,
            ["offensive"],
            ["SPY"],
            [0.01],
            [0.005],
            last_close="2021-05-28",
            possession_scores=scores,
        )
        model = _make_trades_model(
            date(2021, 5, 31),
            possession_mode="BREADTH",
            possession_tickers=possession_tickers,
            offensive_tickers=offensive_tickers,
        )
        signal = _compute_trades_report(result, model).current_signal

        assert signal is not None
        possession = next(
            table for table in signal.context_tables if table.universe == "possession"
        )
        assert possession.breadth_count == expected
        assert possession.breadth_threshold == 1
        assert (possession.breadth_count >= possession.breadth_threshold) == (
            signal.stance == "offensive"
        )
        offensive = next(
            table for table in signal.context_tables if table.universe == "offensive"
        )
        assert any(row.is_selected for row in offensive.rows)

    def test_compute_gate_and_nested_metrics_neutrality(self):
        index = _monthly_index(3)
        result = _make_stub_backtest_result(
            _make_portfolio_value([0.01, 0.02, 0.01], index=index),
            _make_period_returns([0.01, 0.02, 0.01], index=index),
        )
        result.indicator_data = IndicatorData(
            by_universe={
                "possession": _trades_score_frame(index, {"CASH": 0.01, "SPY": 0.10}),
                "offensive": _trades_score_frame(index, {"SPY": 0.10}),
                "defensive": _trades_score_frame(index, {"AGG": 0.02}),
            },
            trading_frequency="ME",
        )
        result.decision_data.final_assets = pd.DataFrame(
            {"final_asset_1": ["SPY"] * len(index)}, index=index
        )
        model = _make_model(end_date=date(2000, 3, 31))

        metrics = AnalyticsLayer().compute(result, model)

        assert metrics.trades_report is not None
        assert metrics.benchmark_metrics is not None
        assert metrics.benchmark_metrics.trades_report is None
        assert all(
            nested.trades_report is None
            for nested in (metrics.universe_metrics or {}).values()
        )
        assert all(
            nested.trades_report is None
            for nested in (metrics.asset_metrics or {}).values()
        )

        model.num_assets = 2
        assert AnalyticsLayer().compute(result, model).trades_report is not None
        model.num_assets = 1
        model.num_defensive_assets = 3
        assert AnalyticsLayer().compute(result, model).trades_report is not None
        model.num_defensive_assets = 1
        model.trading_frequency = "D"
        assert AnalyticsLayer().compute(result, model).trades_report is None
        model.trading_frequency = "ME"
        model.taa_config = None
        for strategy in ("ASSET", "PORTFOLIO"):
            model.strategy = strategy
            assert AnalyticsLayer().compute(result, model).trades_report is None
        model.taa_config = TaaConfig(
            default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100])
        )
        model.strategy = "XDM"
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        assert AnalyticsLayer().compute(result, model).trades_report is None


class TestActivityMetrics:
    def test_full_swaps(self):
        index = _monthly_index(3)
        weights = pd.DataFrame(
            {"SPY": [1.0, 0.0, 1.0], "AGG": [0.0, 1.0, 0.0]}, index=index
        )

        trades, annualized, average = _compute_activity_metrics(weights, index, 12.0)

        assert trades == 2
        assert np.isclose(average, 1.0)
        assert np.isclose(annualized, 12.0)

    def test_constant_and_partial_weights(self):
        index = _monthly_index(3)
        constant = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index)
        partial = pd.DataFrame(
            {"SPY": [0.75, 0.50, 0.50], "AGG": [0.25, 0.50, 0.50]},
            index=index,
        )

        assert _compute_activity_metrics(constant, index, 12.0) == (0, 0.0, 0.0)
        trades, annualized, average = _compute_activity_metrics(partial, index, 12.0)
        assert trades == 1
        assert np.isclose(average, 0.125)
        assert np.isclose(annualized, 1.5)

    def test_average_denominator_includes_zero_change_periods(self):
        index = _monthly_index(3)
        weights = pd.DataFrame(
            {"SPY": [1.0, 1.0, 0.0], "AGG": [0.0, 0.0, 1.0]}, index=index
        )

        trades, annualized, average = _compute_activity_metrics(weights, index, 12.0)

        assert trades == 1
        assert np.isclose(average, 0.5)
        assert np.isclose(annualized, 6.0)

    def test_epsilon_suppresses_only_trade_count(self):
        index = _monthly_index(2)
        delta = 5e-10
        weights = pd.DataFrame(
            {"SPY": [1.0, 1.0 - delta], "AGG": [0.0, delta]}, index=index
        )

        trades, annualized, average = _compute_activity_metrics(weights, index, 12.0)

        assert trades == 0
        assert np.isclose(average, delta)
        assert np.isclose(annualized, delta * 12.0)

    @pytest.mark.parametrize("periods", [1, 2])
    def test_first_row_is_not_a_trade(self, periods):
        index = _monthly_index(periods)
        weights = pd.DataFrame({"SPY": [1.0] * periods}, index=index)
        assert _compute_activity_metrics(weights, index, 12.0) == (0, 0.0, 0.0)

    def test_internal_nan_excludes_both_adjacent_pairs(self):
        index = _monthly_index(4)
        weights = pd.DataFrame(
            {
                "SPY": [1.0, np.nan, 0.0, 1.0],
                "AGG": [0.0, np.nan, 1.0, 0.0],
            },
            index=index,
        )

        assert _compute_activity_metrics(weights, index, 12.0) == (1, 12.0, 1.0)

    def test_scope_is_limited_to_live_index(self):
        full_index = _monthly_index(5, start="1999-12-31")
        live_index = full_index[1:4]
        weights = pd.DataFrame(
            {
                "SPY": [0.0, 1.0, 1.0, 1.0, 0.0],
                "AGG": [1.0, 0.0, 0.0, 0.0, 1.0],
            },
            index=full_index,
        )

        assert _compute_activity_metrics(weights, live_index, 12.0) == (0, 0.0, 0.0)

    @staticmethod
    def _compute_with_weights(
        weights: pd.DataFrame,
        *,
        strategy: str = "XDM",
        num_assets: int = 1,
        num_defensive_assets: int = 1,
        taa: bool = True,
        possessions: list[str] | None = None,
        assets: list[str] | None = None,
    ) -> MetricsResult:
        index = pd.DatetimeIndex(weights.index)
        returns = [0.01] * len(index)
        result = _make_stub_backtest_result(
            _make_portfolio_value(returns, index=index),
            _make_period_returns(returns, index=index),
        )
        result.allocations.weights = weights
        if possessions is not None:
            result.allocations.possession = pd.Series(possessions, index=index)
        if assets is not None:
            result.allocations.chosen_assets = pd.DataFrame(
                {"final_asset_1": assets}, index=index
            )
        model = _make_model(end_date=index[-1].date())
        model.strategy = strategy
        model.num_assets = num_assets
        model.num_defensive_assets = num_defensive_assets
        if not taa:
            model.taa_config = None
        return AnalyticsLayer().compute(result, model)

    def test_ticker_changes_define_trades_not_possession_labels(self):
        index = _monthly_index(3)
        changing = pd.DataFrame(
            {"SPY": [1.0, 0.0, 1.0], "AGG": [0.0, 1.0, 0.0]}, index=index
        )
        same_ticker = pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index)

        changed = self._compute_with_weights(
            changing,
            possessions=["offensive", "defensive", "offensive"],
            assets=["SPY", "AGG", "SPY"],
        )
        possession_flip = self._compute_with_weights(
            same_ticker,
            possessions=["offensive", "defensive", "offensive"],
            assets=["SPY", "SPY", "SPY"],
        )

        assert changed.trade_count == 2
        assert possession_flip.trade_count == 0

    def test_semantic_gate_and_nested_metrics_neutrality(self):
        index = _monthly_index(3)
        drifting = pd.DataFrame(
            {"SPY": [1.0, 0.75, 0.50], "AGG": [0.0, 0.25, 0.50]}, index=index
        )

        taa = self._compute_with_weights(drifting)
        assert taa.trade_count == 2
        assert taa.annualized_turnover is not None
        assert taa.average_turnover_per_period is not None
        nested = [taa.benchmark_metrics]
        nested.extend((taa.universe_metrics or {}).values())
        nested.extend((taa.asset_metrics or {}).values())
        assert all(
            item is not None
            and item.trade_count is None
            and item.annualized_turnover is None
            and item.average_turnover_per_period is None
            for item in nested
        )

        asset = self._compute_with_weights(
            pd.DataFrame({"SPY": [1.0, 1.0, 1.0]}, index=index),
            strategy="ASSET",
            num_assets=7,
            taa=False,
        )
        assert (asset.trade_count, asset.annualized_turnover) == (0, 0.0)

        for strategy, taa_enabled in (("XDM", True), ("PORTFOLIO", False)):
            excluded = self._compute_with_weights(
                drifting,
                strategy=strategy,
                num_assets=2,
                taa=taa_enabled,
            )
            assert excluded.trade_count is None
            assert excluded.annualized_turnover is None
            assert excluded.average_turnover_per_period is None

        defensive_multi = self._compute_with_weights(
            drifting,
            num_assets=1,
            num_defensive_assets=3,
        )
        assert defensive_multi.trade_count is None
        assert defensive_multi.annualized_turnover is None
        assert defensive_multi.average_turnover_per_period is None


_TDM_START_DATE = "1998-01-31"
_TDM_N = 338
_TDM_START_BAL = 10_000.0
_TDM_PPY = 12.0

_TDM_PERIOD_RETURNS = [
    0.01110247585211521,
    0.0719226968266169,
    0.05103693629124906,
    0.01007729185011286,
    -0.01743510267338266,
    0.04071574609785578,
    -0.01054131054131036,
    -0.1447355792302526,
    0.06411106697527602,
    0.08164128595600673,
    0.06071568244035963,
    0.05805159864706178,
    0.0420359806932864,
    -0.03124473639885483,
    0.03996470874614233,
    0.03851976450798977,
    -0.02389050858438613,
    0.05556019214177166,
    -0.03130174248994733,
    -0.004965000813934473,
    -0.0273897622970154,
    0.0373983739837398,
    0.02023006743355804,
    0.09374676818863437,
    -0.0621942697414396,
    0.02831594634873325,
    0.03476641567484418,
    -0.0540730337078652,
    -0.0267260579064591,
    0.04271548436308192,
    -0.04462326261887339,
    0.009954058192955584,
    -0.05289412781900138,
    -0.004298966739573085,
    -0.07885168913800966,
    0.01785569105691076,
    0.01760040160642573,
    0.009087301587301422,
    0.005385375494071143,
    -0.004644268774703586,
    0.007335329341317642,
    0.005249003984063805,
    0.0222808764940241,
    0.01109696376101854,
    0.008948393378773067,
    0.01861299709020359,
    -0.01337799043062193,
    -0.005779727095516662,
    0.006886699507389293,
    0.008525073746312728,
    -0.01460333006856063,
    0.01692000000000027,
    0.007994071146244952,
    0.002896551724138163,
    0.004837117472852981,
    0.01661401776900284,
    0.01528780487804893,
    -0.006119691119691129,
    0.0002439024390243905,
    0.02070519098922619,
    0.0005154142581889065,
    0.01375793036750461,
    -0.001266666666666749,
    0.008676589595375539,
    0.01823010546500492,
    -0.001348015122873414,
    -0.03337880228136869,
    0.01932525384867345,
    -0.01071457553023825,
    0.06493506493506462,
    0.0213414634146345,
    0.07802964046243321,
    0.01597744360902253,
    0.02497687326549491,
    0.004512635379061436,
    -0.03144654088050347,
    0.004638218923933346,
    0.02400738688827331,
    -0.03336339044183956,
    0.007462686567164312,
    0.02962962962962945,
    0.03237410071942448,
    0.07229965156794416,
    0.04443866774979699,
    -0.01666666666666661,
    0.04681194511702991,
    -0.02929838087895154,
    -0.02065131056393976,
    0.0008110300081105581,
    0.01296596434359754,
    0.03680000000000061,
    0.02854938271604901,
    0.04726181545386354,
    -0.0336676217765044,
    0.02668643439584861,
    0.05140462606362539,
    0.06867554309740731,
    -0.007213114754098249,
    0.03170409511228534,
    0.05121638924455829,
    -0.04445797807551755,
    -0.003824091778202643,
    0.01151631477927051,
    0.02530044275774834,
    0.002467612584824197,
    0.04000000000000004,
    0.03727810650887609,
    0.03086657391072412,
    0.00962082625919658,
    0.0005605381165918466,
    0.02801120448179262,
    0.03923705722070858,
    0.03093864708966954,
    0.006103763987792554,
    -0.01061678463094029,
    -0.007153806847215116,
    0.06381883685023171,
    0.05902273826802129,
    -0.04568296025582452,
    -0.02284406327779387,
    -0.08547008547008528,
    0.003298515667949031,
    -0.007123287671232714,
    -0.00301169590643291,
    -0.007865750736015475,
    -6.10724925522721e-05,
    5.084745763106469e-06,
    0.006997097097096727,
    -0.01103512974051901,
    -0.02534174265450873,
    0.03640824634655537,
    0.03322699696663278,
    -0.006965422396856491,
    -0.004230883813306829,
    0.01480470470470463,
    0.003568316831683127,
    0.008491386138613999,
    0.005390541871921117,
    0.01427620452310729,
    0.01014406614786001,
    0.01187864734299526,
    -0.02167832167832173,
    0.03859899928520383,
    0.01533451560609556,
    -0.05065926439972235,
    0.002192982456140413,
    0.06710430342815465,
    -0.01708817498291171,
    -0.1077885952712101,
    -0.05239456844037294,
    0.0699610156990833,
    -0.04529788281634661,
    0.08918895915850755,
    0.03788311441081316,
    0.0,
    0.06671337942497346,
    0.02357105853911268,
    0.03416280050611586,
    0.0002561765717683517,
    0.02947920078611177,
    -0.0286885245901638,
    -0.0150693188667872,
    -0.01529987760097917,
    -0.05446458543135269,
    -0.07042585447210548,
    0.1091380303321177,
    -0.00233665080051948,
    0.01017597778646562,
    0.04464594127806576,
    0.04306852938745154,
    0.03281454986598731,
    -0.006395438434273593,
    -0.06017836370686314,
    0.0003680755395685242,
    0.01369972122660279,
    0.02239333700007884,
    0.02576531295809614,
    -0.01859519686817723,
    0.005599877262963959,
    0.009022815592674815,
    0.03337783711615483,
    0.01338930303249652,
    0.03738648040247838,
    0.01908581702510204,
    0.02327475062767181,
    -0.01350553229016316,
    0.05072267999459679,
    -0.02911872468985011,
    0.03121630751546545,
    0.04586504967100979,
    0.03028433972737932,
    0.02513775057657841,
    -0.03469124207560481,
    0.04560656734569779,
    0.008237959902885006,
    0.007240919886462471,
    0.02334943639291454,
    0.02051951361025806,
    -0.01388044019244583,
    0.03981606101390756,
    -0.01412643467969332,
    0.02423210066487158,
    0.02682403433476388,
    -0.00264339739843289,
    -0.03017536468481752,
    0.05739574283231974,
    -0.01593668917008884,
    0.009490849981647509,
    0.01272595055059211,
    -0.01932916968242515,
    0.02080268964068055,
    -0.06046727048167977,
    -0.02484693439523511,
    0.0001341372912802008,
    0.00286368843069873,
    -0.01592586158086884,
    -0.04976655348047543,
    0.006601392757660252,
    0.009436136783733895,
    0.003737038791515213,
    0.01782905086523345,
    0.002499653383986944,
    0.036763566892136,
    0.00129488520344645,
    8.181478627466987e-05,
    -0.0183307527096549,
    0.03698992571486737,
    0.01962618766401425,
    0.01883138887544189,
    0.03962748265703686,
    0.001000500297168916,
    0.01018115111213036,
    0.01393744041403733,
    0.005248257526248468,
    0.03419316136772621,
    0.00638051044083543,
    0.01807342580271243,
    0.01935116676152515,
    0.007816862088218857,
    0.02011984887092511,
    0.0559210526315792,
    -0.05140186915887857,
    -0.006353497438158051,
    0.008282716731087936,
    -0.01916757940854308,
    0.006050541484577066,
    0.03709311127933401,
    0.03246254321936215,
    0.005543499282057107,
    -0.06849009625032498,
    0.02026649644937373,
    -0.09040141743925345,
    0.01006890717703346,
    -0.0006212450142450976,
    0.01936637347107628,
    0.04041137788652693,
    -0.06364605151949432,
    0.07032925223952002,
    0.01425887034376028,
    -0.01591107236268541,
    0.01858848858521323,
    0.02154999817989922,
    0.03620425471261068,
    0.03005468428110469,
    -0.0005030855916284827,
    -0.08241334183416682,
    -0.1237209238986133,
    0.01693782892416196,
    0.005355901824500409,
    0.01977698613888457,
    0.0562700964630225,
    0.07176891006551522,
    -0.03810569187662594,
    -0.02671349853381888,
    0.1093563766388557,
    0.03838945637063795,
    -0.01021350259665321,
    0.02757535125050992,
    0.04367280647930571,
    0.05322716985247999,
    0.00688673139158591,
    -0.004585769183208521,
    0.0237747075433643,
    0.03029034402935449,
    -0.04663092355633647,
    0.06993235597354586,
    -0.007050860204944942,
    0.04468582663831433,
    -0.05185740917564707,
    -0.02999640330895581,
    0.0369330272831927,
    -0.08730272596843613,
    0.005826261952191158,
    -0.01501335714285712,
    0.02314010393541865,
    -0.02768478952569142,
    -0.04178214969450089,
    -0.01377019701810456,
    0.03689609199134192,
    -0.006070292887029316,
    0.03188936392405051,
    -0.02551065163934418,
    0.02563657744994763,
    0.005449813594232689,
    -0.0338325013865779,
    -0.003775773152965511,
    0.0320239631785304,
    -0.01602246448628997,
    -0.04778311625877674,
    -0.0211539919629995,
    0.08509354254677115,
    0.04532637057935607,
    0.01665681952460996,
    0.05328684145823592,
    0.0320530095060978,
    -0.04095605370068678,
    0.04945704762928727,
    0.03575740190554222,
    0.01204723628063897,
    0.02414104173203646,
    0.0212262705680315,
    -0.009157578036855796,
    0.05856565388191948,
    -0.02395626356717351,
    0.0277245597229383,
    -0.01315671548154618,
    -0.05647425189243238,
    -0.006874975860337584,
    0.04622871046228694,
    0.05074374268149873,
    -0.009467989179441028,
    0.02017251686736676,
    0.03623426758447001,
    0.02329159850337703,
    0.002503128911138797,
    0.02648032378073784,
    0.05736690053652516,
    0.05308352849336462,
]

_TDM_RF_RETURNS = [
    0.004388233351929616,
    0.0042525808277524835,
    0.004354313349426819,
    0.004218679145531645,
    0.004091588595532825,
    0.004108530285140022,
    0.004176308479549196,
    0.004176308479548085,
    0.004006897294716039,
    0.003575415651618341,
    0.0035500574694848908,
    0.0037107025910820823,
    0.0036684175862036206,
    0.0036684175862038426,
    0.00382067696265187,
    0.0036684175862036206,
    0.0037191604472117668,
    0.003803754691271477,
    0.0039053054398023868,
    0.003879913900083354,
    0.004066178204820581,
    0.003981495475672059,
    0.004176308479548307,
    0.004328876354345201,
    0.0043458340647324345,
    0.004651268838846256,
    0.004727685608657994,
    0.004812620405891588,
    0.004761656081377019,
    0.004608825121850346,
    0.004804125633725453,
    0.005076100914258808,
    0.005161153601104029,
    0.0050931091486861035,
    0.005212199034683618,
    0.005076100914259474,
    0.004821115465329706,
    0.004083118179485812,
    0.003973028773905263,
    0.003524701850143863,
    0.003237517134249135,
    0.0029759585286466272,
    0.002992825047193781,
    0.0029000732322588263,
    0.0027652227241221627,
    0.0019660386929647444,
    0.0016806332728718232,
    0.0014626013321452636,
    0.0014290748019423205,
    0.001445837505840819,
    0.0014709836662412101,
    0.001470983666240322,
    0.0014542192786848318,
    0.0014290748019420985,
    0.001395552760833585,
    0.0014039328503159254,
    0.0013871729518544207,
    0.0012866371173410052,
    0.0011861416444802764,
    0.0010020046783638659,
    0.0010020046783634218,
    0.0009685397811509677,
    0.0009852716703593334,
    0.0009350793586029305,
    0.0009267149520091333,
    0.0009099869775608393,
    0.0007427687129437643,
    0.000784562803047173,
    0.000801282394121472,
    0.0007762034264777729,
    0.0007845628030467289,
    0.0007594855111952015,
    0.0007762034264771067,
    0.0007511269724489456,
    0.0007845628030462848,
    0.0007762034264779949,
    0.000801282394121472,
    0.0008848971124870708,
    0.0010940562267383047,
    0.0011861416444807205,
    0.0013117672909559452,
    0.0014039328503157034,
    0.0015632078678533556,
    0.0018316897458587889,
    0.0018232953289185616,
    0.0020752502953604868,
    0.0022769968782820893,
    0.0022854065122608347,
    0.0023779311183282914,
    0.0024536584868690703,
    0.0025630828763387736,
    0.0027989285517047158,
    0.0028832129516165317,
    0.002908503797770079,
    0.003262843740266197,
    0.003237517134249579,
    0.003347284234865855,
    0.0036684175862033985,
    0.0037868335609272386,
    0.0037952939834777766,
    0.003905305439802831,
    0.003981495475671393,
    0.004091588595533491,
    0.0041763084795487515,
    0.004133944963585767,
    0.004006897294715817,
    0.00415936221527935,
    0.004117001558733957,
    0.004108530285140466,
    0.004193255887821046,
    0.004210204440232346,
    0.004117001558733957,
    0.004023833269033883,
    0.0038629876340177116,
    0.003930699548670091,
    0.004049239373280056,
    0.003279729565173639,
    0.0031193601108645552,
    0.0032206341509375402,
    0.002579921638881988,
    0.002756796975267539,
    0.001605139191444227,
    0.0015128995468072226,
    0.0011359090348106449,
    0.00117776884273324,
    0.001546437304353443,
    0.0015632078678533556,
    0.0013787934233624455,
    0.0014123132203167632,
    0.0007511269724487235,
    0.000366935785815814,
    8.333472224952843e-06,
    9.168347581733904e-05,
    0.00020008003735205726,
    0.00021676060304764988,
    0.0001750612750213154,
    0.000116693896301312,
    0.00011669389630153404,
    0.00015838349075325553,
    0.00015004501575610618,
    0.0001250312591174474,
    0.000116693896301312,
    4.1670139226734904e-05,
    5.000500058316426e-05,
    5.0005000583386305e-05,
    6.667555693851135e-05,
    0.00010835681148990695,
    0.00013336889995474444,
    0.0001333688999545224,
    0.0001333688999540783,
    0.00015004501575588414,
    0.00012503125911722535,
    0.00011669389630175608,
    0.00013336889995430035,
    0.00010002000466768912,
    0.00014170681882874625,
    0.00010002000466746708,
    0.00012503125911766944,
    0.0001250312591174474,
    7.50112519694035e-05,
    3.3335555728486455e-05,
    5.000500058316426e-05,
    2.5001250072653747e-05,
    8.334722492375768e-05,
    1.6667222243915703e-05,
    1.6667222244137747e-05,
    8.333472224508753e-06,
    8.333472225841021e-06,
    1.6667222243693658e-05,
    5.0005000583386305e-05,
    6.667555693851135e-05,
    5.834013981531605e-05,
    8.334722492331359e-05,
    5.8340139815538095e-05,
    7.501125196873737e-05,
    9.168347581822722e-05,
    7.501125196895941e-05,
    8.334722492353563e-05,
    9.168347581756109e-05,
    6.667555693895544e-05,
    4.167013922651286e-05,
    5.834013981487196e-05,
    9.168347581756109e-05,
    5.8340139815538095e-05,
    4.167013922651286e-05,
    3.33355557287085e-05,
    3.3335555728042365e-05,
    3.3335555728486455e-05,
    2.500125007331988e-05,
    1.6667222243693658e-05,
    3.333555572826441e-05,
    5.000500058316426e-05,
    5.834013981531605e-05,
    1.6667222243915703e-05,
    4.167013922651286e-05,
    4.167013922651286e-05,
    2.500125007331988e-05,
    3.3335555728042365e-05,
    3.33355557287085e-05,
    2.500125007287579e-05,
    2.5001250073097836e-05,
    1.6667222243471613e-05,
    8.333472225174887e-06,
    1.6667222244137747e-05,
    3.3335555728486455e-05,
    1.6667222243693658e-05,
    1.6667222244359792e-05,
    2.5001250072653747e-05,
    8.333472225174887e-06,
    8.333472224508753e-06,
    8.333472224952843e-06,
    6.667555693851135e-05,
    6.667555693895544e-05,
    8.333472224508753e-06,
    6.667555693895544e-05,
    0.0001834005843248665,
    0.0001333688999540783,
    0.0002668089774420235,
    0.00027515134711864064,
    0.00017506127502109337,
    0.0001834005843253106,
    0.0002834939951092963,
    0.0002167606030472058,
    0.0002251013031857596,
    0.0002751513471193068,
    0.00023344228154043023,
    0.00028349399510951834,
    0.00040032029896552856,
    0.0004170142268182797,
    0.0004337092690294142,
    0.00044205720805989834,
    0.000625782391105778,
    0.0006592014725936846,
    0.0008012823941221381,
    0.0008430862605384171,
    0.0008765343831564909,
    0.0008263638758225778,
    0.0008681719333130111,
    0.0009434440447975145,
    0.0010438420939717918,
    0.001144280436341738,
    0.0012028880882679616,
    0.001362035207769896,
    0.0014206938708527517,
    0.0015380524438102228,
    0.0015799795546795892,
    0.0015799795546795892,
    0.0016638548433203226,
    0.001730975307547622,
    0.0017981137660851854,
    0.0019156493927363627,
    0.0019408427757687807,
    0.0020080375209758916,
    0.0019744378952546437,
    0.0020080375209756696,
    0.0019660386929645224,
    0.001991237144769231,
    0.0019240469055348264,
    0.0017393666306275701,
    0.0017058030252072864,
    0.0016303013564349378,
    0.0015380524438102228,
    0.0012615094663281923,
    0.001303390286100603,
    0.001269885069736798,
    0.0012698850697372421,
    0.001043842093972236,
    9.168347581756109e-05,
    7.501125196873737e-05,
    0.00011669389630175608,
    0.0001333688999540783,
    7.501125196918146e-05,
    9.168347581778313e-05,
    8.334722492375768e-05,
    7.501125196873737e-05,
    6.66755569387334e-05,
    7.501125196918146e-05,
    5.000500058360835e-05,
    3.333555572826441e-05,
    2.500125007287579e-05,
    8.333472224730798e-06,
    8.333472225618976e-06,
    4.1670139226290814e-05,
    5.000500058316426e-05,
    3.3335555728930544e-05,
    3.3335555728486455e-05,
    4.167013922606877e-05,
    4.167013922695695e-05,
    5.000500058360835e-05,
    0.00020008003735183522,
    0.00030852360912181354,
    0.00042536160862072236,
    0.0006926250190750771,
    0.0009434440447979586,
    0.0013871729518546427,
    0.0019576397722982364,
    0.0024031710319987187,
    0.0026978246614646206,
    0.0034064094990391425,
    0.003583868948582536,
    0.0036092305484765053,
    0.0038460625094594025,
    0.003964562357733792,
    0.003930699548669869,
    0.004159362215278906,
    0.004422157937209903,
    0.0043458340647326565,
    0.004439121948730307,
    0.004473053410210204,
    0.00447305341020976,
    0.004481536992020141,
    0.004413676361194607,
    0.004371272777898394,
    0.004388233351929172,
    0.004413676361194829,
    0.00439671406857145,
    0.004413676361195273,
    0.004413676361195273,
    0.00438823335192895,
    0.0043288763543456454,
    0.0041847820406757386,
    0.0037952939834779986,
    0.003727618588432069,
    0.003685330733067982,
    0.003550057469485335,
    0.0035247018501445293,
    0.003524701850143863,
    0.0035331534385312224,
    0.0035247018501445293,
    0.0035669626394576603,
    0.0035585099120856167,
    0.003558509912086061,
    0.003397962179454206,
    0.003237517134249801,
    0.0031277980523536364,
    0.0031277980523540805,
    0.0029928250471942253,
    0.003001258731933909,
]

_TDM_BM_RETURNS = [
    0.011102475852115212,
    0.07192269682661712,
    0.051036936291248836,
    0.010077291850112857,
    -0.017435102673382663,
    0.040715746097855776,
    -0.010541310541310467,
    -0.1447355792302526,
    0.0641110669752758,
    0.08164128595600673,
    0.06071568244035985,
    0.05805159864706155,
    0.04203598069328662,
    -0.031244736398854944,
    0.03996470874614255,
    0.03851976450798955,
    -0.023890508584386128,
    0.05556019214177166,
    -0.031301742489947326,
    -0.0049650008139343615,
    -0.027389762297015507,
    0.06326444538169573,
    0.02023006743355782,
    0.059776163706603436,
    -0.05032143648858323,
    -0.01906318082788716,
    0.09751970059693882,
    -0.0299847903237489,
    -0.020383782572985787,
    0.024946361285420604,
    -0.014982110912343694,
    0.06189935679152492,
    -0.05289412781900127,
    -0.004298966739572974,
    -0.07885168913800977,
    0.005132093084668776,
    0.03545051698670587,
    -0.09137739736883799,
    -0.0635631411218115,
    0.07770617353133491,
    0.0064996966808215095,
    -0.024454738361376904,
    -0.009998230401698449,
    -0.06274019125927277,
    -0.0809096763118824,
    0.018950437317784452,
    0.0765379113018596,
    0.008739643314997547,
    -0.01473226933610361,
    -0.019361640946995218,
    0.03743230322546509,
    -0.06074633915918748,
    -0.007543753771876438,
    -0.07134527452344885,
    -0.07719259827001013,
    0.006525866160417726,
    -0.10874793205324729,
    0.08782885995216572,
    0.05875167949187787,
    -0.05892726048320884,
    -0.02624768946395517,
    -0.015186028853455213,
    0.009568931962937066,
    0.08253481538264995,
    0.05263779062905738,
    0.012599338990854081,
    0.01744056876249722,
    0.01932525384867345,
    -0.010714575530238246,
    0.056413043478260816,
    0.008642864492231839,
    0.05219894703715622,
    0.018213694360572408,
    0.013774631719915886,
    -0.015134765094282687,
    -0.01576771464282256,
    0.013578196737325188,
    0.01929553208595225,
    -0.033108813205578014,
    0.003826530612245138,
    0.010671089256983679,
    0.015147101660355489,
    0.040459110473457516,
    0.033934684540337656,
    -0.02454317448943044,
    0.020936639118457556,
    -0.017600418419346342,
    -0.019119404357018532,
    0.0316746321806769,
    0.001272034257118193,
    0.037064019670339565,
    -0.0091324200913242,
    0.007940566996774479,
    -0.016784452296819907,
    0.037646001796945106,
    0.00021939209296428785,
    0.026453184824225318,
    0.0026280094947441768,
    0.012306423280173284,
    0.01333445152633339,
    -0.02896631631217428,
    0.0012785346561339228,
    0.006068894777331524,
    0.023619371282922685,
    0.025634276022218794,
    0.032509752925877766,
    0.01889168765743099,
    0.013912216954341305,
    0.01493223064553173,
    -0.019692168401991728,
    0.011115987859400267,
    0.04417946954062524,
    0.034770514603616354,
    -0.016762789417713586,
    -0.030848143331888234,
    0.014983227730153148,
    0.037239494528927164,
    0.015788350757414138,
    -0.041867954911433136,
    -0.00699968487094027,
    -0.06015538290788025,
    -0.032514564635490295,
    -0.004404977225199391,
    0.048542094455852336,
    0.01292495691681017,
    -0.08438171389926719,
    -0.008317066960875974,
    0.014462986735130912,
    -0.08906071092422552,
    -0.1679240011176305,
    -0.07174837698679204,
    0.01067108717447618,
    -0.08412564688891577,
    -0.10657030223390296,
    0.0876004422853538,
    0.09558823529411731,
    0.05617698235147928,
    0.0021996016011980313,
    0.07577903682719533,
    0.03598858898398083,
    0.037167895924707484,
    -0.018676244227809224,
    0.059813865941649835,
    0.01945498889925812,
    -0.0360377909808125,
    0.030918460139436554,
    0.06013550083667063,
    0.015780191218787598,
    -0.08005117426665465,
    -0.052394568440372935,
    0.06996101569908353,
    -0.045297882816346724,
    0.08918895915850755,
    0.03788311441081316,
    0.0,
    0.06671337942497346,
    0.023571058539112455,
    0.03416280050611609,
    0.00025617657176835174,
    0.02947920078611177,
    -0.011454024817053599,
    -0.01672279252940645,
    -0.020468557336621562,
    -0.0544645854313528,
    -0.07042585447210525,
    0.10913803033211766,
    -0.0023366508005194797,
    0.010175977786465618,
    0.04464594127806576,
    0.04306852938745154,
    0.03281454986598731,
    -0.006395438434273593,
    -0.060178363706862914,
    0.04108948364660425,
    0.013699721226602568,
    0.02239333700007884,
    0.025765312958096143,
    -0.018595196868177233,
    0.005599877262963959,
    0.009022815592674815,
    0.05176219837101326,
    0.013389303032496525,
    0.037386480402478384,
    0.019085817025102036,
    0.023274750627671592,
    -0.013505532290162936,
    0.05072267999459679,
    -0.029118724689850106,
    0.031216307515465447,
    0.045865049671009794,
    0.030284339727379317,
    0.02513775057657841,
    -0.03469124207560481,
    0.04560656734569779,
    0.008237959902885006,
    0.007240919886462693,
    0.023349436392914313,
    0.020519513610258056,
    -0.013880440192445831,
    0.039816061013907555,
    -0.014126434679693323,
    0.02423210066487158,
    0.026824034334764102,
    -0.0026433973984330006,
    -0.03017536468481752,
    0.05739574283231974,
    -0.015936689170088836,
    0.009490849981647731,
    0.012725950550592113,
    -0.01932916968242515,
    0.02080268964068077,
    -0.06046727048167988,
    -0.02484693439523511,
    0.0842271649542734,
    0.00286368843069873,
    -0.01592586158086884,
    -0.04976655348047543,
    -0.001451702959240686,
    0.06775437581217436,
    0.0037370387915152126,
    0.017829050865233453,
    0.002499653383986944,
    0.036763566892136,
    0.0012948852034464498,
    8.181478627466987e-05,
    -0.018330752709654896,
    0.03698992571486737,
    0.01962618766401425,
    0.01883138887544189,
    0.03962748265703686,
    0.0010005002971689159,
    0.01018115111213036,
    0.013937440414037328,
    0.006115781829936218,
    0.02042458100558653,
    0.0029344779257183262,
    0.02059085923384041,
    0.023175818033280393,
    0.030593377038157676,
    0.011019883336634395,
    0.057126651000729334,
    -0.03694619040318847,
    -0.02555405150708956,
    0.0037324145851278523,
    0.023945733899967347,
    0.0060505414845770655,
    0.03709311127933401,
    0.03246254321936215,
    0.005543499282057107,
    -0.06849009625032498,
    0.020266496449373728,
    -0.09040141743925345,
    0.08002073971655732,
    0.03200512081933082,
    0.01936637347107628,
    0.040411377886526934,
    -0.06364605151949432,
    0.07032925223952002,
    0.014258870343760277,
    -0.015911072362685408,
    0.018588488585213225,
    0.02154999817989922,
    0.036204254712610684,
    0.030054684281104693,
    -0.0005030855916284827,
    -0.08241334183416682,
    -0.12372092389861333,
    0.12813849184725656,
    0.047558891283346894,
    0.019776986138884567,
    0.05627009646302272,
    0.07176891006551478,
    -0.03810569187662538,
    -0.026713498533818547,
    0.10935637663885545,
    0.03838945637063773,
    -0.01021350259665299,
    0.027575351250509694,
    0.04367280647930549,
    0.053227169852479994,
    0.00688673139158591,
    0.023051684229282943,
    0.023774707543364082,
    0.030290344029354932,
    -0.04663092355633702,
    0.0699323559735463,
    -0.007050860204944831,
    0.04468582663831433,
    -0.05185740917564707,
    -0.029996403308956365,
    0.03693302728319292,
    -0.0873027259684358,
    0.0017029526579155352,
    -0.08265407560034355,
    0.09209547249728178,
    -0.04090670859538814,
    -0.0922013629502213,
    0.08081235455891678,
    0.05575594888571955,
    -0.057726703665124224,
    0.0626817629951717,
    -0.02449717033769927,
    0.03657312768565246,
    0.015509192097696856,
    0.0042076829173272046,
    0.06595238912739876,
    0.03202396317853018,
    -0.016022464486289634,
    -0.047783116258777514,
    -0.021153991962999275,
    0.09119545571908128,
    0.04532637057935607,
    0.016656819524609512,
    0.05328684145823592,
    0.03205300950609802,
    -0.040956053700687,
    0.049457047629287265,
    0.03575740190554222,
    0.012047236280639417,
    0.02414104173203624,
    0.021226270568031058,
    -0.009157578036855463,
    0.05856565388191948,
    -0.023956263567173175,
    0.027724559722937858,
    -0.013156715481545733,
    -0.056474251892432936,
    -0.006874975860337473,
    0.0628086959903551,
    0.05074374268149873,
    0.022280815100665485,
    0.020172516867366763,
    0.03637333275510968,
    0.02329159850337681,
    0.0023426246893647473,
    0.0004772198959621665,
    0.014384276988321787,
    -0.007706347596836416,
]


class TestInflationCalendarWindow:
    @pytest.mark.parametrize(
        ("frequency", "labels", "expected_baseline", "expected_end"),
        [
            ("ME", ["2026-07-31", "2026-09-30"], "2026-06", "2026-09"),
            ("MS", ["2026-07-01", "2026-09-01"], "2026-06", "2026-09"),
            ("Q", ["2026-09-30"], "2026-06", "2026-09"),
            ("QS", ["2026-07-01"], "2026-06", "2026-09"),
            ("D", ["2026-07-15", "2026-09-15"], "2026-06", "2026-09"),
        ],
    )
    def test_normalizes_period_labels_to_month_space(
        self,
        frequency,
        labels,
        expected_baseline,
        expected_end,
    ):
        baseline, window_end = _calendar_window(pd.DatetimeIndex(labels), frequency)

        assert baseline == pd.Period(expected_baseline, freq="M")
        assert window_end == pd.Period(expected_end, freq="M")

    def test_q_and_qs_q3_have_exact_same_window_and_three_cpi_months(self):
        expected_window = (
            pd.Period("2026-06", freq="M"),
            pd.Period("2026-09", freq="M"),
        )
        q_window = _calendar_window(pd.DatetimeIndex(["2026-09-30"]), "Q")
        qs_window = _calendar_window(pd.DatetimeIndex(["2026-07-01"]), "QS")
        price_data = _make_cpi_price_data(
            pd.date_range("2026-06-30", "2026-09-30", freq="ME"),
            [100.0, 101.0, 102.0, 103.0],
        )

        assert q_window == expected_window
        assert qs_window == expected_window
        inflation = _compute_monthly_inflation(price_data, "CPIAUCSL", *q_window)
        assert inflation.index.to_period("M").tolist() == [
            pd.Period("2026-07", freq="M"),
            pd.Period("2026-08", freq="M"),
            pd.Period("2026-09", freq="M"),
        ]
        real_metrics = [
            _compute_real_metrics(
                pd.Series([0.0], index=index),
                inflation,
                _InflationCoverage.FULL,
                price_data.observation_bounds["CPIAUCSL"],
                4.0,
                10_000.0,
            )
            for index in (
                pd.DatetimeIndex(["2026-09-30"]),
                pd.DatetimeIndex(["2026-07-01"]),
            )
        ]
        assert real_metrics[0] == real_metrics[1]
        assert np.isfinite(real_metrics[0][0])
        assert np.isclose(real_metrics[0][1], 10_000.0 / (103.0 / 100.0))

    def test_weekly_anchor_is_preserved_at_month_boundary(self):
        assert _period_alias("W-FRI") == "W-FRI"
        baseline, window_end = _calendar_window(
            pd.DatetimeIndex(["2026-01-30"]), "W-FRI"
        )

        assert baseline == pd.Period("2025-12", freq="M")
        assert window_end == pd.Period("2026-01", freq="M")

    def test_unknown_frequency_raises(self):
        with pytest.raises(ValueError, match="Unknown trading_frequency"):
            _calendar_window(pd.DatetimeIndex(["2026-01-31"]), "NOT-A-FREQ")


class TestInflationCoverage:
    baseline = pd.Period("2026-06", freq="M")
    window_end = pd.Period("2026-09", freq="M")
    index = pd.date_range("2026-07-31", "2026-09-30", freq="ME")

    def test_absent_bounds_are_broken(self):
        inflation = pd.Series([0.01, 0.01, 0.01], index=self.index)
        assert (
            _classify_inflation_coverage(
                inflation, None, self.baseline, self.window_end
            )
            is _InflationCoverage.BROKEN
        )

    def test_leading_gap_is_broken(self):
        inflation = pd.Series([0.01, 0.01, 0.01], index=self.index)
        bounds = (pd.Timestamp("2026-07-01"), pd.Timestamp("2026-09-01"))
        assert (
            _classify_inflation_coverage(
                inflation, bounds, self.baseline, self.window_end
            )
            is _InflationCoverage.BROKEN
        )

    def test_interior_nan_is_broken(self):
        inflation = pd.Series([0.01, np.nan, 0.01], index=self.index)
        bounds = (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-09-30"))
        assert (
            _classify_inflation_coverage(
                inflation, bounds, self.baseline, self.window_end
            )
            is _InflationCoverage.BROKEN
        )

    @pytest.mark.parametrize(
        ("last_observation", "expected"),
        [
            ("2026-09-30", _InflationCoverage.FULL),
            ("2026-08-31", _InflationCoverage.TRAILING_LAG),
            ("2026-07-31", _InflationCoverage.TRAILING_LAG),
            ("2026-06-30", _InflationCoverage.TRAILING_STALE),
        ],
    )
    def test_trailing_severity_uses_cpi_months(self, last_observation, expected):
        baseline = pd.Period("2026-05", freq="M")
        index = pd.date_range("2026-06-30", "2026-09-30", freq="ME")
        last_month = pd.Timestamp(last_observation).to_period("M")
        values = [
            0.01 if month <= last_month else np.nan for month in index.to_period("M")
        ]
        inflation = pd.Series(values, index=index)
        bounds = (pd.Timestamp("2026-05-31"), pd.Timestamp(last_observation))

        assert (
            _classify_inflation_coverage(inflation, bounds, baseline, self.window_end)
            is expected
        )

    def test_month_start_native_bound_covers_same_month_return(self):
        price_data = _make_cpi_price_data(
            pd.DatetimeIndex(["2026-06-01", "2026-07-01", "2026-08-01"]),
            [100.0, 101.0, 102.0],
            (pd.Timestamp("2026-06-01"), pd.Timestamp("2026-08-01")),
        )
        window = (
            pd.Period("2026-06", freq="M"),
            pd.Period("2026-08", freq="M"),
        )
        inflation = _compute_monthly_inflation(price_data, "CPIAUCSL", *window)

        assert np.isclose(
            inflation.loc[pd.Timestamp("2026-08-31")], 102.0 / 101.0 - 1.0
        )
        assert (
            _classify_inflation_coverage(
                inflation,
                price_data.observation_bounds["CPIAUCSL"],
                *window,
            )
            is _InflationCoverage.FULL
        )

    def test_coverage_logging_severity(self, caplog):
        lag_bounds = (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-08-31"))
        with caplog.at_level(logging.INFO, logger="tassall.analytics"):
            _log_inflation_coverage(
                "CPIAUCSL",
                _InflationCoverage.TRAILING_LAG,
                lag_bounds,
                self.baseline,
                self.window_end,
            )
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.INFO
        assert "1 CPI month behind" in caplog.text

        caplog.clear()
        with caplog.at_level(logging.INFO, logger="tassall.analytics"):
            _log_inflation_coverage(
                "CPIAUCSL",
                _InflationCoverage.TRAILING_LAG,
                (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-07-31")),
                self.baseline,
                self.window_end,
            )
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.INFO
        assert "2 CPI months behind" in caplog.text

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="tassall.analytics"):
            _log_inflation_coverage(
                "CPIAUCSL",
                _InflationCoverage.TRAILING_STALE,
                (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-06-30")),
                self.baseline,
                self.window_end,
            )
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.WARNING
        assert "3 CPI months behind" in caplog.text

    def test_full_coverage_emits_no_log(self, caplog):
        with caplog.at_level(logging.INFO, logger="tassall.analytics"):
            _log_inflation_coverage(
                "CPIAUCSL",
                _InflationCoverage.FULL,
                (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-09-30")),
                self.baseline,
                self.window_end,
            )
        assert not caplog.records

    def test_broken_logging_handles_absent_bounds(self, caplog):
        with caplog.at_level(logging.WARNING, logger="tassall.analytics"):
            _log_inflation_coverage(
                "CPIAUCSL",
                _InflationCoverage.BROKEN,
                None,
                self.baseline,
                self.window_end,
            )
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.WARNING
        assert "observation bounds None" in caplog.text


class TestInflationAwareness:
    def test_inflation_returns_mask_trailing_native_coverage_gap(self):
        price_index = pd.date_range("2019-12-31", "2020-12-31", freq="ME")
        cpi_prices = pd.DataFrame(
            {"CPIAUCSL": 100.0 * (1.002 ** np.arange(len(price_index)))},
            index=price_index,
        )
        price_data = PriceData(
            prices=cpi_prices,
            returns=cpi_prices.pct_change(),
            availability=cpi_prices.notna(),
            date_range=(price_index[0].date(), price_index[-1].date()),
            tickers=["CPIAUCSL"],
            source_frequencies={"CPIAUCSL": "ME"},
            observation_bounds={"CPIAUCSL": (price_index[0], price_index[-1])},
        )
        weights_index = pd.date_range("2020-01-31", "2021-01-31", freq="ME")

        baseline_month, window_end_month = _calendar_window(weights_index, "ME")
        inflation = _compute_monthly_inflation(
            price_data,
            "CPIAUCSL",
            baseline_month,
            window_end_month,
        )

        assert inflation.loc[:"2020-12-31"].notna().all()
        assert np.isnan(inflation.loc[pd.Timestamp("2021-01-31")])

    def test_real_metrics_use_fisher_deflated_period_returns(self):
        index = pd.date_range("2020-01-31", periods=12, freq="ME")
        nominal = pd.Series(0.01, index=index)
        inflation = pd.Series(0.002, index=index)
        portfolio_value = 10_000.0 * (1.0 + nominal).cumprod()

        metrics = _compute_metrics(
            portfolio_value=portfolio_value,
            period_returns=nominal,
            rf_returns=pd.Series(0.0, index=index),
            benchmark_returns=nominal,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="REAL",
            run_context=_make_run_context("REAL_Results"),
            is_benchmark=False,
            monthly_inflation=inflation,
            coverage=_InflationCoverage.FULL,
            inflation_bounds=(index[0] - pd.offsets.MonthEnd(), index[-1]),
        )

        expected_real = (1.0 + nominal) / (1.0 + inflation) - 1.0
        assert np.isclose(
            metrics.real_cagr,
            _compute_cagr(expected_real, 12.0),
        )
        assert np.isclose(
            metrics.real_end_balance,
            10_000.0 * (1.0 + expected_real).prod(),
        )
        benchmark_metrics = _compute_metrics(
            portfolio_value=portfolio_value,
            period_returns=nominal,
            rf_returns=pd.Series(0.0, index=index),
            benchmark_returns=nominal,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="BENCHMARK",
            run_context=_make_run_context("BENCHMARK_Results"),
            is_benchmark=True,
            monthly_inflation=inflation,
            coverage=_InflationCoverage.FULL,
            inflation_bounds=(index[0] - pd.offsets.MonthEnd(), index[-1]),
        )
        assert np.isfinite(benchmark_metrics.real_cagr)
        assert np.isfinite(benchmark_metrics.real_end_balance)

    def test_real_metrics_are_nan_when_any_inflation_period_is_masked(self):
        index = pd.date_range("2020-01-31", periods=12, freq="ME")
        nominal = pd.Series(0.01, index=index)
        inflation = pd.Series(0.002, index=index)
        inflation.loc[pd.Timestamp("2020-06-30")] = np.nan

        # Classify the masked series through the real pathway: an interior gap
        # (June) with genuine bounds around it must resolve to BROKEN, which is
        # what drives the NaN real pair — not a defaulted coverage argument.
        baseline_month, window_end_month = _calendar_window(index, "ME")
        bounds = (baseline_month.to_timestamp(), window_end_month.to_timestamp())
        coverage = _classify_inflation_coverage(
            inflation, bounds, baseline_month, window_end_month
        )

        metrics = _compute_metrics(
            portfolio_value=10_000.0 * (1.0 + nominal).cumprod(),
            period_returns=nominal,
            rf_returns=pd.Series(0.0, index=index),
            benchmark_returns=nominal,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="MASKED",
            run_context=_make_run_context("MASKED_Results"),
            is_benchmark=False,
            monthly_inflation=inflation,
            coverage=coverage,
            inflation_bounds=bounds,
        )

        assert coverage is _InflationCoverage.BROKEN
        assert np.isnan(metrics.real_cagr)
        assert np.isnan(metrics.real_end_balance)

    def test_annual_inflation_mixed_year_nan_and_partial_year_finite(self):
        full_year = pd.date_range("2020-01-31", periods=12, freq="ME")
        partial_year = pd.date_range("2021-01-31", periods=3, freq="ME")
        known_year = pd.date_range("2022-01-31", periods=12, freq="ME")
        inflation = pd.Series(
            [0.01] * 12 + [0.005] * 3 + [0.002] * 12,
            index=full_year.append(partial_year).append(known_year),
        )
        inflation.loc[pd.Timestamp("2020-12-31")] = np.nan

        annual = _compute_annual_inflation(inflation)

        assert np.isnan(annual[2020])
        assert np.isclose(annual[2021], (1.005**3) - 1.0)
        assert np.isclose(annual[2022], (1.002**12) - 1.0)

    @pytest.mark.parametrize(
        ("frequency", "labels", "periods_per_year"),
        [
            ("ME", pd.date_range("2026-07-31", "2026-09-30", freq="ME"), 12.0),
            ("Q", pd.DatetimeIndex(["2026-09-30"]), 4.0),
            ("QS", pd.DatetimeIndex(["2026-07-01"]), 4.0),
            ("D", pd.date_range("2026-07-01", "2026-09-15", freq="D"), 252.0),
        ],
    )
    @pytest.mark.parametrize(
        ("last_observation", "inflation_values", "expected_cpi_growth", "message"),
        [
            ("2026-08-31", [0.01, 0.01, np.nan], 1.01**2, "1 CPI month behind"),
            ("2026-07-31", [0.01, np.nan, np.nan], 1.01, "2 CPI months behind"),
        ],
    )
    def test_tolerated_lag_is_finite_at_every_trading_frequency(
        self,
        frequency,
        labels,
        periods_per_year,
        last_observation,
        inflation_values,
        expected_cpi_growth,
        message,
        caplog,
    ):
        baseline, window_end = _calendar_window(labels, frequency)
        monthly_inflation = pd.Series(
            inflation_values,
            index=pd.date_range("2026-07-31", "2026-09-30", freq="ME"),
        )
        bounds = (pd.Timestamp("2026-06-30"), pd.Timestamp(last_observation))
        coverage = _classify_inflation_coverage(
            monthly_inflation, bounds, baseline, window_end
        )
        nominal = pd.Series(0.001, index=labels)

        real_cagr, real_balance = _compute_real_metrics(
            nominal,
            monthly_inflation,
            coverage,
            bounds,
            periods_per_year,
            10_000.0,
        )

        expected_growth = float((1.0 + nominal).prod()) / expected_cpi_growth
        assert coverage is _InflationCoverage.TRAILING_LAG
        assert np.isfinite(real_cagr)
        assert np.isclose(real_balance, 10_000.0 * expected_growth)
        with caplog.at_level(logging.INFO, logger="tassall.analytics"):
            _log_inflation_coverage("CPIAUCSL", coverage, bounds, baseline, window_end)
        assert len(caplog.records) == 1
        assert caplog.records[0].levelno == logging.INFO
        assert message in caplog.text

    @pytest.mark.parametrize(
        ("monthly_inflation", "bounds"),
        [
            (None, None),
            (
                pd.Series(
                    [0.01, np.nan],
                    index=pd.DatetimeIndex(["2026-07-31", "2026-08-31"]),
                ),
                (pd.Timestamp("2026-06-30"), pd.Timestamp("2026-08-31")),
            ),
        ],
    )
    def test_broken_or_absent_coverage_has_nan_real_metrics(
        self, monthly_inflation, bounds
    ):
        real_cagr, real_balance = _compute_real_metrics(
            pd.Series([0.01], index=pd.DatetimeIndex(["2026-08-31"])),
            monthly_inflation,
            _InflationCoverage.BROKEN,
            bounds,
            12.0,
            10_000.0,
        )

        assert np.isnan(real_cagr)
        assert np.isnan(real_balance)

    def test_stale_coverage_has_nan_real_and_nan_affected_year(self):
        index = pd.DatetimeIndex(
            ["2025-12-31", "2026-01-31", "2026-02-28", "2026-03-31"]
        )
        inflation = pd.Series([0.01, np.nan, np.nan, np.nan], index=index)
        bounds = (pd.Timestamp("2025-11-30"), pd.Timestamp("2025-12-31"))
        coverage = _classify_inflation_coverage(
            inflation,
            bounds,
            pd.Period("2025-11", freq="M"),
            pd.Period("2026-03", freq="M"),
        )

        real_cagr, real_balance = _compute_real_metrics(
            pd.Series([0.01] * 4, index=index),
            inflation,
            coverage,
            bounds,
            12.0,
            10_000.0,
        )
        annual = _compute_annual_inflation(inflation, coverage)

        assert coverage is _InflationCoverage.TRAILING_STALE
        assert np.isnan(real_cagr)
        assert np.isnan(real_balance)
        assert np.isfinite(annual[2025])
        assert np.isnan(annual[2026])

    def test_leading_gap_year_stays_nan(self):
        index = pd.date_range("2025-01-31", "2026-03-31", freq="ME")
        inflation = pd.Series(np.nan, index=index)
        inflation.loc["2026-01-31":] = 0.01
        bounds = (pd.Timestamp("2025-12-31"), pd.Timestamp("2026-03-31"))
        coverage = _classify_inflation_coverage(
            inflation,
            bounds,
            pd.Period("2024-12", freq="M"),
            pd.Period("2026-03", freq="M"),
        )
        annual = _compute_annual_inflation(inflation, coverage)

        assert coverage is _InflationCoverage.BROKEN
        assert np.isnan(annual[2025])
        assert np.isfinite(annual[2026])

    def test_interior_gap_year_stays_nan_and_other_year_is_finite(self):
        index = pd.date_range("2025-01-31", "2026-03-31", freq="ME")
        inflation = pd.Series(0.01, index=index)
        inflation.loc[pd.Timestamp("2025-06-30")] = np.nan
        bounds = (pd.Timestamp("2024-12-31"), pd.Timestamp("2026-03-31"))
        coverage = _classify_inflation_coverage(
            inflation,
            bounds,
            pd.Period("2024-12", freq="M"),
            pd.Period("2026-03", freq="M"),
        )
        annual = _compute_annual_inflation(inflation, coverage)

        assert coverage is _InflationCoverage.BROKEN
        assert np.isnan(annual[2025])
        assert np.isfinite(annual[2026])

    def test_zero_covered_trailing_year_is_absent(self):
        inflation = pd.Series(
            [0.01, np.nan],
            index=pd.DatetimeIndex(["2025-12-31", "2026-01-31"]),
        )

        annual = _compute_annual_inflation(inflation, _InflationCoverage.TRAILING_LAG)

        assert np.isclose(annual[2025], 0.01)
        assert 2026 not in annual

    @pytest.mark.parametrize(
        ("window_end", "last_observation", "covered_2025_months"),
        [
            ("2026-01-31", "2025-11-30", 11),
            ("2026-02-28", "2025-12-31", 12),
        ],
    )
    def test_two_month_trailing_tail_across_year_boundary(
        self, window_end, last_observation, covered_2025_months
    ):
        index = pd.date_range("2025-01-31", window_end, freq="ME")
        inflation = pd.Series(np.nan, index=index)
        inflation.loc[:last_observation] = 0.01

        annual = _compute_annual_inflation(inflation, _InflationCoverage.TRAILING_LAG)

        assert np.isclose(annual[2025], 1.01**covered_2025_months - 1.0)
        assert 2026 not in annual

    def test_quarterly_annual_inflation_compounds_monthly_values(self):
        inflation = pd.Series(
            0.01,
            index=pd.date_range("2026-01-31", "2026-12-31", freq="ME"),
        )

        annual = _compute_annual_inflation(inflation, _InflationCoverage.FULL)

        assert np.isclose(annual[2026], 1.01**12 - 1.0)

    @staticmethod
    def _compute_with_cpi_last_observation(
        last_observation: pd.Timestamp,
    ) -> MetricsResult:
        price_index = pd.date_range("2025-12-31", "2026-09-30", freq="ME")
        cpi_levels = 100.0 * (1.002 ** np.arange(len(price_index)))
        last_position = price_index.get_loc(last_observation)
        cpi_levels[last_position + 1 :] = cpi_levels[last_position]
        prices = pd.DataFrame(
            {
                "CASH": 100.0 * (1.001 ** np.arange(len(price_index))),
                "VFINX": 100.0 * (1.01 ** np.arange(len(price_index))),
                "CPIAUCSL": cpi_levels,
            },
            index=price_index,
        )
        price_data = PriceData(
            prices=prices,
            returns=prices.pct_change(),
            availability=prices.notna(),
            date_range=(price_index[0].date(), price_index[-1].date()),
            tickers=["CASH", "VFINX", "CPIAUCSL"],
            source_frequencies={
                "CASH": "ME",
                "VFINX": "ME",
                "CPIAUCSL": "ME",
            },
            observation_bounds={"CPIAUCSL": (price_index[0], last_observation)},
        )
        index = pd.date_range("2026-01-31", "2026-09-30", freq="ME")
        nominal = pd.Series(0.01, index=index)
        result = _make_stub_backtest_result(
            10_000.0 * (1.0 + nominal).cumprod(),
            nominal,
            price_data,
        )
        model = _make_model(start_date=date(2026, 1, 1), end_date=date(2026, 9, 30))
        return AnalyticsLayer().compute(result, model, _make_run_context())

    def test_compute_threads_lag_to_strategy_benchmark_and_annual(self, caplog):
        with caplog.at_level(logging.INFO, logger="tassall.analytics"):
            metrics = self._compute_with_cpi_last_observation(
                pd.Timestamp("2026-08-31")
            )

        assert np.isfinite(metrics.real_cagr)
        assert np.isfinite(metrics.real_end_balance)
        assert metrics.benchmark_metrics is not None
        assert np.isfinite(metrics.benchmark_metrics.real_cagr)
        assert np.isfinite(metrics.benchmark_metrics.real_end_balance)
        assert metrics.annual_inflation is not None
        assert np.isfinite(metrics.annual_inflation[2026])
        coverage_records = [
            record
            for record in caplog.records
            if "1 CPI month behind" in record.message
        ]
        assert len(coverage_records) == 1
        assert coverage_records[0].levelno == logging.INFO

    def test_compute_stale_warns_and_nan_for_strategy_and_benchmark(self, caplog):
        with caplog.at_level(logging.WARNING, logger="tassall.analytics"):
            metrics = self._compute_with_cpi_last_observation(
                pd.Timestamp("2026-06-30")
            )

        assert np.isnan(metrics.real_cagr)
        assert np.isnan(metrics.real_end_balance)
        assert metrics.benchmark_metrics is not None
        assert np.isnan(metrics.benchmark_metrics.real_cagr)
        assert np.isnan(metrics.benchmark_metrics.real_end_balance)
        assert metrics.annual_inflation is not None
        assert np.isnan(metrics.annual_inflation[2026])
        assert "3 CPI months behind" in caplog.text


# ===========================================================================
# TestPVVerification — golden-standard regression against PortfolioVisualizer
# ===========================================================================


class TestPVVerification:
    """
    Regression tests anchored to PortfolioVisualizer's verified output for TDM
    (Jan 1998 – Feb 2026, n=338 monthly periods).

    Inputs are hardcoded Python literals extracted from the Tassall debug Excel
    (TDM_debug_20260319T165027.xlsx) and verified against a PV backtest
    export of the same day. Neither file is kept in the repo.

    These tests are the immutable verification baseline. A failure here means
    a formula change has broken PV alignment — not a test problem.

    Tolerance: rtol=1e-7 for float comparisons (well inside PV's display precision).
    """

    @classmethod
    def _build_metrics(cls) -> "MetricsResult":
        """Construct MetricsResult from the TDM golden constants."""
        import pandas as pd

        idx = pd.date_range(_TDM_START_DATE, periods=_TDM_N, freq="ME")
        pr = pd.Series(_TDM_PERIOD_RETURNS, index=idx, name="period_return")
        rf = pd.Series(_TDM_RF_RETURNS, index=idx, name="rf_return")
        bm = pd.Series(_TDM_BM_RETURNS, index=idx, name="bm_return")
        pv = _TDM_START_BAL * (1 + pr).cumprod()
        pv.name = "portfolio_value"
        return _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=_TDM_PPY,
            start_balance=_TDM_START_BAL,
            model_name="TDM",
            run_context=_make_run_context("TDM_Results"),
            is_benchmark=False,
        )

    # ---- cached at class level so we only call _compute_metrics once ----
    _m: "MetricsResult | None" = None

    @classmethod
    def _get(cls) -> "MetricsResult":
        if cls._m is None:
            cls._m = cls._build_metrics()
        return cls._m

    # ---- PV Portfolio Performance section ----

    def test_cagr(self):
        assert np.isclose(self._get().cagr, 0.10239085109531176, rtol=1e-7)

    def test_annualised_volatility(self):
        assert np.isclose(
            self._get().annualised_volatility, 0.12458904441290186, rtol=1e-7
        )

    def test_best_year_return(self):
        assert np.isclose(self._get().best_year_return, 0.29865170966407995, rtol=1e-7)

    def test_worst_year_return(self):
        assert np.isclose(
            self._get().worst_year_return, -0.18274075876134188, rtol=1e-7
        )

    def test_max_drawdown(self):
        assert np.isclose(self._get().max_drawdown, -0.21068179473324863, rtol=1e-7)

    def test_sharpe(self):
        assert np.isclose(self._get().sharpe, 0.6780663490463698, rtol=1e-7)

    def test_sortino(self):
        assert np.isclose(self._get().sortino, 1.0225142011851163, rtol=1e-7)

    def test_calmar_ratio(self):
        assert np.isclose(self._get().calmar_ratio, 2.1917835220779773, rtol=1e-6)

    # ---- PV Risk and Return Metrics section ----

    def test_arithmetic_mean_period(self):
        assert np.isclose(
            self._get().arithmetic_mean_period, 0.008806203906039891, rtol=1e-7
        )

    def test_arithmetic_mean_annual(self):
        assert np.isclose(
            self._get().arithmetic_mean_annual, 0.11094595626769865, rtol=1e-7
        )

    def test_geometric_mean_period(self):
        assert np.isclose(
            self._get().geometric_mean_period, 0.008156528207446057, rtol=1e-7
        )

    def test_geometric_mean_annual(self):
        assert np.isclose(
            self._get().geometric_mean_annual, 0.10239085109531176, rtol=1e-7
        )

    def test_volatility_period(self):
        assert np.isclose(
            self._get().volatility_period, 0.035965759164933574, rtol=1e-7
        )

    def test_downside_deviation_period(self):
        assert np.isclose(
            self._get().downside_deviation_period, 0.023006427719951913, rtol=1e-7
        )

    def test_beta(self):
        assert np.isclose(self._get().beta, 0.5913172314607361, rtol=1e-6)

    def test_alpha(self):
        assert np.isclose(self._get().alpha, 0.04732189127279748, rtol=1e-6)

    def test_r_squared(self):
        assert np.isclose(self._get().r_squared, 0.5279824939049269, rtol=1e-6)

    def test_treynor_ratio(self):
        assert np.isclose(self._get().treynor_ratio, 0.14289108915387711, rtol=1e-6)

    def test_active_return(self):
        assert np.isclose(self._get().active_return, 0.011990387487010201, rtol=1e-6)

    def test_tracking_error(self):
        assert np.isclose(self._get().tracking_error, 0.10602674115801279, rtol=1e-6)

    def test_information_ratio(self):
        assert np.isclose(self._get().information_ratio, 0.11308833371706481, rtol=1e-6)

    def test_gain_loss_ratio(self):
        assert np.isclose(self._get().gain_loss_ratio, 0.9579602165595812, rtol=1e-6)

    # ---- PV Period stats ----

    def test_positive_periods(self):
        assert self._get().positive_periods == 224

    def test_num_periods(self):
        assert self._get().num_periods == 338

    def test_win_rate(self):
        assert np.isclose(self._get().win_rate, 224 / 338, rtol=1e-10)

    # ---- PV Drawdowns table (worst-10, rank 1 row) ----
    # PV: Start=Jan 2022, End(trough)=Oct 2023, Underwater Period=2y6m (30
    # months, Jan 2022 → Jun 2024 recovery inclusive), Drawdown=-21.07%.

    def test_max_drawdown_start(self):
        assert self._get().max_drawdown_start == date(2022, 1, 31)

    def test_max_drawdown_end(self):
        assert self._get().max_drawdown_end == date(2023, 10, 31)

    def test_max_drawdown_duration(self):
        assert self._get().max_drawdown_duration == 30

    # ---- Frozen regression pins — NOT PV-verified ----
    # PV's output carries no Ulcer/UPI figures (confirmed 2026-07-18), so
    # these are self-derived from the golden inputs via the current
    # implementation and frozen. They guard against formula drift only.

    def test_ulcer_index_pin(self):
        assert np.isclose(self._get().ulcer_index, 0.08014029758850641, rtol=1e-10)

    def test_ulcer_performance_index_pin(self):
        assert np.isclose(
            self._get().ulcer_performance_index, 1.27764500727281, rtol=1e-10
        )

    # ---- Internal consistency: cagr == geometric_mean_annual ----

    def test_cagr_equals_geometric_mean_annual(self):
        m = self._get()
        assert np.isclose(m.cagr, m.geometric_mean_annual, rtol=1e-12)

    # ---- Internal consistency: information_ratio == active_return / tracking_error ----

    def test_information_ratio_consistency(self):
        m = self._get()
        assert np.isclose(
            m.information_ratio, m.active_return / m.tracking_error, rtol=1e-10
        )


# ===========================================================================
# TestGetPeriodsPerYear
# ===========================================================================


class TestGetPeriodsPerYear:
    def test_monthly_ME(self):
        assert _get_periods_per_year("ME") == 12.0

    def test_monthly_MS(self):
        assert _get_periods_per_year("MS") == 12.0

    def test_weekly_WFRI(self):
        assert _get_periods_per_year("W-FRI") == 52.0

    def test_weekly_W(self):
        assert _get_periods_per_year("W") == 52.0

    def test_quarterly_QS(self):
        assert _get_periods_per_year("QS") == 4.0

    def test_daily_D(self):
        assert _get_periods_per_year("D") == 252.0

    def test_daily_B(self):
        assert _get_periods_per_year("B") == 252.0

    def test_unknown_raises(self):
        with pytest.raises(ValueError, match="Unknown trading_frequency"):
            _get_periods_per_year("XYZ")


# ===========================================================================
# TestCAGR
# ===========================================================================


class TestCAGR:
    def test_flat_returns_zero_cagr(self):
        # All periods return 0 → geometric mean = 0 → CAGR = 0
        r = _make_period_returns([0.0] * 12)
        result = _compute_cagr(r, 12.0)
        assert np.isclose(result, 0.0, atol=1e-10)

    def test_single_period_positive_return(self):
        # Single period of 10% → gm_period = 0.10 → CAGR = (1.10)^12 - 1
        r = _make_period_returns([0.10])
        result = _compute_cagr(r, 12.0)
        expected = (1.10**12) - 1.0
        assert np.isclose(result, expected, rtol=1e-10)

    def test_known_value_monthly(self):
        # 12 monthly periods of 1% → gm_period = 0.01 → CAGR = (1.01)^12 - 1
        r = _make_period_returns([0.01] * 12)
        result = _compute_cagr(r, 12.0)
        expected = (1.01**12) - 1.0
        assert np.isclose(result, expected, rtol=1e-10)

    def test_matches_geometric_mean_annual(self):
        # CAGR must equal geometric_mean_annual by definition
        np.random.seed(42)
        returns = np.random.normal(0.008, 0.03, 60).tolist()
        r = _make_period_returns(returns)
        cagr = _compute_cagr(r, 12.0)
        n = len(r)
        gm_period = float(np.prod(1 + r.values) ** (1.0 / n) - 1)
        gm_annual = (1 + gm_period) ** 12 - 1
        assert np.isclose(cagr, gm_annual, rtol=1e-10)

    def test_empty_returns_zero(self):
        r = _make_period_returns([])
        result = _compute_cagr(r, 12.0)
        assert result == 0.0


# ===========================================================================
# TestSharpe
# ===========================================================================


class TestSharpe:
    def test_known_value(self):
        # 24 monthly periods with varied returns; rf has matching DatetimeIndex.
        np.random.seed(42)
        idx = _monthly_index(24)
        returns = _make_period_returns(
            np.random.normal(0.01, 0.03, 24).tolist(), index=idx
        )
        rf = _flat_rf(24, rate=0.002, index=idx)
        result = _compute_sharpe(returns, rf, 12.0)
        excess = returns - rf
        expected = (excess.mean() / excess.std(ddof=1)) * np.sqrt(12)
        assert np.isclose(result, expected, rtol=1e-8)

    def test_zero_std_returns_zero(self):
        # All excess returns identical → std=0 → Sharpe=0 (guard)
        returns = _make_period_returns([0.01] * 12)
        rf = _flat_rf(12, rate=0.005)
        result = _compute_sharpe(returns, rf, 12.0)
        assert result == 0.0

    def test_annualisation_factor(self):
        # Weekly Sharpe should use sqrt(52) vs monthly sqrt(12)
        np.random.seed(7)
        r = pd.Series(np.random.normal(0.002, 0.01, 52))
        rf = pd.Series([0.0001] * 52)
        monthly = _compute_sharpe(r, rf, 12.0)
        weekly = _compute_sharpe(r, rf, 52.0)
        # Same ratio, different annualisation → ratio sqrt(52)/sqrt(12) ≈ 2.082
        assert np.isclose(weekly / monthly, np.sqrt(52) / np.sqrt(12), rtol=1e-6)

    def test_ddof1_used(self):
        # Verify ddof=1 (not ddof=0) in denominator
        returns = pd.Series([0.01, 0.02, -0.01, 0.03, 0.00])
        rf = pd.Series([0.002] * 5)
        excess = returns - rf
        expected_ddof1 = (excess.mean() / excess.std(ddof=1)) * np.sqrt(12)
        result = _compute_sharpe(returns, rf, 12.0)
        assert np.isclose(result, expected_ddof1, rtol=1e-8)


# ===========================================================================
# TestSortino
# ===========================================================================


class TestSortino:
    def test_known_value_matches_pv_formula(self):
        # Reproduce the exact PV formula in the test for independent verification.
        np.random.seed(99)
        returns = pd.Series(np.random.normal(0.01, 0.03, 36))
        rf = pd.Series([0.002] * 36)

        L_i = np.minimum(0.0, (returns - rf).values)
        mean_excess = (returns - rf).mean()
        downside_dev = np.sqrt(np.mean(L_i**2))
        expected = (mean_excess / downside_dev) * np.sqrt(12)

        result = _compute_sortino(returns, rf, 12.0)
        assert np.isclose(result, expected, rtol=1e-8)

    def test_no_negative_periods_returns_zero(self):
        # All returns above rf → L_i all zero → downside_dev=0 → 0 guard
        returns = _make_period_returns([0.05] * 12)
        rf = _flat_rf(12, rate=0.001)
        result = _compute_sortino(returns, rf, 12.0)
        assert result == 0.0

    def test_denominator_uses_all_n_not_just_negative(self):
        # Build a series where only half the periods are negative.
        # Verify the denominator divides by N (mean) not count(negative).
        returns = pd.Series([0.05, -0.05, 0.05, -0.05])
        rf = pd.Series([0.0] * 4)
        L_i = np.minimum(0.0, returns.values)
        # mean of L_i^2 uses N=4
        downside_dev = np.sqrt(np.mean(L_i**2))
        expected = (returns.mean() / downside_dev) * np.sqrt(12)
        result = _compute_sortino(returns, rf, 12.0)
        assert np.isclose(result, expected, rtol=1e-8)


# ===========================================================================
# TestMaxDrawdown
# ===========================================================================


class TestMaxDrawdown:
    def test_step_down_known_value(self):
        # 10000 → 12000 → 9000 → 11000
        # Peak=12000, trough=9000 → drawdown = (9000-12000)/12000 = -0.25
        pv = pd.Series([10_000, 12_000, 9_000, 11_000], index=_monthly_index(4))
        pv.name = "portfolio_value"
        result = _compute_max_drawdown(pv)
        assert np.isclose(result, -0.25, rtol=1e-8)

    def test_always_at_new_highs_zero_drawdown(self):
        pv = pd.Series([10_000, 11_000, 12_000, 13_000], index=_monthly_index(4))
        pv.name = "portfolio_value"
        assert _compute_max_drawdown(pv) == 0.0

    def test_drawdown_series_shape(self):
        pv = pd.Series([10_000, 8_000, 9_000], index=_monthly_index(3))
        pv.name = "portfolio_value"
        dd = _compute_drawdown_series(pv)
        assert len(dd) == 3
        assert dd.iloc[0] == 0.0  # at the starting peak
        assert np.isclose(dd.iloc[1], -0.20, rtol=1e-8)  # 8000/10000 - 1

    def test_max_drawdown_start(self):
        # Peak at t=1 (12000), drawdown starts at t=2
        pv = pd.Series([10_000, 12_000, 9_000, 10_000], index=_monthly_index(4))
        pv.name = "portfolio_value"
        start = _compute_max_drawdown_start(pv)
        assert start == pv.index[2].date()  # period after peak

    def test_max_drawdown_end(self):
        # Trough at t=2
        pv = pd.Series([10_000, 12_000, 9_000, 10_000], index=_monthly_index(4))
        pv.name = "portfolio_value"
        end = _compute_max_drawdown_end(pv)
        assert end == pv.index[2].date()

    def test_max_drawdown_duration_with_recovery(self):
        # Peak at t=1, trough at t=2, recovery at t=3 (back above 12000)
        pv = pd.Series([10_000, 12_000, 9_000, 13_000], index=_monthly_index(4))
        pv.name = "portfolio_value"
        dur = _compute_max_drawdown_duration(pv)
        # Start=t2, End=t3 → 2 periods
        assert dur == 2

    def test_max_drawdown_duration_no_recovery(self):
        # Never recovers — duration runs to end of series
        pv = pd.Series([10_000, 12_000, 9_000, 9_500], index=_monthly_index(4))
        pv.name = "portfolio_value"
        dur = _compute_max_drawdown_duration(pv)
        assert dur >= 1


# ===========================================================================
# TestUlcerIndex
# ===========================================================================


class TestUlcerIndex:
    def test_no_drawdown_returns_zero(self):
        pv = pd.Series([10_000, 11_000, 12_000], index=_monthly_index(3))
        pv.name = "portfolio_value"
        assert _compute_ulcer_index(pv) == 0.0

    def test_known_value(self):
        # pv = [100, 90, 80, 100]
        # drawdowns (positive) = [0, 0.10, 0.20, 0]
        # UI = sqrt(mean([0, 0.01, 0.04, 0])) = sqrt(0.0125) ≈ 0.11180
        pv = pd.Series([100.0, 90.0, 80.0, 100.0], index=_monthly_index(4))
        pv.name = "portfolio_value"
        expected = np.sqrt(np.mean([0.0, 0.01, 0.04, 0.0]))
        result = _compute_ulcer_index(pv)
        assert np.isclose(result, expected, rtol=1e-8)


# ===========================================================================
# TestYearlyReturns
# ===========================================================================


class TestYearlyReturns:
    def test_single_year_compounds_correctly(self):
        # 12 monthly 1% returns → annual = (1.01)^12 - 1 ≈ 0.12683
        idx = pd.date_range("2000-01-31", periods=12, freq="ME")
        r = pd.Series([0.01] * 12, index=idx)
        yr = _compute_yearly_returns(r, "ME")
        expected = (1.01**12) - 1
        assert np.isclose(yr.iloc[0], expected, rtol=1e-8)

    def test_two_years_gives_two_rows(self):
        idx = pd.date_range("2000-01-31", periods=24, freq="ME")
        r = pd.Series([0.01] * 24, index=idx)
        yr = _compute_yearly_returns(r, "ME")
        assert len(yr) == 2


# ===========================================================================
# TestCalmar
# ===========================================================================


class TestCalmar:
    def test_known_value(self):
        # 36 periods with a -10% drawdown event — verify formula consistency
        returns = [0.01] * 10 + [-0.10] + [0.01] * 25
        r = _make_period_returns(returns[:36])
        cagr_val = _compute_cagr(r, 12.0)
        pv_window = (1 + r).cumprod()
        dd_val = abs(_compute_max_drawdown(pv_window))
        expected = cagr_val / dd_val
        result = _compute_calmar(r, 12.0)
        assert np.isclose(result, expected, rtol=1e-6)

    def test_zero_drawdown_returns_zero(self):
        r = _make_period_returns([0.01] * 36)
        result = _compute_calmar(r, 12.0)
        assert result == 0.0

    def test_uses_last_36_periods(self):
        # 48 periods; first 12 have a huge drawdown, last 36 have a small one.
        # If the window correctly uses the last 36, the huge -50% is excluded
        # and calmar should be finite.
        r_early = [0.10] + [-0.50] + [0.01] * 10  # 12 periods, huge DD
        r_late = [0.01] * 17 + [-0.05] + [0.01] * 18  # 36 periods, small DD
        r = _make_period_returns(r_early + r_late)
        result = _compute_calmar(r, 12.0)
        assert np.isfinite(result)
        assert result > 0


# ===========================================================================
# TestBenchmark
# ===========================================================================


class TestBenchmark:
    def test_benchmark_metrics_is_not_none(self):
        idx = _monthly_index(24, start="2000-01-31")
        returns = [0.01] * 24
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=600, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        model = _make_model(start_date=date(2000, 1, 1), end_date=date(2001, 12, 31))
        metrics = AnalyticsLayer().compute(result, model)
        assert metrics.benchmark_metrics is not None

    def test_benchmark_metrics_is_metrics_result(self):
        idx = _monthly_index(24, start="2000-01-31")
        returns = [0.01] * 24
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=600, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        model = _make_model(start_date=date(2000, 1, 1), end_date=date(2001, 12, 31))
        metrics = AnalyticsLayer().compute(result, model)
        assert isinstance(metrics.benchmark_metrics, MetricsResult)

    def test_benchmark_active_return_and_beta_are_zero(self):
        idx = _monthly_index(24, start="2000-01-31")
        returns = [0.01] * 24
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=600, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        model = _make_model()
        metrics = AnalyticsLayer().compute(result, model)
        assert metrics.benchmark_metrics.active_return == 0.0
        assert metrics.benchmark_metrics.beta == 0.0

    def test_benchmark_has_no_nested_benchmark(self):
        idx = _monthly_index(24, start="2000-01-31")
        returns = [0.01] * 24
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=600, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        model = _make_model()
        metrics = AnalyticsLayer().compute(result, model)
        assert metrics.benchmark_metrics.benchmark_metrics is None

    def test_trailing_benchmark_nan_keeps_portfolio_window(self):
        idx = _monthly_index(24, start="2000-01-31")
        returns = [0.01, 0.02] * 12
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        assert result.period_returns_df is not None
        assert result.portfolio_values_df is not None
        result.period_returns_df.loc[idx[-1], "VFINX"] = np.nan
        result.portfolio_values_df.loc[idx[-1], "VFINX"] = np.nan

        metrics = AnalyticsLayer().compute(result, _make_model())

        assert metrics.num_periods == 24
        assert metrics.benchmark_metrics is not None
        assert metrics.benchmark_metrics.num_periods == 23
        assert np.isfinite(metrics.market_correlation)
        assert np.isfinite(metrics.beta)
        assert metrics.universe_metrics is not None
        assert all(
            np.isfinite(metric.market_correlation) and np.isfinite(metric.beta)
            for metric in metrics.universe_metrics.values()
        )
        assert metrics.asset_metrics is not None
        assert all(
            np.isfinite(metric.market_correlation) and np.isfinite(metric.beta)
            for metric in metrics.asset_metrics.values()
        )


# ===========================================================================
# TestComputeMetrics
# ===========================================================================


class TestComputeMetrics:
    def _run(
        self,
        returns: list[float],
        start_balance: float = 10_000.0,
        rf_rate: float = 0.001,
    ) -> MetricsResult:
        idx = _monthly_index(len(returns))
        pv = _make_portfolio_value(returns, start_balance, idx)
        pr = _make_period_returns(returns, idx)
        rf = _flat_rf(len(returns), rf_rate, idx)
        bm = _flat_rf(len(returns), 0.005, idx)
        return _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=start_balance,
            model_name="TEST",
            run_context=_make_run_context(),
            is_benchmark=False,
        )

    def test_total_return_correct(self):
        # 12 months of 1% → total_return = (1.01^12) - 1
        m = self._run([0.01] * 12)
        expected = (1.01**12) - 1
        assert np.isclose(m.total_return, expected, rtol=1e-6)

    def test_simple_return_is_sum(self):
        returns = [0.01, -0.02, 0.03, 0.005]
        m = self._run(returns)
        assert np.isclose(m.simple_return, sum(returns), rtol=1e-8)

    def test_num_periods_correct(self):
        m = self._run([0.01] * 24)
        assert m.num_periods == 24

    def test_positive_negative_periods(self):
        returns = [0.01, -0.02, 0.03, -0.01, 0.0, 0.02]
        m = self._run(returns)
        assert m.positive_periods == 3
        assert m.negative_periods == 2

    def test_win_rate(self):
        returns = [0.01, 0.02, -0.01, 0.03]
        m = self._run(returns)
        assert np.isclose(m.win_rate, 0.75, rtol=1e-8)

    def test_best_worst_period_return(self):
        returns = [0.01, 0.05, -0.03, 0.02]
        m = self._run(returns)
        assert np.isclose(m.best_period_return, 0.05, rtol=1e-8)
        assert np.isclose(m.worst_period_return, -0.03, rtol=1e-8)

    def test_max_drawdown_negative(self):
        # Ensure sign convention is respected — always negative
        returns = [0.10, -0.20, 0.05]
        m = self._run(returns)
        assert m.max_drawdown < 0

    def test_cagr_consistent_with_total_return(self):
        # Over exactly 1 year (12 periods), CAGR ≈ total_return for long backtests
        # For short series, verify they're directionally consistent
        returns = [0.02] * 12
        m = self._run(returns)
        assert m.cagr > 0
        assert m.total_return > 0

    def test_is_benchmark_zeros_active_return_and_beta(self):
        idx = _monthly_index(12)
        pv = _make_portfolio_value([0.01] * 12, index=idx)
        pr = _make_period_returns([0.01] * 12, index=idx)
        rf = _flat_rf(12, index=idx)
        bm = _flat_rf(12, 0.005, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="BM",
            run_context=_make_run_context(),
            is_benchmark=True,
        )
        assert m.active_return == 0.0
        assert m.beta == 0.0
        assert m.active_period_returns is None
        assert m.active_annual_returns is None

    def test_best_worst_year(self):
        # 2 full years: year 1 all positive, year 2 all negative
        returns = [0.02] * 12 + [-0.01] * 12
        m = self._run(returns)
        assert m.best_year_return > m.worst_year_return
        assert m.best_year != m.worst_year


# ===========================================================================
# TestTier1Tier2
# ===========================================================================


class TestTier1Tier2:
    """Tests for Tier 1 (arithmetic mean, vol, downside dev, gain/loss)
    and Tier 2 (alpha, R^2, correlation, tracking error, info ratio, Treynor)
    metrics added in the second analytics pass."""

    def _run(self, returns, rf_rate=0.001, bm_returns=None):
        idx = _monthly_index(len(returns))
        pr = _make_period_returns(returns, idx)
        rf = _flat_rf(len(returns), rf_rate, idx)
        if bm_returns is None:
            bm = _flat_rf(len(returns), 0.005, idx)
        else:
            bm = _make_period_returns(bm_returns, idx)
        pv = _make_portfolio_value(returns, index=idx)
        return (
            _compute_metrics(
                portfolio_value=pv,
                period_returns=pr,
                rf_returns=rf,
                benchmark_returns=bm,
                periods_per_year=12.0,
                start_balance=10_000.0,
                model_name="TEST",
                run_context=_make_run_context(),
                is_benchmark=False,
            ),
            pr,
            rf,
            bm,
        )

    # --- Tier 1 ---

    def test_arithmetic_mean_period(self):
        returns = [0.01, 0.02, -0.01, 0.03]
        m, pr, _, _ = self._run(returns)
        assert np.isclose(m.arithmetic_mean_period, np.mean(returns), rtol=1e-10)

    def test_arithmetic_mean_annual(self):
        returns = [0.01] * 12
        m, pr, _, _ = self._run(returns)
        expected = (1.0 + 0.01) ** 12 - 1.0
        assert np.isclose(m.arithmetic_mean_annual, expected, rtol=1e-10)

    def test_volatility_period_equals_ddof1_std(self):
        np.random.seed(1)
        returns = np.random.normal(0.01, 0.03, 24).tolist()
        m, pr, _, _ = self._run(returns)
        assert np.isclose(m.volatility_period, pr.std(ddof=1), rtol=1e-10)

    def test_downside_deviation_period_mar_zero(self):
        returns = [0.05, -0.03, 0.02, -0.01]
        m, pr, _, _ = self._run(returns)
        L_i = np.minimum(0.0, pr.values)
        expected = np.sqrt(np.mean(L_i**2))
        assert np.isclose(m.downside_deviation_period, expected, rtol=1e-10)

    def test_downside_deviation_no_negative_periods(self):
        # All positive → downside deviation = 0
        m, _, _, _ = self._run([0.05] * 12)
        assert m.downside_deviation_period == 0.0

    def test_gain_loss_ratio(self):
        returns = [0.04, -0.02, 0.06, -0.03, 0.05]
        m, pr, _, _ = self._run(returns)
        pos_mean = pr[pr > 0].mean()
        neg_mean = pr[pr < 0].abs().mean()
        assert np.isclose(m.gain_loss_ratio, pos_mean / neg_mean, rtol=1e-10)

    def test_gain_loss_ratio_no_losses_is_zero(self):
        m, _, _, _ = self._run([0.01] * 12)
        assert m.gain_loss_ratio == 0.0

    # --- Tier 2 ---

    def test_alpha_known_value(self):
        # Flat returns above benchmark → positive alpha
        np.random.seed(42)
        bm = np.random.normal(0.005, 0.02, 36).tolist()
        port = [b + 0.005 for b in bm]  # systematic outperformance
        m, pr, rf, bm_s = self._run(port, bm_returns=bm)
        # Alpha should be positive
        assert m.alpha > 0

    def test_alpha_zero_on_benchmark(self):
        idx = _monthly_index(12)
        pr = _make_period_returns([0.01] * 12, idx)
        rf = _flat_rf(12, index=idx)
        bm = _flat_rf(12, 0.005, idx)
        pv = _make_portfolio_value([0.01] * 12, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="BM",
            run_context=_make_run_context(),
            is_benchmark=True,
        )
        assert m.alpha == 0.0

    def test_r_squared_perfect_correlation(self):
        # Portfolio = 2 * benchmark → R^2 = 1.0
        np.random.seed(7)
        bm = np.random.normal(0.005, 0.02, 36).tolist()
        port = [2 * b for b in bm]
        m, _, _, _ = self._run(port, bm_returns=bm)
        assert np.isclose(m.r_squared, 1.0, atol=1e-6)

    def test_r_squared_perfect_anti_correlation(self):
        # Opposite-phase series: perfect ANTI-correlation still gives R^2 = 1
        # (R^2 measures linear fit quality, not direction).
        n = 100
        bm = [(-1) ** i * 0.01 for i in range(n)]  # alternating
        port = [(-1) ** (i + 1) * 0.01 for i in range(n)]  # opposite phase
        m, _, _, _ = self._run(port, bm_returns=bm)
        assert np.isclose(m.r_squared, 1.0, atol=0.01)

    def test_market_correlation_range(self):
        np.random.seed(3)
        bm = np.random.normal(0.005, 0.02, 36).tolist()
        port = [b + np.random.normal(0, 0.01) for b in bm]
        m, _, _, _ = self._run(port, bm_returns=bm)
        assert -1.0 <= m.market_correlation <= 1.0

    def test_market_correlation_perfect(self):
        bm = [0.01 * i % 0.05 for i in range(24)]
        port = [b * 1.5 for b in bm]  # perfect linear relationship
        m, _, _, _ = self._run(port, bm_returns=bm)
        # Constant bm would give NaN; use non-trivial series
        if np.std(bm) > 0:
            assert np.isclose(abs(m.market_correlation), 1.0, atol=1e-6)

    def test_tracking_error_identical_portfolios(self):
        # Portfolio = benchmark → tracking error = 0
        returns = [0.01, 0.02, -0.01, 0.03] * 6
        m, _, _, _ = self._run(returns, bm_returns=returns)
        assert np.isclose(m.tracking_error, 0.0, atol=1e-10)

    def test_tracking_error_positive(self):
        np.random.seed(5)
        bm = np.random.normal(0.005, 0.02, 36).tolist()
        port = [b + 0.005 + np.random.normal(0, 0.01) for b in bm]
        m, _, _, _ = self._run(port, bm_returns=bm)
        assert m.tracking_error > 0

    def test_information_ratio_formula(self):
        np.random.seed(9)
        bm = np.random.normal(0.005, 0.02, 36).tolist()
        port = [b + 0.003 + np.random.normal(0, 0.008) for b in bm]
        m, _, _, _ = self._run(port, bm_returns=bm)
        if m.tracking_error > 0:
            expected_ir = m.active_return / m.tracking_error
            assert np.isclose(m.information_ratio, expected_ir, rtol=1e-8)

    def test_treynor_zero_on_benchmark(self):
        idx = _monthly_index(12)
        pr = _make_period_returns([0.01] * 12, idx)
        rf = _flat_rf(12, index=idx)
        bm = _flat_rf(12, 0.005, idx)
        pv = _make_portfolio_value([0.01] * 12, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="BM",
            run_context=_make_run_context(),
            is_benchmark=True,
        )
        assert m.treynor_ratio == 0.0

    def test_alpha_treynor_helper_n_less_than_2(self):
        pr = _make_period_returns([0.01])
        bm = _make_period_returns([0.005])
        rf = _flat_rf(1)
        alpha, treynor = _compute_alpha_treynor(pr, bm, rf, 12.0)
        assert alpha == 0.0
        assert treynor == 0.0

    def test_r_squared_helper_n_less_than_2(self):
        pr = _make_period_returns([0.01])
        bm = _make_period_returns([0.005])
        assert _compute_r_squared(pr, bm) == 0.0

    def test_tracking_error_helper_n_less_than_2(self):
        pr = _make_period_returns([0.01])
        bm = _make_period_returns([0.005])
        assert _compute_tracking_error(pr, bm, 12.0) == 0.0


# ===========================================================================
# TestActiveReturnSeries
# ===========================================================================


class TestActiveReturnSeries:
    def _metrics(
        self,
        period_returns: pd.Series,
        benchmark_returns: pd.Series,
        rf_returns: pd.Series,
    ) -> MetricsResult:
        portfolio_value = 10_000.0 * (1 + period_returns).cumprod()
        return _compute_metrics(
            portfolio_value=portfolio_value,
            period_returns=period_returns,
            rf_returns=rf_returns,
            benchmark_returns=benchmark_returns,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="TEST",
            run_context=_make_run_context(),
            is_benchmark=False,
        )

    def test_period_and_annual_values_use_compounded_shared_returns(self):
        idx = _monthly_index(14, start="2000-01-31")
        portfolio = _make_period_returns([0.02, -0.01] * 7, idx)
        benchmark = _make_period_returns([0.01, -0.005] * 7, idx)
        metrics = self._metrics(portfolio, benchmark, _flat_rf(14, index=idx))

        expected_period = portfolio - benchmark
        assert metrics.active_period_returns is not None
        assert metrics.active_period_returns.index.equals(idx)
        assert np.allclose(metrics.active_period_returns, expected_period)
        assert metrics.active_annual_returns is not None
        expected_annual = _compute_yearly_returns(
            portfolio, ""
        ) - _compute_yearly_returns(benchmark, "")
        assert set(metrics.active_annual_returns) == {2000, 2001}
        assert all(isinstance(year, int) for year in metrics.active_annual_returns)
        assert all(
            np.isclose(metrics.active_annual_returns[int(ts.year)], value)
            for ts, value in expected_annual.items()
        )

    def test_tracking_error_uses_same_frame_when_risk_free_has_nan(self):
        idx = _monthly_index(6)
        portfolio = _make_period_returns([0.02, 0.01, -0.01, 0.03, 0.0, 0.02], idx)
        benchmark = _make_period_returns([0.01, 0.0, -0.02, 0.01, 0.01, 0.0], idx)
        risk_free = _flat_rf(6, index=idx)
        risk_free.iloc[2] = np.nan

        metrics = self._metrics(portfolio, benchmark, risk_free)

        assert metrics.active_period_returns is not None
        assert idx[2] not in metrics.active_period_returns.index
        expected = metrics.active_period_returns.std(ddof=1) * np.sqrt(12.0)
        assert np.isclose(metrics.tracking_error, expected)

    def test_shorter_midyear_history_compounds_benchmark_on_shared_window(self):
        full_idx = _monthly_index(18, start="2000-01-31")
        asset_idx = full_idx[6:]
        asset = _make_period_returns([0.02] * len(asset_idx), asset_idx)
        benchmark = _make_period_returns([0.01] * len(full_idx), full_idx)
        risk_free = _flat_rf(len(full_idx), index=full_idx)

        active, annual = _compute_active_series(False, asset, benchmark, risk_free)

        assert active is not None
        assert active.index.equals(asset_idx)
        assert annual is not None
        shared_benchmark = benchmark.reindex(asset_idx)
        expected = _compute_yearly_returns(asset, "") - _compute_yearly_returns(
            shared_benchmark, ""
        )
        assert set(annual) == {2000, 2001}
        assert np.isclose(annual[2000], expected.iloc[0])
        full_benchmark_2000 = _compute_yearly_returns(benchmark.loc["2000"], "").iloc[0]
        assert not np.isclose(
            annual[2000],
            _compute_yearly_returns(asset.loc["2000"], "").iloc[0]
            - full_benchmark_2000,
        )

    def test_exactly_one_shared_period_keeps_series_and_zero_tracking_error(self):
        idx = _monthly_index(3)
        portfolio = _make_period_returns([0.01, 0.03, -0.01], idx)
        benchmark = _make_period_returns([np.nan, 0.01, np.nan], idx)
        metrics = self._metrics(portfolio, benchmark, _flat_rf(3, index=idx))

        assert metrics.active_period_returns is not None
        assert len(metrics.active_period_returns) == 1
        assert np.isclose(metrics.active_period_returns.iloc[0], 0.02)
        assert metrics.active_annual_returns is not None
        assert np.isclose(metrics.active_annual_returns[2000], 0.02)
        assert metrics.tracking_error == 0.0

    def test_ragged_benchmark_tail_uses_shared_model_periods(self):
        idx = _monthly_index(12, start="2000-01-31")
        portfolio = _make_period_returns([0.02] * 12, idx)
        benchmark = _make_period_returns([0.01] * 11 + [np.nan], idx)
        metrics = self._metrics(portfolio, benchmark, _flat_rf(12, index=idx))

        assert metrics.active_annual_returns is not None
        shared_portfolio = portfolio.iloc[:-1]
        shared_benchmark = benchmark.iloc[:-1]
        expected = (1 + shared_portfolio).prod() - (1 + shared_benchmark).prod()
        full_window_difference = (1 + portfolio).prod() - (1 + shared_benchmark).prod()
        assert np.isclose(metrics.active_annual_returns[2000], expected)
        assert not np.isclose(
            metrics.active_annual_returns[2000], full_window_difference
        )

    def test_year_with_no_shared_periods_is_absent_not_zero(self):
        # 36 months; the whole middle year has no benchmark overlap. A YE
        # resample of the shared frame still bins that year (empty prod() ->
        # 1.0 -> 0.0 active), which must not surface as a genuine 0% year.
        idx = _monthly_index(36, start="2000-01-31")
        portfolio = _make_period_returns([0.02] * 36, idx)
        bm_values = [0.01] * 12 + [np.nan] * 12 + [0.01] * 12
        benchmark = _make_period_returns(bm_values, idx)
        metrics = self._metrics(portfolio, benchmark, _flat_rf(36, index=idx))

        assert metrics.active_annual_returns is not None
        assert sorted(metrics.active_annual_returns) == [2000, 2002]
        assert 2001 not in metrics.active_annual_returns

    def test_no_overlap_returns_none_and_preserves_zeroed_tier_two(self):
        idx = _monthly_index(3)
        portfolio = _make_period_returns([0.01, 0.02, 0.03], idx)
        benchmark = _make_period_returns([np.nan] * 3, idx)
        metrics = self._metrics(portfolio, benchmark, _flat_rf(3, index=idx))

        assert metrics.active_period_returns is None
        assert metrics.active_annual_returns is None
        assert metrics.active_return == 0.0
        assert metrics.beta == 0.0
        assert metrics.tracking_error == 0.0


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    def test_single_period_no_crash(self):
        # Single period — all metrics must be finite (or inf for Calmar with no DD)
        idx = _monthly_index(1)
        pv = _make_portfolio_value([0.05], index=idx)
        pr = _make_period_returns([0.05], index=idx)
        rf = _flat_rf(1, index=idx)
        bm = _flat_rf(1, 0.003, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="TEST",
            run_context=_make_run_context(),
            is_benchmark=False,
        )
        assert np.isfinite(m.cagr)
        assert m.num_periods == 1

    def test_zero_drawdown(self):
        # Monotonically increasing portfolio — max_drawdown = 0
        returns = [0.01] * 24
        idx = _monthly_index(24)
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        rf = _flat_rf(24, index=idx)
        bm = _flat_rf(24, 0.003, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="TEST",
            run_context=_make_run_context(),
            is_benchmark=False,
        )
        assert m.max_drawdown == 0.0
        assert m.ulcer_index == 0.0

    def test_all_negative_returns(self):
        # Portfolio loses money every period — CAGR < 0, max_drawdown < 0
        returns = [-0.01] * 24
        idx = _monthly_index(24)
        pv = _make_portfolio_value(returns, index=idx)
        pr = _make_period_returns(returns, index=idx)
        rf = _flat_rf(24, rate=0.0, index=idx)
        bm = _flat_rf(24, 0.003, index=idx)
        m = _compute_metrics(
            portfolio_value=pv,
            period_returns=pr,
            rf_returns=rf,
            benchmark_returns=bm,
            periods_per_year=12.0,
            start_balance=10_000.0,
            model_name="TEST",
            run_context=_make_run_context(),
            is_benchmark=False,
        )
        assert m.cagr < 0
        assert m.max_drawdown < 0
        assert m.positive_periods == 0
        assert m.negative_periods == 24

    def test_sharpe_zero_std_guard(self):
        # Constant returns → std of excess = 0 → Sharpe = 0 (not error)
        returns = _make_period_returns([0.01] * 12)
        rf = _flat_rf(12, rate=0.005)
        result = _compute_sharpe(returns, rf, 12.0)
        assert result == 0.0

    def test_sortino_zero_downside_guard(self):
        # All returns above rf → downside deviation = 0 → Sortino = 0 (not error)
        returns = _make_period_returns([0.05] * 12)
        rf = _flat_rf(12, rate=0.001)
        result = _compute_sortino(returns, rf, 12.0)
        assert result == 0.0

    def test_rf_nan_raises(self, caplog):
        idx = _monthly_index(12, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 12, index=idx)
        pr = _make_period_returns([0.01] * 12, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data=price_data)
        result.rf_period_returns.loc[[idx[2], idx[-1]]] = np.nan

        with caplog.at_level(logging.DEBUG, logger="tassall.analytics"):
            with pytest.raises(
                ValueError,
                match=(
                    r"missing periods: 2 periods, "
                    r"2000-03-31 to 2000-12-31"
                ),
            ) as exc_info:
                AnalyticsLayer().compute(result, _make_model(), _make_run_context())

        assert "datetime.date" not in str(exc_info.value)
        assert any(
            record.levelno == logging.DEBUG
            and record.getMessage()
            == (
                "Missing risk-free periods for TEST: "
                "[datetime.date(2000, 3, 31), datetime.date(2000, 12, 31)]"
            )
            for record in caplog.records
        )


# ===========================================================================
# TestUniverseMetrics
# ===========================================================================


class TestUniverseMetrics:
    def _run(self) -> MetricsResult:
        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 24, index=idx)
        pr = _make_period_returns([0.01] * 24, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data=price_data)
        model = _make_model()
        run_context = _make_run_context()
        return AnalyticsLayer().compute(result, model, run_context)

    def test_universe_metrics_keys_present(self):
        from tassall.contracts import COL_KEY_DEFENSIVE, COL_KEY_OFFENSIVE

        metrics = self._run()
        assert metrics.universe_metrics is not None
        assert COL_KEY_OFFENSIVE in metrics.universe_metrics
        assert COL_KEY_DEFENSIVE in metrics.universe_metrics

    def test_offensive_metrics_is_metrics_result(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        metrics = self._run()
        assert isinstance(metrics.universe_metrics[COL_KEY_OFFENSIVE], MetricsResult)

    def test_defensive_metrics_is_metrics_result(self):
        from tassall.contracts import COL_KEY_DEFENSIVE

        metrics = self._run()
        assert isinstance(metrics.universe_metrics[COL_KEY_DEFENSIVE], MetricsResult)

    def test_universe_metrics_no_nested_benchmark(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        metrics = self._run()
        assert metrics.universe_metrics[COL_KEY_OFFENSIVE].benchmark_metrics is None


# ===========================================================================
# TestAssetMetrics
# ===========================================================================


class TestAssetMetrics:
    def _run(self) -> MetricsResult:
        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 24, index=idx)
        pr = _make_period_returns([0.01] * 24, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data=price_data)
        assert result.period_returns_df is not None
        assert result.portfolio_values_df is not None
        spy_returns = pd.Series([0.015, -0.005] * 12, index=idx)
        result.period_returns_df["SPY"] = spy_returns
        result.portfolio_values_df["SPY"] = 10_000.0 * (1 + spy_returns).cumprod()
        model = _make_model()
        run_context = _make_run_context()
        return AnalyticsLayer().compute(result, model, run_context)

    def test_asset_metrics_keys_are_tickers(self):
        metrics = self._run()
        assert metrics.asset_metrics is not None
        for key in metrics.asset_metrics:
            assert isinstance(key, str)

    def test_asset_metrics_values_are_metrics_result(self):
        metrics = self._run()
        for v in metrics.asset_metrics.values():
            assert isinstance(v, MetricsResult)

    def test_asset_metrics_no_nested_benchmark(self):
        metrics = self._run()
        for v in metrics.asset_metrics.values():
            assert v.benchmark_metrics is None

    def test_benchmark_ticker_has_asset_metrics_entry(self):
        metrics = self._run()
        assert "VFINX" in metrics.asset_metrics

    def test_benchmark_entry_only_nulls_active_series(self):
        metrics = self._run()
        assert metrics.asset_metrics is not None
        benchmark_entry = metrics.asset_metrics["VFINX"]
        assert benchmark_entry.active_period_returns is None
        assert benchmark_entry.active_annual_returns is None
        assert metrics.benchmark_metrics is not None
        assert benchmark_entry.beta != metrics.benchmark_metrics.beta
        assert np.isclose(benchmark_entry.beta, 1.0)

    def test_non_benchmark_asset_has_active_series(self):
        metrics = self._run()
        assert metrics.asset_metrics is not None
        spy_entry = metrics.asset_metrics["SPY"]
        assert spy_entry.active_period_returns is not None
        assert spy_entry.active_annual_returns is not None


# ===========================================================================
# TestAllocationStats
# ===========================================================================


class TestComputeSingleAllocationStats:
    """Unit tests for _compute_single_allocation_stats — the shared computation kernel."""

    def _run(self, returns: list[float], safe_denom: int = 10) -> AllocationStats:
        idx = _monthly_index(len(returns))
        pr = _make_period_returns(returns, index=idx)
        return _compute_single_allocation_stats(pr, safe_denom)

    def test_periods_held_equals_series_length(self):
        s = self._run([0.04, -0.02, 0.06], safe_denom=10)
        assert s.periods_held == 3

    def test_pct_of_periods_uses_safe_denom(self):
        s = self._run([0.04, -0.02, 0.06], safe_denom=10)
        assert np.isclose(s.pct_of_periods, 3 / 10, rtol=1e-10)

    def test_average_gain_mean_of_positives(self):
        returns = [0.04, -0.02, 0.06, -0.03, 0.05]
        s = self._run(returns)
        expected = np.mean([0.04, 0.06, 0.05])
        assert np.isclose(s.average_gain, expected, rtol=1e-10)

    def test_average_loss_is_negative(self):
        returns = [0.04, -0.02, 0.06, -0.03, 0.05]
        s = self._run(returns)
        assert s.average_loss < 0

    def test_average_loss_mean_of_negatives(self):
        returns = [0.04, -0.02, 0.06, -0.03, 0.05]
        s = self._run(returns)
        expected = -np.mean([0.02, 0.03])
        assert np.isclose(s.average_loss, expected, rtol=1e-10)

    def test_average_gain_zero_when_no_gains(self):
        s = self._run([-0.01, -0.02, -0.03])
        assert s.average_gain == 0.0

    def test_average_loss_zero_when_no_losses(self):
        s = self._run([0.01, 0.02, 0.03])
        assert s.average_loss == 0.0

    def test_geometric_mean_period_known_value(self):
        # prod(1.04, 0.98, 1.06)^(1/3) - 1
        returns = [0.04, -0.02, 0.06]
        s = self._run(returns)
        expected = (1.04 * 0.98 * 1.06) ** (1 / 3) - 1
        assert np.isclose(s.geometric_mean_period, expected, rtol=1e-10)

    def test_geometric_mean_period_all_same_return(self):
        # geo mean of constant series equals that constant
        s = self._run([0.02] * 12)
        assert np.isclose(s.geometric_mean_period, 0.02, rtol=1e-10)

    def test_geometric_mean_period_negative_when_net_loss(self):
        s = self._run([-0.05, -0.03, -0.04])
        assert s.geometric_mean_period < 0


class TestComputeAllocationStats:
    """
    Integration tests for _compute_allocation_stats — verifies asset and universe
    masking against a controlled BacktestResult.

    Fixture design
    --------------
    6 live periods. SPY held for periods 0,1,2; AGG held for periods 3,4,5.
    Possession: "offensive" for periods 0,1,2; "defensive" for periods 3,4,5.

    SPY returns (period_returns_df["SPY"]): all 6 periods present.
    AGG returns (period_returns_df["AGG"]): all 6 periods present.
    COL_KEY_OFFENSIVE returns: all 6 periods (hypothetical — always the offensive pick).
    COL_KEY_DEFENSIVE returns: all 6 periods (hypothetical — always the defensive pick).

    Held-period masking must produce:
      SPY  → periods 0,1,2 only  (chosen_assets shows SPY for those dates)
      AGG  → periods 3,4,5 only  (chosen_assets shows AGG for those dates)
      offensive → periods 0,1,2  (possession == "offensive")
      defensive → periods 3,4,5  (possession == "defensive")
    """

    # SPY held first 3 periods, AGG held last 3
    _SPY_ALL = [0.04, 0.05, 0.03, -0.01, -0.02, 0.01]  # buy-and-hold for all 6
    _AGG_ALL = [-0.01, 0.02, -0.02, 0.03, 0.04, 0.02]  # buy-and-hold for all 6
    _OFF_ALL = [0.04, 0.05, 0.03, 0.06, 0.07, 0.05]  # offensive hypothetical
    _DEF_ALL = [0.01, 0.02, 0.01, 0.03, 0.04, 0.02]  # defensive hypothetical

    # Held-period subsets
    _SPY_HELD = [0.04, 0.05, 0.03]  # first 3 of _SPY_ALL
    _AGG_HELD = [0.03, 0.04, 0.02]  # last 3 of _AGG_ALL
    _OFF_HELD = [0.04, 0.05, 0.03]  # first 3 of _OFF_ALL (possession == "offensive")
    _DEF_HELD = [0.03, 0.04, 0.02]  # last 3 of _DEF_ALL  (possession == "defensive")

    def _make_result(self) -> tuple[BacktestResult, Model]:
        from tassall.contracts import (
            COL_KEY_DEFENSIVE,
            COL_KEY_MODEL,
            COL_KEY_OFFENSIVE,
        )

        n = 6
        idx = _monthly_index(n)
        pv = _make_portfolio_value([0.01] * n, index=idx)
        pr = _make_period_returns([0.01] * n, index=idx)

        # chosen_assets: SPY first 3 periods, AGG last 3
        chosen = pd.DataFrame(
            {"final_asset_1": ["SPY", "SPY", "SPY", "AGG", "AGG", "AGG"]},
            index=idx,
        )
        # possession: offensive first 3, defensive last 3
        possession = pd.Series(
            [
                "offensive",
                "offensive",
                "offensive",
                "defensive",
                "defensive",
                "defensive",
            ],
            index=idx,
        )

        alloc = AllocationSeries(
            weights=pd.DataFrame(
                {"SPY": [1.0] * 3 + [0.0] * 3, "AGG": [0.0] * 3 + [1.0] * 3}, index=idx
            ),
            possession=possession,
            chosen_assets=chosen,
            chosen_universe_assets={},
            signal_period=pd.Series(idx, index=idx),
        )
        signal = SignalData(
            by_universe={
                "offensive": pd.DataFrame(index=idx),
                "defensive": pd.DataFrame(index=idx),
            },
            trading_frequency="ME",
        )
        decision = DecisionData(
            decisions=pd.DataFrame(index=idx),
            final_assets=pd.DataFrame(index=idx),
            universe_assets={},
            final_possession=possession.copy(),
            trading_frequency="ME",
        )
        price_data = _make_price_data(["CASH", "VFINX"], n_daily=400)

        period_returns_df = pd.DataFrame(
            {
                COL_KEY_MODEL: [0.01] * n,
                COL_KEY_OFFENSIVE: self._OFF_ALL,
                COL_KEY_DEFENSIVE: self._DEF_ALL,
                "VFINX": [0.005] * n,
                "SPY": self._SPY_ALL,
                "AGG": self._AGG_ALL,
            },
            index=idx,
        )

        result = BacktestResult(
            portfolio_value=pv,
            period_returns=pr,
            rf_period_returns=pd.Series(0.0, index=pr.index),
            allocations=alloc,
            price_data=price_data,
            indicator_data=IndicatorData(by_universe={}, trading_frequency="ME"),
            signal_data=signal,
            decision_data=decision,
            period_returns_df=period_returns_df,
            portfolio_values_df=pd.DataFrame({"model": pv.values}, index=idx),
        )

        from tassall.contracts import LbpConfig, TaaConfig

        model = Model(
            key="TEST",
            description="test",
            strategy="XDM",
            trading_frequency="ME",
            start_balance=10_000.0,
            start_date=idx[0].date(),
            end_date=idx[-1].date(),
            offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
            defensive_tickers=[TickerConfig(ticker="AGG", source="YF")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            benchmark_ticker=TickerConfig(ticker="VFINX", source="YF"),
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        return result, model

    def _stats(self) -> dict[str, AllocationStats]:
        result, model = self._make_result()
        return _compute_allocation_stats(result, model, num_periods=6)

    # --- Key presence ---

    def test_spy_key_present(self):
        assert "SPY" in self._stats()

    def test_agg_key_present(self):
        assert "AGG" in self._stats()

    def test_offensive_key_present(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        assert COL_KEY_OFFENSIVE in self._stats()

    def test_defensive_key_present(self):
        from tassall.contracts import COL_KEY_DEFENSIVE

        assert COL_KEY_DEFENSIVE in self._stats()

    def test_benchmark_ticker_not_in_stats(self):
        # VFINX is the benchmark, not in model tickers — should not appear
        assert "VFINX" not in self._stats()

    # --- Asset masking: periods_held ---

    def test_spy_periods_held(self):
        assert self._stats()["SPY"].periods_held == 3

    def test_agg_periods_held(self):
        assert self._stats()["AGG"].periods_held == 3

    def test_spy_pct_of_periods(self):
        assert np.isclose(self._stats()["SPY"].pct_of_periods, 0.5, rtol=1e-10)

    def test_agg_pct_of_periods(self):
        assert np.isclose(self._stats()["AGG"].pct_of_periods, 0.5, rtol=1e-10)

    # --- Asset masking: return stats scoped to held periods ---

    def test_spy_average_gain_held_only(self):
        # SPY held returns: [0.04, 0.05, 0.03] — all positive, mean = 0.04
        s = self._stats()["SPY"]
        assert np.isclose(s.average_gain, np.mean(self._SPY_HELD), rtol=1e-10)

    def test_spy_average_loss_held_only(self):
        # SPY held returns: all positive → average_loss == 0.0
        s = self._stats()["SPY"]
        assert s.average_loss == 0.0

    def test_agg_average_gain_held_only(self):
        # AGG held returns: [0.03, 0.04, 0.02] — all positive, mean = 0.03
        s = self._stats()["AGG"]
        assert np.isclose(s.average_gain, np.mean(self._AGG_HELD), rtol=1e-10)

    def test_agg_geo_mean_held_only(self):
        expected = (1.03 * 1.04 * 1.02) ** (1 / 3) - 1
        assert np.isclose(
            self._stats()["AGG"].geometric_mean_period, expected, rtol=1e-10
        )

    def test_spy_geo_mean_not_contaminated_by_unheld_periods(self):
        # If masking were wrong and all 6 SPY periods were used, geo mean would differ
        expected_held = (1.04 * 1.05 * 1.03) ** (1 / 3) - 1
        all_r = self._SPY_ALL
        expected_all = np.prod([1 + x for x in all_r]) ** (1 / 6) - 1
        s = self._stats()["SPY"]
        assert np.isclose(s.geometric_mean_period, expected_held, rtol=1e-10)
        assert not np.isclose(s.geometric_mean_period, expected_all, rtol=1e-3)

    # --- Universe masking: periods_held ---

    def test_offensive_periods_held(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        assert self._stats()[COL_KEY_OFFENSIVE].periods_held == 3

    def test_defensive_periods_held(self):
        from tassall.contracts import COL_KEY_DEFENSIVE

        assert self._stats()[COL_KEY_DEFENSIVE].periods_held == 3

    def test_offensive_pct_of_periods(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        assert np.isclose(
            self._stats()[COL_KEY_OFFENSIVE].pct_of_periods, 0.5, rtol=1e-10
        )

    # --- Universe masking: return stats scoped to held periods ---

    def test_offensive_geo_mean_held_only(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        # Held periods 0,1,2: [0.04, 0.05, 0.03]
        expected = (1.04 * 1.05 * 1.03) ** (1 / 3) - 1
        assert np.isclose(
            self._stats()[COL_KEY_OFFENSIVE].geometric_mean_period, expected, rtol=1e-10
        )

    def test_offensive_geo_mean_not_contaminated_by_unheld_periods(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        expected_held = (1.04 * 1.05 * 1.03) ** (1 / 3) - 1
        expected_all = np.prod([1 + x for x in self._OFF_ALL]) ** (1 / 6) - 1
        s = self._stats()[COL_KEY_OFFENSIVE]
        assert np.isclose(s.geometric_mean_period, expected_held, rtol=1e-10)
        assert not np.isclose(s.geometric_mean_period, expected_all, rtol=1e-3)

    def test_defensive_geo_mean_held_only(self):
        from tassall.contracts import COL_KEY_DEFENSIVE

        # Held periods 3,4,5: [0.03, 0.04, 0.02]
        expected = (1.03 * 1.04 * 1.02) ** (1 / 3) - 1
        assert np.isclose(
            self._stats()[COL_KEY_DEFENSIVE].geometric_mean_period, expected, rtol=1e-10
        )

    # --- Dict ordering ---

    def test_asset_keys_before_universe_keys(self):
        from tassall.contracts import COL_KEY_DEFENSIVE, COL_KEY_OFFENSIVE

        keys = list(self._stats().keys())
        universe_indices = [
            keys.index(k) for k in (COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE) if k in keys
        ]
        asset_indices = [
            i
            for i, k in enumerate(keys)
            if k not in (COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE)
        ]
        assert max(asset_indices) < min(universe_indices)

    # --- Empty period_returns_df guard ---

    def test_returns_empty_dataframe_guard(self):
        result, model = self._make_result()
        result.period_returns_df = None
        stats = _compute_allocation_stats(result, model, num_periods=6)
        assert stats == {}


class TestAllocationStatsIntegration:
    """
    End-to-end: AnalyticsLayer.compute() populates allocation_stats on MetricsResult.
    Uses the existing _make_stub_backtest_result fixture (SPY always held, all offensive).
    """

    def _run(self) -> MetricsResult:
        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 24, index=idx)
        pr = _make_period_returns([0.01] * 24, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data=price_data)
        model = _make_model()
        return AnalyticsLayer().compute(result, model, _make_run_context())

    def test_allocation_stats_is_not_none(self):
        assert self._run().allocation_stats is not None

    def test_allocation_stats_values_are_allocation_stats(self):
        for v in self._run().allocation_stats.values():
            assert isinstance(v, AllocationStats)

    def test_allocation_stats_offensive_universe_present(self):
        # _make_stub_backtest_result holds all 24 periods as "offensive",
        # so the offensive universe key is always populated.
        # SPY is in chosen_assets but has no period_returns_df column in the stub,
        # so it correctly produces no asset entry — only the universe key appears.
        from tassall.contracts import COL_KEY_OFFENSIVE

        assert COL_KEY_OFFENSIVE in self._run().allocation_stats

    def test_allocation_stats_periods_held_positive(self):
        for v in self._run().allocation_stats.values():
            assert v.periods_held > 0

    def test_allocation_stats_pct_of_periods_in_range(self):
        for v in self._run().allocation_stats.values():
            assert 0.0 < v.pct_of_periods <= 1.0

    def test_allocation_stats_average_loss_nonpositive(self):
        for v in self._run().allocation_stats.values():
            assert v.average_loss <= 0.0


# ===========================================================================
# TestRfHappyPath
# ===========================================================================


class TestRfHappyPath:
    def test_analytics_consumes_contract_rf_returns(self):
        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01, 0.02] * 12, index=idx)
        pr = _make_period_returns([0.01, 0.02] * 12, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data=price_data)
        supplied_rf = pd.Series(0.005, index=idx, name="rf_period_return")
        result.rf_period_returns = supplied_rf

        metrics = AnalyticsLayer().compute(result, _make_model(), _make_run_context())

        expected = _compute_sharpe(pr, supplied_rf, 12.0)
        assert np.isclose(metrics.sharpe, expected)


# ===========================================================================
# TestRunContextFallback
# ===========================================================================


class TestRunContextFallback:
    def test_none_run_context_synthesises_from_model_name(self):
        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 24, index=idx)
        pr = _make_period_returns([0.01] * 24, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        model = _make_model(key="FALLBACK")

        metrics = AnalyticsLayer().compute(result, model)  # no run_context

        assert metrics.run_context is not None
        assert metrics.run_context.run_id == "FALLBACK_Results"


# ===========================================================================
# TestUniverseMetricsNaNBehavior — Decision 7 realignment and skip branches
# ===========================================================================


class TestUniverseMetricsNaNBehavior:
    def _base(self):
        from tassall.contracts import COL_KEY_OFFENSIVE

        idx = _monthly_index(24, start="2000-01-31")
        pv = _make_portfolio_value([0.01] * 24, index=idx)
        pr = _make_period_returns([0.01] * 24, index=idx)
        price_data = _make_price_data(
            ["CASH", "VFINX"], n_daily=800, start="1999-01-01"
        )
        result = _make_stub_backtest_result(pv, pr, price_data)
        rf = _flat_rf(24, 0.001, idx)
        bm = result.period_returns_df["VFINX"]
        return result, rf, bm, COL_KEY_OFFENSIVE

    def test_gapped_column_computed_on_valid_periods_only(self):
        """Decision 7: NaN periods are dropped; metrics compute over the
        surviving returns with rf/benchmark realigned to that index."""
        result, rf, bm, off_key = self._base()
        col = result.period_returns_df[off_key].copy()
        col.iloc[5:9] = np.nan  # 4-period gap
        result.period_returns_df[off_key] = col

        um = _compute_universe_metrics(
            result=result,
            rf_returns=rf,
            bm_period_returns=bm,
            ppy=12.0,
            start_balance=10_000.0,
            run_context=_make_run_context(),
        )

        m = um[off_key]
        assert m.num_periods == 20
        # Stub offensive returns are a constant 0.01 → geometric mean 0.01
        assert np.isclose(m.geometric_mean_period, 0.01, rtol=1e-10)
        assert np.isclose(m.cagr, (1.01**12) - 1, rtol=1e-10)

    def test_column_with_fewer_than_two_valid_periods_skipped(self):
        """Documented behavior: 'skipped below 2 usable periods'."""
        result, rf, bm, off_key = self._base()
        col = result.period_returns_df[off_key].copy()
        col.iloc[:] = np.nan
        col.iloc[0] = 0.01  # exactly one valid period
        result.period_returns_df[off_key] = col

        um = _compute_universe_metrics(
            result=result,
            rf_returns=rf,
            bm_period_returns=bm,
            ppy=12.0,
            start_balance=10_000.0,
            run_context=_make_run_context(),
        )

        assert off_key not in um

    def test_none_period_returns_df_returns_empty_universe_metrics(self):
        result, rf, bm, _ = self._base()
        result.period_returns_df = None
        um = _compute_universe_metrics(
            result=result,
            rf_returns=rf,
            bm_period_returns=bm,
            ppy=12.0,
            start_balance=10_000.0,
            run_context=_make_run_context(),
        )
        assert um == {}

    def test_none_period_returns_df_returns_empty_asset_metrics(self):
        result, rf, bm, _ = self._base()
        result.period_returns_df = None
        am = _compute_asset_metrics(
            result=result,
            rf_returns=rf,
            bm_period_returns=bm,
            bm_ticker="VFINX",
            ppy=12.0,
            start_balance=10_000.0,
            run_context=_make_run_context(),
        )
        assert am == {}


# ===========================================================================
# TestAllocationStatsMultiSlot
# ===========================================================================


class TestAllocationStatsMultiSlot:
    def test_ticker_in_second_slot_counts_as_held(self):
        """chosen.isin([ticker]).any(axis=1) — a ticker held via slot 2 must
        contribute to its held-period mask."""
        from tassall.contracts import COL_KEY_MODEL, LbpConfig, TaaConfig

        n = 4
        idx = _monthly_index(n)
        chosen = pd.DataFrame(
            {
                "final_asset_1": ["SPY", "SPY", "SPY", "SPY"],
                "final_asset_2": [None, "AGG", "AGG", None],
            },
            index=idx,
            dtype=object,
        )
        alloc = AllocationSeries(
            weights=pd.DataFrame({"SPY": [1.0] * n}, index=idx),
            possession=pd.Series(["offensive"] * n, index=idx),
            chosen_assets=chosen,
            chosen_universe_assets={},
            signal_period=pd.Series(idx, index=idx),
        )
        result = BacktestResult(
            portfolio_value=_make_portfolio_value([0.01] * n, index=idx),
            period_returns=_make_period_returns([0.01] * n, index=idx),
            rf_period_returns=pd.Series(0.0, index=idx),
            allocations=alloc,
            price_data=_make_price_data(["CASH", "VFINX"], n_daily=400),
            indicator_data=IndicatorData(by_universe={}, trading_frequency="ME"),
            signal_data=SignalData(by_universe={}, trading_frequency="ME"),
            decision_data=DecisionData(
                decisions=pd.DataFrame(index=idx),
                final_assets=pd.DataFrame(index=idx),
                universe_assets={},
                final_possession=pd.Series(["offensive"] * n, index=idx),
                trading_frequency="ME",
            ),
            period_returns_df=pd.DataFrame(
                {
                    COL_KEY_MODEL: [0.01] * n,
                    "SPY": [0.02] * n,
                    "AGG": [0.01, 0.03, 0.04, 0.02],
                },
                index=idx,
            ),
        )
        model = Model(
            key="TEST",
            description="t",
            strategy="XDM",
            offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
            defensive_tickers=[TickerConfig(ticker="AGG", source="YF")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            benchmark_ticker=TickerConfig(ticker="VFINX", source="YF"),
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )

        stats = _compute_allocation_stats(result, model, num_periods=n)

        assert stats["AGG"].periods_held == 2
        # Held returns are rows 1 and 2: [0.03, 0.04]
        assert np.isclose(stats["AGG"].average_gain, 0.035, rtol=1e-10)
        assert stats["SPY"].periods_held == 4


class TestDrawdownEpisodes:
    def test_rank_dates_and_ties(self):
        idx = _monthly_index(10)
        dates = idx.date
        balances = pd.Series([100, 90, 100, 80, 85, 80, 100, 90, 90, 105], index=idx)
        assert _compute_drawdown_episodes(balances) == (
            DrawdownEpisode(1, dates[3], dates[3], dates[6], -0.2, 1, 3, 4),
            DrawdownEpisode(2, dates[1], dates[1], dates[2], -0.1, 1, 1, 2),
            DrawdownEpisode(3, dates[7], dates[7], dates[9], -0.1, 1, 2, 3),
        )

    @pytest.mark.parametrize("last, trough, length", [(82, 2, 2), (70, 4, 4)])
    def test_unrecovered_with_nested_dip(self, last, trough, length):
        idx = _monthly_index(5)
        balances = pd.Series([100, 95, 75, 85, last], index=idx)
        assert _compute_drawdown_episodes(balances) == (
            DrawdownEpisode(
                1,
                idx[1].date(),
                idx[trough].date(),
                None,
                (balances.iloc[trough] - 100) / 100,
                length,
                None,
                4,
            ),
        )

    def test_first_period_end_sets_first_high(self):
        # The starting balance was 100.
        assert (
            _compute_drawdown_episodes(pd.Series([80, 85, 91], index=_monthly_index(3)))
            == ()
        )

    def test_deepest_ten(self):
        values = [100]
        for loss in range(1, 13):
            values.extend((100 - loss, 100))
        episodes = _compute_drawdown_episodes(
            pd.Series(values, index=_monthly_index(len(values)))
        )
        assert [e.rank for e in episodes] == list(range(1, 11))
        assert np.allclose([e.depth for e in episodes], -np.arange(12, 2, -1) / 100)

    @pytest.mark.parametrize(
        "values, legacy_duration, start, recovery",
        [
            ([100, 100, 80, 120], 3, 3, 4),
            ([100, 90, 100, 80, 120], 4, 4, 5),
            ([100, 80, 100, 101], 3, 2, 3),
            ([100, 80, 100], 2, 2, 3),
        ],
    )
    def test_exact_high_exceptions(self, values, legacy_duration, start, recovery):
        idx = _monthly_index(len(values))
        balances = pd.Series(values, index=idx)
        assert _compute_max_drawdown_start(balances) == idx[1].date()
        assert _compute_max_drawdown_duration(balances) == legacy_duration
        episode = _compute_drawdown_episodes(balances)[0]
        assert episode == DrawdownEpisode(
            1,
            idx[start - 1].date(),
            idx[start - 1].date(),
            idx[recovery - 1].date(),
            -0.2,
            1,
            1,
            2,
        )
        assert episode.trough == _compute_max_drawdown_end(balances)
        assert episode.depth == _compute_max_drawdown(balances)


class TestRollingReturnWindows:
    def test_constant(self):
        returns = pd.Series(0.01, index=_monthly_index(40))
        windows = _compute_rolling_returns(returns)
        assert [w.years for w in windows] == [1, 3]
        for w in windows:
            assert w.series.index.equals(returns.index[12 * w.years - 1 :])
            assert np.allclose(w.series, 1.01**12 - 1)
            assert np.allclose([w.average, w.high, w.low], 1.01**12 - 1)
        assert np.isclose(windows[1].series.iloc[0], np.cbrt(1.01**36) - 1)

    def test_distinct_windows(self):
        returns = pd.Series(np.arange(14) / 100, index=_monthly_index(14))
        (w,) = _compute_rolling_returns(returns)
        expected = np.array(
            [(1 + returns.iloc[i : i + 12]).prod() - 1 for i in range(3)]
        )
        assert len(set(expected)) == 3
        assert np.allclose(w.series, expected)
        balances = 1000 * (1 + returns).cumprod()
        assert np.isclose(w.series.iloc[0], balances.iloc[11] / 1000 - 1)
        assert np.allclose(
            [w.average, w.high, w.low],
            [expected.mean(), expected.max(), expected.min()],
        )

    def test_window_boundaries(self):
        returns = pd.Series(0.005, index=_monthly_index(182))
        windows = _compute_rolling_returns(returns)
        assert [w.years for w in windows] == [1, 3, 5, 7, 10, 15]
        for w in windows:
            assert w.series.index.equals(returns.index[12 * w.years - 1 :])
        assert len(_compute_rolling_returns(returns.iloc[:12])[0].series) == 1
        assert _compute_rolling_returns(returns.iloc[:11]) == ()


class TestUpDownMarkets:
    def test_shared_groups(self):
        bench = pd.Series([0.0, 0.02, -0.01, -0.04])
        model = pd.Series([0.01, 0.02, -0.02, -0.01])
        up, down, all_periods = _compute_up_down_markets(
            pd.DataFrame(dict(portfolio=model, benchmark=bench))
        )
        assert (up.market, up.periods, up.periods_ahead, up.share_ahead) == (
            "up",
            2,
            1,
            0.5,
        )
        assert (down.market, down.periods, down.periods_ahead, down.share_ahead) == (
            "down",
            2,
            1,
            0.5,
        )
        assert (
            all_periods.market,
            all_periods.periods,
            all_periods.periods_ahead,
            all_periods.share_ahead,
        ) == ("all", 4, 2, 0.5)
        assert np.allclose(
            [
                up.average_active_return,
                down.average_active_return,
                all_periods.average_active_return,
            ],
            [0.005, 0.01, 0.0075],
        )

    def test_missing_group_and_empty_frame(self):
        idx = _monthly_index(2)
        model = pd.Series([0.01, 0.03], index=idx)
        bench = pd.Series(0.0, index=idx)
        up, down, total = _compute_up_down_markets(
            _align_benchmark_frame(model, bench, bench)
        )
        assert down == UpDownMarketRow("down", 0, 0, None, None)
        assert up == UpDownMarketRow("up", 2, 2, 1.0, 0.02)
        assert total == UpDownMarketRow("all", 2, 2, 1.0, 0.02)
        missing = bench.iloc[:0]
        frame = _align_benchmark_frame(model, missing, bench)
        assert frame.empty
        assert _compute_up_down_markets(frame) is None
        assert _compute_active_series(False, model, missing, bench) == (None, None)


@pytest.mark.parametrize(
    "freq, valid", [("ME", 33), ("ME", 1), ("W-FRI", 40), ("D", 40), ("MS", 40)]
)
def test_top_level_report_figures(freq, valid):
    idx = pd.date_range("2001-01-01", periods=40, freq=freq)
    values = pd.Series([100, 95, 80, 97] + list(range(101, 137)), index=idx)
    returns = values.pct_change().fillna(0.0)
    result = _make_stub_backtest_result(values, returns, trading_frequency=freq)
    result.rf_period_returns = pd.Series(0.0, index=idx)
    bench = "VFINX"
    for frame in (result.period_returns_df, result.portfolio_values_df):
        frame.loc[idx[: 40 - valid], bench] = np.nan
    metrics = AnalyticsLayer().compute(result, _make_model(trading_frequency=freq))
    bm = metrics.benchmark_metrics
    top = metrics.drawdown_episodes[0]
    assert top.start == metrics.max_drawdown_start == idx[1].date()
    assert top.trough == metrics.max_drawdown_end == idx[2].date()
    assert top.depth == metrics.max_drawdown == -0.2
    assert top.underwater == metrics.max_drawdown_duration == 4
    assert top.length == 2
    assert bm.drawdown_episodes is not None and bm.up_down_markets is None
    if freq == "ME":
        assert [w.years for w in metrics.rolling_returns] == [1, 3]
        assert [w.years for w in bm.rolling_returns] == ([1] if valid >= 12 else [])
        if valid >= 12:
            assert bm.rolling_returns[0].series.index.equals(idx[-valid:][11:])
    else:
        assert metrics.rolling_returns is None and bm.rolling_returns is None
    total = metrics.up_down_markets[2]
    active = metrics.active_period_returns
    assert total.periods == len(active) == valid
    assert total.periods_ahead == (active > 0).sum()
    assert np.isclose(total.average_active_return, active.mean())
    assert metrics.universe_metrics
    assert bool(metrics.asset_metrics) == (valid >= 2)
    for spoke in (*metrics.universe_metrics.values(), *metrics.asset_metrics.values()):
        assert (
            spoke.drawdown_episodes
            is spoke.rolling_returns
            is spoke.up_down_markets
            is None
        )


def _blend_case(labels):
    model = _make_trades_model(date(2026, 12, 31))
    run = SleeveRun(
        "choice.ini",
        replace(model, name="Choice"),
        _signal_result(pd.DatetimeIndex(labels)),
    )
    host = replace(
        model,
        strategy="PORTFOLIO",
        taa_config=None,
        portfolio_config=PortfolioConfig([100]),
        tickers=[TickerConfig(run.reference, "MODEL")],
    )
    return host, run


@pytest.mark.parametrize(
    "as_of,labels,final_end,current_end,final,current,open_run",
    [
        (
            "2026-12-16",
            ["2026-11-30", "2026-12-31"],
            "2026-11-30",
            "2026-12-31",
            True,
            True,
            True,
        ),
        ("2026-10-31", ["2026-10-31"], "2026-10-31", "2026-11-30", True, False, True),
        ("2026-10-31", ["2026-10-31"], "2026-10-31", "2026-11-30", True, False, False),
        ("2026-11-02", ["2026-10-31"], "2026-10-31", "2026-11-30", True, False, True),
        ("2026-12-16", ["2026-10-31"], "2026-11-30", "2026-12-31", False, False, True),
        ("2026-12-16", ["2026-12-31"], "2026-11-30", "2026-12-31", False, True, True),
        ("2026-12-16", ["2027-01-31"], "2026-11-30", "2026-12-31", False, False, True),
    ],
)
def test_blend_matches_only_started_decision_labels(
    as_of, labels, final_end, current_end, final, current, open_run
):
    host, run = _blend_case(labels)
    signals = _build_blend_signals(
        replace(host, open_run=open_run), [run], date.fromisoformat(as_of)
    )
    assert signals.final_end == date.fromisoformat(final_end)
    assert (
        signals.final_target == signals.current_end == date.fromisoformat(current_end)
    )
    assert (
        signals.current_target
        == (pd.Timestamp(current_end) + pd.offsets.MonthEnd()).date()
    )
    assert signals.is_finished == (as_of == final_end)
    assert signals.is_upcoming == (signals.is_finished and open_run)
    (row,) = signals.sleeves
    assert row.kind == "signal"
    assert (row.final is not None) == final and (row.current is not None) == current
    if final:
        assert row.final.is_started and row.final.period_end == signals.final_end
    if current:
        assert row.current.is_started and row.current.period_end == signals.current_end


def test_blend_rows_and_gate():
    host, run = _blend_case(["2026-11-30"])
    others = [
        replace(
            run,
            reference=key,
            model=replace(run.model, key=key, name="", strategy=key, taa_config=None),
        )
        for key in ("ASSET", "PORTFOLIO")
    ]
    weekly = replace(
        run, reference="weekly", model=replace(run.model, trading_frequency="W-FRI")
    )
    empty = replace(
        run,
        reference="empty",
        result=replace(run.result, indicator_data=IndicatorData({}, "ME")),
    )
    refs = [run.reference, "CASH", "ASSET", "PORTFOLIO", "weekly", "missing", "empty"]
    host = replace(
        host,
        tickers=[TickerConfig(r, "CSV" if r == "CASH" else "MODEL") for r in refs],
        portfolio_config=PortfolioConfig([40, 10, 10, 10, 10, 10, 10]),
        benchmark_ticker=host.tickers[0],
    )
    runs = [run, weekly, empty, *others]
    today = date(2026, 11, 30)
    rows = _build_blend_signals(host, runs, today).sleeves
    assert [r.reference for r in rows] == refs
    assert [r.weight for r in rows] == host.portfolio_config.weights
    assert [r.kind for r in rows] == [
        "signal",
        "fixed",
        "fixed",
        "fixed",
        "tactical",
        "tactical",
        "tactical",
    ]
    assert rows[2].name == "ASSET"
    assert [rows[i].name for i in (0, 1, 5)] == ["Choice", "CASH", "missing"]
    for other in (
        replace(host, strategy="ASSET"),
        replace(host, trading_frequency="W-FRI"),
        replace(host, portfolio_config=PortfolioConfig([100])),
        replace(
            host,
            tickers=[TickerConfig("CASH", "CSV")],
            portfolio_config=PortfolioConfig([100]),
        ),
    ):
        assert _build_blend_signals(other, runs, today) is None
    assert _build_blend_signals(host, [weekly, empty, *others], today) is None


def test_shared_blend_price_dates():
    host, run = _blend_case(["2020-03-31"])
    period = _build_blend_signals(host, [run], date(2020, 3, 15)).sleeves[0].current
    stamp = date(2020, 3, 13)
    period = replace(period, prices_through=stamp, prices_ahead=False)
    for current in (True, False):
        assert _shared_prices_through([period, period], current=current) == stamp
        for stamps in (
            [],
            [period, replace(period, prices_through=None)],
            [period, replace(period, prices_through=date(2020, 3, 12))],
        ):
            assert _shared_prices_through(stamps, current=current) is None
    assert (
        _shared_prices_through(
            [period, replace(period, prices_ahead=True)], current=True
        )
        is None
    )


def _calculator_case():
    index = pd.date_range("2026-10-31", periods=2, freq="ME")
    host, seed = _blend_case(index)
    holdings = [
        (["VEU"], ["SPY"]),
        (["VEU", "SPY"], ["VEU", "SPY"]),
        (["TLT"], ["TLT"]),
        (["QQQ"], ["DBC"]),
    ]
    runs = []
    for name, (held, target) in zip("ABCD", holdings, strict=True):
        result = _signal_result(index)
        result.decision_data.final_assets = pd.DataFrame([held, target], index=index)
        runs.append(
            replace(
                seed,
                reference=name,
                model=replace(seed.model, name=name),
                result=result,
            )
        )
    host = replace(
        host,
        tickers=[TickerConfig(r.reference, "MODEL") for r in runs],
        portfolio_config=PortfolioConfig([50, 20, 20, 10]),
    )
    signals = _build_blend_signals(host, runs, index[-1].date())
    result = _signal_result(index)
    result.allocations.closing_weights = pd.DataFrame(
        [[0.512, 0.196, 0.201, 0.091]], index=index[-1:], columns=list("ABCD")
    )
    result.allocations.rebalance_due = pd.Series(
        True, index=[pd.Timestamp(signals.final_target)]
    )
    return result, host, runs, signals


def test_blend_calculator_worked_example():
    card = _build_blend_allocation(*_calculator_case())
    assert card.blocked_reason is None and card.rebalance_due
    assert [r.fund for r in card.funds] == ["SPY", "VEU", "TLT", "DBC", "QQQ"]
    assert np.allclose(
        [r.target_weight for r in card.funds], [0.60, 0.10, 0.20, 0.10, 0]
    )
    assert np.allclose(
        [r.expected_weight for r in card.funds if r.held], [0.098, 0.610, 0.201, 0.091]
    )
    assert card.funds[3].expected_weight is None and card.funds[3].moves == (
        ("DBC", 1.0),
    )
    assert card.funds[4].moves == (("DBC", 1.0),)
    veu = card.funds[1]
    assert [name for name, _ in veu.owners] == ["A", "B"]
    assert np.allclose(
        list(dict(veu.moves).values()),
        [0.512 / 0.610, 0.098 / 0.610],
        atol=1e-12,
        rtol=0,
    )
    assert [s.changed for s in card.sleeves] == [True, False, False, True]
    assert np.allclose([sum(dict(r.moves).values()) for r in card.funds], 1)


@pytest.mark.parametrize(
    "reason,month",
    [
        ("unsupported_weights", None),
        ("membership", None),
        ("no_weights", 11),
        ("no_schedule", 12),
        ("no_run", None),
        ("nested_blend", None),
        ("not_monthly", None),
        ("waiting", None),
        ("no_signal", 11),
        ("no_signal", 10),
        ("no_holding", 12),
        ("no_holding", 11),
    ],
)
def test_calculator_block_details(reason, month):
    result, host, runs, signals = _calculator_case()
    row, *others = signals.sleeves
    prev = pd.Timestamp("2026-10-31")
    if reason == "unsupported_weights":
        row = replace(row, weight=-1)
    elif reason == "membership":
        host.tickers[0] = replace(host.tickers[0], membership=((prev.date(), None),))
    elif reason == "no_weights":
        result.allocations.closing_weights.loc[:, "A"] = np.nan
    elif reason == "no_schedule":
        result.allocations.rebalance_due = None
    elif reason == "no_run":
        runs.pop(0)
    elif reason == "nested_blend":
        runs[0] = replace(runs[0], model=replace(runs[0].model, strategy="PORTFOLIO"))
    elif reason == "not_monthly":
        row = replace(row, kind="tactical")
    elif reason == "waiting":
        others[0] = replace(
            others[0], final=replace(others[0].final, awaiting=("LATE",))
        )
        runs[0].result.decision_data.final_possession.loc[prev] = np.nan
    elif reason == "no_signal" and month == 11:
        row = replace(row, final=None)
    elif reason == "no_signal":
        runs[0].result.decision_data.final_possession = pd.Series(dtype=object)
    elif month == 12:
        row = replace(row, final=replace(row.final, holdings=()))
    else:
        runs[0].result.decision_data.final_assets.loc[prev] = None
    card = _build_blend_allocation(
        result, host, runs, replace(signals, sleeves=(row, *others))
    )
    assert card.blocked_reason == reason and card.funds == card.sleeves == ()
    assert (card.blocked_month.month if card.blocked_month else None) == month
    host_reasons = {"unsupported_weights", "membership", "no_weights", "no_schedule"}
    sleeve = None if reason in host_reasons else "B" if reason == "waiting" else "A"
    assert card.blocked_sleeve == sleeve
    assert card.blocked_tickers == (("LATE",) if reason == "waiting" else ())
    assert (card.rebalance_due, card.prices_basis, card.prices_through) == (
        False,
        "none",
        None,
    )


def test_calculator_fixed_sleeves_and_zero_weight_price_scope():
    result, host, runs, signals = _calculator_case()
    a, b, c, d = signals.sleeves
    day = date(2026, 11, 27)
    a = replace(a, weight=70, final=replace(a.final, prices_through=day))
    b = replace(b, weight=0, final=None)
    c = replace(c, kind="fixed", final=None)
    d = replace(d, kind="fixed", final=None)
    host.tickers[2] = TickerConfig("C", "CSV")
    runs[3] = replace(
        runs[3],
        model=replace(
            runs[3].model,
            strategy="ASSET",
            tickers=[TickerConfig("FIXED", "CSV")],
            trade_execution="next_close",
        ),
    )
    signals = replace(signals, sleeves=(a, b, c, d))
    result.allocations.closing_weights.loc[:, list("ABCD")] = [0.7, 0, 0.2, 0.1]
    card = _build_blend_allocation(result, host, runs, signals)
    assert (card.prices_basis, card.prices_through) == ("shared", day)
    assert [s.name for s in card.sleeves] == ["A", "C", "D"]
    assert (
        card.sleeves[-1].held == ("FIXED",)
        and card.sleeves[-1].execution == "next_close"
    )
    assert card.sleeves[-2].held == ("C",)
    result.allocations.closing_weights.loc[:, "B"] = np.nan
    assert (
        _build_blend_allocation(result, host, runs, signals).blocked_reason
        == "no_weights"
    )


@pytest.mark.parametrize(
    "last_day,zero,basis",
    [
        (date(2026, 11, 27), False, "shared"),
        (date(2026, 11, 25), False, "mixed"),
        (None, False, "mixed"),
        (date(2026, 11, 25), True, "shared"),
    ],
)
def test_calculator_price_day_uses_included_signals(last_day, zero, basis):
    result, host, runs, signals = _calculator_case()
    day = date(2026, 11, 27)
    rows = [
        replace(row, final=replace(row.final, prices_through=day))
        for row in signals.sleeves
    ]
    rows[0] = replace(
        rows[0],
        weight=0 if zero else 50,
        final=replace(rows[0].final, prices_through=last_day),
    )
    if zero:
        rows[1] = replace(rows[1], weight=70)
        result.allocations.closing_weights.loc[:, list("ABCD")] = [0, 0.7, 0.2, 0.1]
    card = _build_blend_allocation(
        result, host, runs, replace(signals, sleeves=tuple(rows))
    )
    assert (card.prices_basis, card.prices_through) == (
        basis,
        day if basis == "shared" else None,
    )


def test_shared_balance_pools_changed_sleeves_and_preserves_unchanged():
    result, host, runs, signals = _calculator_case()
    previous = pd.Timestamp("2026-10-31")
    runs[2].result.decision_data.final_assets.at[previous, 0] = "VEU"
    card = _build_blend_allocation(result, host, runs, signals)
    veu = next(row for row in card.funds if row.fund == "VEU")
    assert [name for name, _ in veu.owners] == ["A", "B", "C"]
    assert np.allclose(
        [w for _, w in veu.owners], np.array([0.512, 0.098, 0.201]) / 0.811
    )
    assert set(dict(veu.moves)) == {"VEU", "SPY", "TLT"}
    assert np.allclose(
        [dict(veu.moves)[fund] for fund in ("SPY", "VEU", "TLT")],
        np.array([0.512, 0.098, 0.201]) / 0.811,
    )
    rows = list(signals.sleeves)
    for i in (0, 2):
        rows[i] = replace(
            rows[i], final=replace(rows[i].final, holdings=(("VEU", 1.0),))
        )
    card = _build_blend_allocation(
        result, host, runs, replace(signals, sleeves=tuple(rows))
    )
    veu = next(row for row in card.funds if row.fund == "VEU")
    assert veu.owners == () and veu.moves == (("VEU", 1.0),)
    rows[1] = replace(
        rows[1], final=replace(rows[1].final, holdings=(("SPY", 0.5), ("NEW", 0.5)))
    )
    card = _build_blend_allocation(
        result, host, runs, replace(signals, sleeves=tuple(rows))
    )
    spy = next(row for row in card.funds if row.fund == "SPY")
    assert spy.moves == (("SPY", 0.5), ("NEW", 0.5))


def test_calculator_with_only_fixed_included_holdings_has_no_price_day():
    result, host, runs, signals = _calculator_case()
    a, *fixed = signals.sleeves
    host.tickers[1:] = [TickerConfig(row.reference, "CSV") for row in fixed]
    rows = (
        replace(a, weight=0),
        *(
            replace(row, kind="fixed", weight=w, final=None)
            for row, w in zip(fixed, [60, 30, 10], strict=True)
        ),
    )
    result.allocations.closing_weights.loc[:, list("ABCD")] = [0, 0.6, 0.3, 0.1]
    card = _build_blend_allocation(result, host, runs, replace(signals, sleeves=rows))
    assert card.prices_basis == "none" and card.prices_through is None
    assert [row.fund for row in card.funds] == ["B", "C", "D"]
    host.portfolio_config = PortfolioConfig([])
    assert _build_blend_signals(host, runs, signals.final_end) is None


def test_calculator_sleeve_rows_months_and_schedule_flag():
    result, host, runs, signals = _calculator_case()
    result.allocations.rebalance_due.iloc[:] = False
    runs[0] = replace(
        runs[0], model=replace(runs[0].model, trade_execution="next_close")
    )
    card = _build_blend_allocation(result, host, runs, signals)
    assert card.blocked_reason is None and not card.rebalance_due
    assert (card.balance_end, card.target_end) == (
        date(2026, 11, 30),
        date(2026, 12, 31),
    )
    assert card.sleeves == (
        SleeveMove("A", 50, "next_close", ("VEU",), ("SPY",), True),
        SleeveMove("B", 20, "signal_close", ("VEU", "SPY"), ("VEU", "SPY"), False),
        SleeveMove("C", 20, "signal_close", ("TLT",), ("TLT",), False),
        SleeveMove("D", 10, "signal_close", ("QQQ",), ("DBC",), True),
    )
    assert [row.held for row in card.funds] == [True, True, True, False, True]
    assert signals.allocation is None


@pytest.mark.parametrize("case", ["no_frame", "no_row", "zero_share", "no_label"])
def test_calculator_tells_missing_weights_from_a_missing_schedule(case):
    result, host, runs, signals = _calculator_case()
    allocations = result.allocations
    if case == "no_frame":
        allocations.closing_weights = None
    elif case == "no_row":
        allocations.closing_weights.index = [pd.Timestamp("2026-10-31")]
    elif case == "zero_share":
        allocations.closing_weights.loc[:, "D"] = 0.0
    else:
        allocations.rebalance_due.index = [pd.Timestamp("2026-11-30")]
    card = _build_blend_allocation(result, host, runs, signals)
    expected = (
        ("no_schedule", date(2026, 12, 31))
        if case == "no_label"
        else ("no_weights", date(2026, 11, 30))
    )
    assert (card.blocked_reason, card.blocked_month) == expected
    assert card.blocked_sleeve is None


def test_calculator_leaves_out_a_zero_weight_sleeve_that_shares_a_fund():
    result, host, runs, signals = _calculator_case()
    a, b, c, d = signals.sleeves
    rows = (replace(a, weight=70), replace(b, weight=0, final=None), c, d)
    result.allocations.closing_weights.loc[:, list("ABCD")] = [0.7, 0, 0.2, 0.1]
    card = _build_blend_allocation(result, host, runs, replace(signals, sleeves=rows))
    assert card.blocked_reason is None
    assert [s.name for s in card.sleeves] == ["A", "C", "D"]
    assert [row.fund for row in card.funds] == ["SPY", "TLT", "DBC", "VEU", "QQQ"]
    veu = card.funds[3]
    assert veu.owners == () and veu.moves == (("SPY", 1.0),)
    assert np.isclose(veu.expected_weight, 0.7) and veu.target_weight == 0.0
    assert np.isclose(sum(row.target_weight for row in card.funds), 1)


def test_calculator_names_the_first_blocked_sleeve_in_ticker_order():
    result, host, runs, signals = _calculator_case()
    a, b, c, d = signals.sleeves
    rows = (a, b, replace(c, final=None), replace(d, final=None))
    card = _build_blend_allocation(result, host, runs, replace(signals, sleeves=rows))
    assert (card.blocked_reason, card.blocked_sleeve) == ("no_signal", "C")
