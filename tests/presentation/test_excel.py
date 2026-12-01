"""
test_excel.py — Presentation layer Excel test suite.

## Test classes

  TestSummaryDateFmt            — date decoration precedence
  TestBuildSummaryRow           — correct fields, benchmark handling
  TestHubColumnWidths           — fixed summary metric widths for both ticker paths
  TestBuildMetricsTable         — all fields present, section markers, N/A for benchmark
  TestBuildAnnualHubTable       — year range, columns, compound correctness, no Drawdown
  TestBuildMonthlyHubTable      — long format, column set, cumulative/compound correctness
  TestBuildMonthlyHubTableTicker— optional Ticker provenance column
  TestBuildParametersTable      — section headers, key rows, value types
  TestOutputPath                — filename from run_id, exact fallback pattern
  TestExcelFileOutput           — file created, correct name, hub sheet names, valid xlsx
  TestEdgeCases                 — no benchmark, single period, missing col_key
  TestPossessionTickerOrder     — rf-first ordered, deduplicated ticker layout
  TestBuildPossessionTable      — T₀ row semantics, trimming, columns, scores
  TestWritePossessionSignalsSheet — signal tab presence, position, None guard
  TestBuildRoleSignalsTable     — role-tab scores, pick slots, shared T0 index
  TestWriteRoleSignalsSheets    — role sheets, fallback lines, per-universe CF
  TestHubChartSourceLayouts     — per-series source-sheet chart columns/rows
  TestModelWinnerFormulas       — Model-anchored CF letters, offset, gating
  TestResolveTickerSeries       — backfill provenance series per tab type
  TestWriteBatchSummary         — summary workbook, column order, colour scales
  TestRiskFreeTickerTabGating   — rf tab shown/hidden by mode + keep-guard

## Conventions

  - Build minimal synthetic BacktestResult / MetricsResult in helpers.
  - No round-trip reads of rendered cell values — assert on data being written.
  - np.isclose() for float comparisons.
  - One class per logical group.
  - TDM golden constants used for spot-checks where applicable.
"""

from __future__ import annotations

import tempfile
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
    RESULT_WORKSHEET_NAMES,
    AllocationSeries,
    AllocationStats,
    AssetLeadingShortfall,
    BacktestResult,
    CoverageGap,
    CurrentModelSignal,
    DecisionData,
    IndicatorData,
    LbpConfig,
    MetricsResult,
    Model,
    ModelTrade,
    ModelTradesReport,
    PortfolioConfig,
    PriceData,
    RunContext,
    RunSummaryRecord,
    SignalContextTable,
    SignalData,
    SignalScoreRow,
    TaaConfig,
    TickerConfig,
    Universe,
)
from tassall.indicators.indicators import IndicatorLayer
from tassall.presentation.excel import (
    _BATCH_CF_DIRECTIONS,
    _BATCH_CURR_COLS,
    _BATCH_INT_COLS,
    _BATCH_NEUTRAL_PCT_COLS,
    _BATCH_PCT_COLS,
    _BATCH_RATIO_COLS,
    _BATCH_SUMMARY_COLS,
    _METRIC_NEUTRAL_PCT_METRICS,
    _METRIC_PCT_METRICS,
    _SUMMARY_COLS,
    _SUMMARY_NEUTRAL_PCT_COLS,
    _SUMMARY_PCT_COLS,
    ExcelPresenter,
    _add_table,
    _apply_batch_3color_scale,
    _benchmark_display,
    _compute_winner_formula,
    _format_holding_cell,
    _format_role_signal_sheet,
    _hub_chart_series_specs,
    _join_slot_labels,
    _label_column_width,
    _model_display,
    _ModelTabLayout,
    _monthly_ticker_width,
    _output_path,
    _possession_ticker_order,
    _resolve_possession_series,
    _resolve_ticker_series,
    _safe_table_columns,
    _set_hub_column_widths,
    _summary_date_fmt,
    _tab_display,
    _write_hub_charts,
    _write_metric_cell,
    _write_metrics_left_table,
    _write_summary_cell,
    _write_summary_section,
    build_allocation_table,
    build_annual_hub_table,
    build_metrics_table,
    build_monthly_hub_table,
    build_parameters_table,
    build_possession_table,
    build_role_signals_table,
    build_summary_row,
    format_effective_window,
    write_batch_summary,
    write_hub_sheet,
)

# ===========================================================================
# Shared helpers
# ===========================================================================

_TDM_CAGR = 0.1024
_TDM_SHARPE = 0.68
_TDM_SORTINO = 1.02
_TDM_MAX_DD = -0.2107
_TDM_STDEV = 0.1246
_TDM_BEST_YEAR = 0.2987
_TDM_WORST_YEAR = -0.1827
_TDM_CORR = 0.74
_TDM_PERIODS = 338
_TDM_START_BAL = 10_000.0
_TDM_END_BAL = 155_759.0

_STYLES = {"exception_date": "EXC", "warn_bg": "WARN", "bad_bold": "BAD"}

_EXPECTED_READ_ME_CONTENT = (
    (
        "Model",
        "The main results tab. Shows a performance summary comparing the model "
        "to its benchmark, annual and monthly returns in a long-format table, "
        "and return charts. Active Return columns and charts show this tab's "
        "return minus the benchmark's over the periods both have data; on the "
        "Active Returns chart each bar is green when the benchmark was up that "
        "period and red when it was down.",
    ),
    (
        "Parameters",
        "Lists the model's configuration: strategy type, simulation dates, "
        "universe compositions, lookback period settings, decision parameters, "
        "and reference tickers.",
    ),
    (
        "Metrics",
        "Side-by-side strategy vs benchmark statistics (CAGR, max drawdown, "
        "Sharpe, Sortino, Ulcer Performance Index, and others), plus an asset "
        "and universe allocation summary showing how often each asset was held.",
    ),
    (
        "Trades",
        "A log of every trade the model made: dates, assets moved in and out, "
        "returns per holding period, and the current signal at the end of the run.",
    ),
    (
        "Possession Signals",
        "The lookback indicator scores that determine which universe (offensive "
        "or defensive) the model is in at each period. Shows per-ticker scores, "
        "the composite possession signal, and the resulting asset signal.",
    ),
    (
        "Offensive Signals",
        "The lookback indicator scores for each offensive asset at each period. "
        "Shows the raw scores that drive asset selection within the offensive "
        "universe.",
    ),
    (
        "Defensive Signals",
        "The lookback indicator scores for each defensive asset at each period. "
        "Shows the raw scores that drive asset selection within the defensive "
        "universe.",
    ),
    (
        "Offensive",
        "Performance results for the offensive universe as a whole: summary "
        "statistics, annual and monthly returns, and charts - the same layout as "
        "the Model tab but scoped to offensive periods.",
    ),
    (
        "Defensive",
        "Performance results for the defensive universe as a whole: summary "
        "statistics, annual and monthly returns, and charts - the same layout as "
        "the Model tab but scoped to defensive periods.",
    ),
)

_EXPECTED_READ_ME_ASSET_TABS_INCLUDED = (
    "Asset tabs",
    "The remaining tabs show the same performance view for each individual "
    "asset in the model's universes, plus the risk-free asset when applicable.",
)

_EXPECTED_READ_ME_ASSET_TABS_OMITTED = (
    "Asset tabs",
    "Per-asset performance tabs are omitted by default to keep the workbook "
    "small. The benchmark tab is still included because the Model, Offensive "
    "and Defensive charts read from it, and the risk-free tab is retained when "
    "its usual rule applies. Re-run with --excel-results-with-assets to include "
    "a performance tab for every asset in the model's universes.",
)


def _monthly_index(n: int, start: str = "1998-01-31") -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_portfolio_value(
    n: int = 12, start_balance: float = 10_000.0, start: str = "1998-01-31"
) -> pd.Series:
    idx = _monthly_index(n, start=start)
    monthly_ret = 0.008
    pv = start_balance * pd.Series(
        [(1 + monthly_ret) ** (i + 1) for i in range(n)], index=idx
    )
    pv.name = "portfolio_value"
    return pv


def _make_period_returns(n: int = 12, start: str = "1998-01-31") -> pd.Series:
    idx = _monthly_index(n, start=start)
    rets = pd.Series([0.008] * n, index=idx, name="period_return")
    return rets


def _make_price_data(
    tickers: list[str], n_daily: int = 300, start: str = "1997-01-01"
) -> PriceData:
    daily_idx = pd.date_range(start=start, periods=n_daily, freq="B")
    prices = pd.DataFrame(
        {t: [100.0 * (1.001**i) for i in range(n_daily)] for t in tickers},
        index=daily_idx,
    )
    returns = prices.pct_change().fillna(0.0)
    avail = pd.DataFrame(True, index=daily_idx, columns=tickers)
    return PriceData(
        prices=prices,
        returns=returns,
        availability=avail,
        date_range=(daily_idx[0].date(), daily_idx[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


def _make_allocation(
    tickers: list[str], n: int, start: str = "1998-01-31"
) -> AllocationSeries:
    idx = _monthly_index(n, start=start)
    weights = pd.DataFrame({t: 1.0 / len(tickers) for t in tickers}, index=idx)
    poss = pd.Series(["offensive"] * n, index=idx, name="possession")
    chosen = pd.DataFrame({"final_asset_1": [tickers[0]] * n}, index=idx)
    sigp = pd.Series(idx, index=idx, name="signal_period")
    return AllocationSeries(
        weights=weights,
        possession=poss,
        chosen_assets=chosen,
        chosen_universe_assets={
            "offensive": pd.DataFrame({"next_asset_1": [tickers[0]] * n}, index=idx),
            "defensive": pd.DataFrame({"next_asset_1": [tickers[-1]] * n}, index=idx),
        },
        signal_period=sigp,
    )


def _make_signal_data(n: int, start: str = "1998-01-31") -> SignalData:
    idx = _monthly_index(n, start=start)
    poss = pd.DataFrame({"next_possession": ["offensive"] * n}, index=idx)
    off = pd.DataFrame({"next_asset_1": ["SPY"] * n}, index=idx)
    deff = pd.DataFrame({"next_asset_1": ["AGG"] * n}, index=idx)
    return SignalData(
        by_universe={"possession": poss, "offensive": off, "defensive": deff},
        trading_frequency="ME",
    )


def _make_decision_data(n: int, start: str = "1998-01-31") -> DecisionData:
    idx = _monthly_index(n, start=start)
    dec = pd.DataFrame(
        {
            "signal_reason": ["best_asset"] * n,
            "final_reason": ["best_asset"] * n,
            "overridden": [False] * n,
            "override_cause": [None] * n,
        },
        index=idx,
    )
    assets = pd.DataFrame({"final_asset_1": ["SPY"] * n}, index=idx)
    poss = pd.Series(["offensive"] * n, index=idx)
    return DecisionData(
        decisions=dec,
        final_assets=assets,
        universe_assets={
            "offensive": pd.DataFrame({"next_asset_1": ["SPY"] * n}, index=idx),
            "defensive": pd.DataFrame({"next_asset_1": ["AGG"] * n}, index=idx),
        },
        final_possession=poss,
        trading_frequency="ME",
    )


def _make_indicator_data(
    n: int,
    start: str = "1997-12-31",
    tickers: list[str] | None = None,
) -> IndicatorData:
    """
    Build a minimal IndicatorData with a production-shaped MultiIndex
    (ticker, "lbp_score") column structure for the possession universe.

    The index starts one period before the live period (T₀) so that
    build_possession_table() has the pre-period warmup row available.

    tickers defaults to ["VFINX", "VBMFX"] to match the default _make_model().
    """
    tickers = tickers or ["VFINX", "VBMFX"]
    idx = _monthly_index(n, start=start)
    mi = pd.MultiIndex.from_product(
        [tickers, ["lbp_score"]], names=["ticker", "indicator"]
    )
    df = pd.DataFrame(0.10, index=idx, columns=mi)
    return IndicatorData(
        by_universe={"possession": df},
        trading_frequency="ME",
    )


def _make_indicator_frame(
    index: pd.DatetimeIndex, scores: dict[str, float]
) -> pd.DataFrame:
    """Return a production-shaped single-indicator universe frame."""
    columns = pd.MultiIndex.from_product(
        [list(scores), ["lbp_score"]], names=["ticker", "indicator"]
    )
    return pd.DataFrame(
        [[scores[ticker] for ticker in scores]] * len(index),
        index=index,
        columns=columns,
    )


def _make_run_context(run_id: str = "Test_Model_Results_20260319T120000") -> RunContext:
    from datetime import datetime

    return RunContext(run_id=run_id, timestamp=datetime(2026, 3, 19, 12, 0, 0))


def _fixture_benchmark_returns(n: int) -> pd.Series:
    """Mixed-sign benchmark returns with a repeated missing period."""
    values = np.resize(np.array([0.007, -0.004, np.nan, 0.003]), n)
    return pd.Series(values, index=_monthly_index(n), dtype=float)


def _make_model(name: str = "Test Model", weighting: str = "PERF") -> Model:
    return Model(
        name=name,
        description="Test model for unit tests",
        strategy="XDM",
        start_date=date(1998, 1, 1),
        end_date=date(2026, 2, 28),
        start_balance=_TDM_START_BAL,
        offensive_tickers=[TickerConfig(ticker="VFINX", source="YF")],
        defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(
                lengths=[12], units=["M"], weights=[100], weighting=weighting
            )
        ),
    )


def _make_metrics(
    model_name: str = "Test Model",
    n: int = 12,
    with_benchmark: bool = True,
    run_id: str = "Test_Model_Results_20260319T120000",
) -> MetricsResult:
    """Build a minimal MetricsResult with plausible values."""
    model_returns = pd.Series(0.008, index=_monthly_index(n), dtype=float)
    benchmark_returns = _fixture_benchmark_returns(n)
    shared = pd.concat([model_returns, benchmark_returns], axis=1).dropna()
    active_period_returns = shared.iloc[:, 0] - shared.iloc[:, 1]
    annual_model = (1 + shared.iloc[:, 0]).resample("YE").prod() - 1
    annual_benchmark = (1 + shared.iloc[:, 1]).resample("YE").prod() - 1
    active_annual_returns = {
        int(ts.year): float(value)
        for ts, value in (annual_model - annual_benchmark).items()
    }

    def _m(name: str, is_bm: bool = False) -> MetricsResult:
        return MetricsResult(
            model_name=name,
            run_context=_make_run_context(run_id=run_id),
            cagr=_TDM_CAGR if not is_bm else 0.09,
            total_return=(_TDM_END_BAL / _TDM_START_BAL - 1) if not is_bm else 10.45,
            simple_return=2.5,
            arithmetic_mean_period=0.0088,
            arithmetic_mean_annual=0.1109,
            sharpe=_TDM_SHARPE if not is_bm else 0.51,
            sortino=_TDM_SORTINO if not is_bm else 0.73,
            calmar_ratio=2.19,
            ulcer_performance_index=1.50,
            treynor_ratio=0.1429,
            annualised_volatility=_TDM_STDEV if not is_bm else 0.1531,
            volatility_period=0.036,
            downside_deviation_period=0.023,
            max_drawdown=_TDM_MAX_DD if not is_bm else -0.5097,
            gain_loss_ratio=0.96,
            ulcer_index=0.065,
            max_drawdown_start=date(2022, 1, 31),
            max_drawdown_end=date(2023, 10, 31),
            max_drawdown_duration=22,
            num_periods=n,
            positive_periods=int(n * 0.66),
            negative_periods=int(n * 0.34),
            win_rate=0.66,
            average_gain=0.028,
            average_loss=-0.025,
            best_period_return=0.109,
            worst_period_return=-0.145,
            best_period_date=date(2020, 11, 30),
            worst_period_date=date(1998, 8, 31),
            best_year_return=_TDM_BEST_YEAR if not is_bm else 0.3218,
            worst_year_return=_TDM_WORST_YEAR if not is_bm else -0.3702,
            best_year=2013,
            worst_year=2000,
            geometric_mean_period=0.0082,
            geometric_mean_annual=0.1024,
            active_return=0.012 if not is_bm else 0.0,
            beta=0.59 if not is_bm else 0.0,
            alpha=0.047 if not is_bm else 0.0,
            r_squared=0.528 if not is_bm else 0.0,
            market_correlation=_TDM_CORR if not is_bm else 0.99,
            tracking_error=0.106 if not is_bm else 0.0,
            information_ratio=0.11 if not is_bm else 0.0,
            active_period_returns=None if is_bm else active_period_returns,
            active_annual_returns=None if is_bm else active_annual_returns,
            real_cagr=0.071 if not is_bm else 0.061,
            real_end_balance=98_000.0 if not is_bm else 82_000.0,
            trade_count=4 if not is_bm else None,
            annualized_turnover=0.24 if not is_bm else None,
            average_turnover_per_period=0.02 if not is_bm else None,
            benchmark_metrics=None,
        )

    m = _m(model_name)
    if with_benchmark:
        m.benchmark_metrics = _m("Vanguard 500 Index Investor", is_bm=True)
    m.annual_inflation = {1998: 0.016, 1999: 0.022, 2000: 0.034}
    # Minimal allocation_stats so _write_allocation_table has at least one data row.
    # VFINX is the offensive ticker and chosen asset in _make_model / _make_backtest_result.
    m.allocation_stats = {
        "VFINX": AllocationStats(
            periods_held=n,
            pct_of_periods=1.0,
            average_gain=0.028,
            average_loss=-0.025,
            geometric_mean_period=0.0082,
        ),
        COL_KEY_OFFENSIVE: AllocationStats(
            periods_held=n,
            pct_of_periods=1.0,
            average_gain=0.010,
            average_loss=0.0,
            geometric_mean_period=0.010,
        ),
    }
    return m


def _make_trades_report(
    *,
    partial: bool,
    selected_assets: tuple[str, ...] = ("SPY",),
    selected_weights: tuple[float, ...] | None = None,
    breadth: bool = True,
    open_only: bool = False,
    awaiting: list[str] | None = None,
) -> ModelTradesReport:
    if selected_weights is None:
        weight = 1.0 / len(selected_assets) if selected_assets else 0.0
        selected_weights = tuple(weight for _ in selected_assets)
    trades = []
    if not open_only:
        trades.append(
            ModelTrade(
                number=1,
                start_date=date(2026, 6, 30),
                end_date=date(2026, 6, 30),
                duration=1,
                possession="defensive",
                assets=("BND",),
                weights=(1.0,),
                model_return=-0.01,
                benchmark_return=float("nan"),
                excess_return=float("nan"),
            )
        )
    trades.append(
        ModelTrade(
            number=1 if open_only else 2,
            start_date=date(2026, 7, 31),
            end_date=date(2026, 8, 31),
            duration=2,
            possession="offensive",
            assets=selected_assets or ("SPY",),
            weights=selected_weights or (1.0,),
            model_return=0.03,
            benchmark_return=0.02,
            excess_return=0.01,
            is_open=True,
            is_partial=partial,
            as_of=date(2026, 8, 14) if partial else None,
        )
    )
    possession = SignalContextTable(
        title="Possession Gate" if breadth else "Possession (Absolute Momentum)",
        universe="possession",
        weighting="PERF",
        rows=[
            SignalScoreRow(ticker="TBIL", score=-0.01, is_selected=False),
            SignalScoreRow(ticker="SPY", score=0.10, is_selected=False),
        ],
        breadth_count=1 if breadth else None,
        breadth_threshold=1 if breadth else None,
    )
    offensive = SignalContextTable(
        title="Offensive Selection",
        universe="offensive",
        weighting="PERF",
        rows=[
            SignalScoreRow(
                ticker="SPY",
                score=0.10,
                is_selected="SPY" in selected_assets,
            )
        ],
    )
    return ModelTradesReport(
        trades=trades,
        current_signal=CurrentModelSignal(
            signal_date=date(2026, 8, 14),
            stance="offensive",
            selected_assets=selected_assets,
            selected_weights=selected_weights,
            context_tables=[possession, offensive],
            awaiting=awaiting or [],
        ),
    )


def _make_backtest_result(
    n: int = 24,
    tickers: list[str] = None,
    start: str = "1998-01-31",
) -> BacktestResult:
    """Build a minimal BacktestResult with all optional fields populated."""
    tickers = tickers or ["VFINX", "VGTSX", "VBMFX", "CASH"]
    bm_ticker = "VFINX"  # matches _make_model() benchmark_ticker
    idx = _monthly_index(n, start=start)

    pv = _make_portfolio_value(n, start=start)
    rets = _make_period_returns(n, start=start)
    alloc = _make_allocation(["VFINX"], n, start=start)
    prices = _make_price_data(tickers, n_daily=500)
    sigs = _make_signal_data(n, start=start)
    decs = _make_decision_data(n, start=start)

    # Build period_returns_df: model + universe keys + all tickers
    ret_data = {
        COL_KEY_MODEL: np.array([0.008] * n),
        COL_KEY_OFFENSIVE: np.array([0.010] * n),
        COL_KEY_DEFENSIVE: np.array([0.005] * n),
        bm_ticker: _fixture_benchmark_returns(n).values,
    }
    for t in tickers:
        if t not in ret_data:
            ret_data[t] = np.array([0.007] * n)
    period_returns_df = pd.DataFrame(ret_data, index=idx)

    # Portfolio values from compounding
    portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

    # Drawdown DataFrame
    def _dd(s: pd.Series) -> pd.Series:
        running_max = s.cummax()
        return (s - running_max) / running_max

    drawdown_df = portfolio_values_df.apply(_dd)

    # annual_returns_df — still a valid BacktestResult field
    annual_returns_df = (1 + period_returns_df).resample("YE").prod() - 1
    annual_returns_df.index = annual_returns_df.index.year

    return BacktestResult(
        portfolio_value=pv,
        period_returns=rets,
        rf_period_returns=pd.Series(0.0, index=rets.index),
        allocations=alloc,
        price_data=prices,
        indicator_data=_make_indicator_data(
            n + 1, start="1997-12-31", tickers=["VFINX", "VBMFX"]
        ),
        signal_data=sigs,
        decision_data=decs,
        period_returns_df=period_returns_df,
        portfolio_values_df=portfolio_values_df,
        drawdown_df=drawdown_df,
        annual_returns_df=annual_returns_df,
    )


# ===========================================================================
# TestSummaryDateFmt
# ===========================================================================


class TestSummaryDateFmt:
    def test_start_shortfall_wins_over_leading_gap(self):
        result = _summary_date_fmt(
            "Start Date",
            True,
            False,
            True,
            False,
            _STYLES,
        )
        assert result == "EXC"

    def test_start_leading_gap_warns_without_shortfall(self):
        result = _summary_date_fmt(
            "Start Date",
            False,
            False,
            True,
            False,
            _STYLES,
        )
        assert result == "WARN"

    def test_start_date_without_flags_has_no_decoration(self):
        result = _summary_date_fmt(
            "Start Date",
            False,
            False,
            False,
            False,
            _STYLES,
        )
        assert result is None

    def test_end_shortfall_wins_over_trailing_gap(self):
        result = _summary_date_fmt(
            "End Date",
            False,
            True,
            False,
            True,
            _STYLES,
        )
        assert result == "EXC"

    def test_end_trailing_gap_warns_without_shortfall(self):
        result = _summary_date_fmt(
            "End Date",
            False,
            False,
            False,
            True,
            _STYLES,
        )
        assert result == "WARN"

    def test_end_date_without_flags_has_no_decoration(self):
        result = _summary_date_fmt(
            "End Date",
            False,
            False,
            False,
            False,
            _STYLES,
        )
        assert result is None

    def test_non_date_column_has_no_decoration(self):
        result = _summary_date_fmt(
            "CAGR",
            True,
            True,
            True,
            True,
            _STYLES,
        )
        assert result is None


# ===========================================================================
# TestBuildSummaryRow
# ===========================================================================


class TestBuildSummaryRow:
    def test_keys_exactly_match_summary_columns(self):
        """build_summary_row keys exactly match the display columns and order."""
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert list(row) == _SUMMARY_COLS

    def test_summary_columns_match_canonical_order(self):
        expected = [
            "Name",
            "Start Date",
            "End Date",
            "Initial Balance",
            "Final Balance",
            "CAGR",
            "Max Drawdown",
            "Sortino",
            "UPI",
            "Std Dev",
            "Best Year",
            "Worst Year",
            "Sharpe",
            "Market Correlation",
            "Ulcer Index",
        ]
        assert _SUMMARY_COLS == expected

        cagr_idx = _SUMMARY_COLS.index("CAGR")
        upi_idx = _SUMMARY_COLS.index("UPI")
        assert _SUMMARY_COLS[cagr_idx : upi_idx + 1] == [
            "CAGR",
            "Max Drawdown",
            "Sortino",
            "UPI",
        ]

    def test_cagr_value(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert np.isclose(row["CAGR"], _TDM_CAGR)

    def test_max_drawdown_is_negative(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert row["Max Drawdown"] < 0

    def test_initial_balance_from_model(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert np.isclose(row["Initial Balance"], _TDM_START_BAL)

    def test_final_balance_positive(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert row["Final Balance"] > 0

    def test_model_name_in_row(self):
        metrics = _make_metrics(model_name="MyStrategy")
        row = build_summary_row(metrics, _make_model())
        assert row["Name"] == "MyStrategy"

    def test_start_end_dates_present(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert row["Start Date"] != ""
        assert row["End Date"] != ""

    def test_benchmark_row_differs_from_strategy(self):
        """Benchmark MetricsResult produces a row with benchmark's CAGR."""
        metrics = _make_metrics(with_benchmark=True)
        strat_row = build_summary_row(metrics, _make_model())
        bm_row = build_summary_row(metrics.benchmark_metrics, _make_model())
        assert not np.isclose(strat_row["CAGR"], bm_row["CAGR"])

    def test_display_name_overrides_metrics_name(self):
        row = build_summary_row(
            _make_metrics(model_name="internal"),
            _make_model(),
            display_name="Displayed",
        )
        assert row["Name"] == "Displayed"


class TestDisplayNames:
    def test_model_display_uses_model_name(self):
        assert _model_display(_make_model(name="TDM")) == "TDM"

    def test_benchmark_display_uses_bare_ticker(self):
        assert _benchmark_display(_make_model()) == "Benchmark (VFINX)"

    def test_model_sourced_benchmark_needs_no_special_case(self):
        model = replace(
            _make_model(),
            benchmark_ticker=TickerConfig(ticker="MJS-Blended", source="MODEL"),
        )
        assert _benchmark_display(model) == "Benchmark (MJS-Blended)"

    def test_tab_display_substitutes_only_model_sheet(self):
        model = _make_model(name="TDM")
        assert _tab_display("Model", model) == "TDM"
        assert _tab_display("Offensive", model) == "Offensive"


# One list drives both the dedup-output and the real-xlsxwriter table-creation
# tests below, so a new collision case exercises both paths automatically.
_HEADER_COLLISION_CASES = [
    (["Metric", "Metric", "Benchmark"], ["Metric", "Metric_1", "Benchmark"]),
    (["Metric", "metric", "Benchmark"], ["Metric", "metric_1", "Benchmark"]),
    (
        ["Metric", "Benchmark (VFINX)", "Benchmark (VFINX)"],
        ["Metric", "Benchmark (VFINX)", "Benchmark (VFINX)_1"],
    ),
    (["Date", "date", "date_1"], ["Date", "date_1", "date_1_1"]),
    (["Metric", "Metric ", "Benchmark"], ["Metric", "Metric_1", "Benchmark"]),
    (["Metric", "", "  "], ["Metric", "Column2", "Column3"]),
]


def _in_memory_worksheet(sheet_name):
    """Real xlsxwriter workbook + worksheet backed by an in-memory buffer."""
    import io

    import xlsxwriter

    workbook = xlsxwriter.Workbook(io.BytesIO(), {"in_memory": True})
    return workbook, workbook.add_worksheet(sheet_name)


def _assert_no_duplicate_header_warning(caught):
    assert not any("Duplicate header name" in str(item.message) for item in caught)


class TestSafeTableColumns:
    @pytest.mark.parametrize(("columns", "expected"), _HEADER_COLLISION_CASES)
    def test_reserve_and_retry_dedup(self, columns, expected):
        assert _safe_table_columns(columns) == expected

    @pytest.mark.parametrize("columns", [case[0] for case in _HEADER_COLLISION_CASES])
    def test_add_table_creates_table_for_colliding_headers(self, columns):
        import warnings

        workbook, worksheet = _in_memory_worksheet("Test")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            _add_table(worksheet, 0, 0, 1, len(columns) - 1, columns, name="tbl_test")

        assert len(worksheet.tables) == 1
        _assert_no_duplicate_header_warning(caught)
        workbook.close()


class TestIdentitySurfaceWriters:
    @staticmethod
    def _styles():
        from collections import defaultdict

        return defaultdict(lambda: "FORMAT")

    @pytest.mark.parametrize(
        ("sheet_name", "metrics_name", "expected_name"),
        [
            ("Model", "Test Model", "Test Model"),
            ("Offensive", COL_KEY_OFFENSIVE, "Offensive"),
            ("Defensive", COL_KEY_DEFENSIVE, "Defensive"),
        ],
    )
    def test_summary_names_use_tab_and_benchmark_displays(
        self, sheet_name, metrics_name, expected_name
    ):
        from unittest.mock import MagicMock

        worksheet = MagicMock()
        tab_metrics = _make_metrics(model_name=metrics_name, with_benchmark=False)
        benchmark = _make_metrics(model_name="YF:VFINX", with_benchmark=False)

        _write_summary_section(
            worksheet,
            sheet_name,
            tab_metrics,
            benchmark,
            _make_model(),
            self._styles(),
        )

        names = [
            call.args[2]
            for call in worksheet.write.call_args_list
            if call.args[:2] in ((2, 0), (3, 0))
        ]
        assert names == [expected_name, "Benchmark (VFINX)"]

    @pytest.mark.parametrize(
        ("model_name", "expected"),
        [
            ("Test Model", ["Metric", "Test Model", "Benchmark (VFINX)"]),
            ("Metric", ["Metric", "Metric_1", "Benchmark (VFINX)"]),
            ("metric", ["Metric", "metric_1", "Benchmark (VFINX)"]),
            (
                "Benchmark (VFINX)",
                ["Metric", "Benchmark (VFINX)", "Benchmark (VFINX)_1"],
            ),
        ],
    )
    def test_metrics_cells_and_table_metadata_share_safe_headers(
        self, model_name, expected
    ):
        import warnings

        workbook, worksheet = _in_memory_worksheet("Metrics")
        one_blank_row = pd.DataFrame([{"Metric": "", "Strategy": "", "Benchmark": ""}])
        styles = {"header": None, "default": None}
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            _write_metrics_left_table(
                worksheet, one_blank_row, _make_model(name=model_name), styles
            )

        string_by_index = {
            index: value for value, index in workbook.str_table.string_table.items()
        }
        written = [
            string_by_index[worksheet.table[0][index].string] for index in range(3)
        ]
        table = worksheet.tables[0]
        table_headers = [column["name"] for column in table["columns"]]
        assert written == expected
        assert table["name"] == "tbl_metrics"
        assert table_headers == expected
        _assert_no_duplicate_header_warning(caught)
        workbook.close()

    def test_model_chart_titles_use_display_name_and_plain_hyphen(self):
        from unittest.mock import MagicMock

        workbook = MagicMock()
        worksheet = MagicMock()
        charts = []

        def make_chart(options):
            del options
            chart = MagicMock()
            charts.append(chart)
            return chart

        workbook.add_chart.side_effect = make_chart
        _write_hub_charts(
            workbook,
            worksheet,
            "Model",
            COL_KEY_MODEL,
            _make_model(),
            monthly_hdr_row=10,
            n_periods=2,
            annual_hdr_row=5,
            n_years=2,
            has_bm_tab=True,
            has_active_annual=True,
            has_active_period=True,
            bm_period_returns=pd.Series([0.01, -0.01]),
            active_period_returns=pd.Series([0.02, -0.02]),
            chart_col=10,
            styles=self._styles(),
        )

        titles = [chart.set_title.call_args.args[0]["name"] for chart in charts]
        assert titles == [
            "Test Model - Cumulative Return",
            "Test Model - Compound Return",
            "Test Model - Balance",
            "Test Model - Drawdown",
            "Test Model - Annual Returns",
            "Test Model - Annual Active Return",
            "Test Model - Active Returns",
        ]

    def test_unavailable_line_uses_plain_hyphen(self):
        from unittest.mock import MagicMock

        workbook = MagicMock()
        worksheet = workbook.add_worksheet.return_value
        write_hub_sheet(
            workbook,
            "Offensive",
            COL_KEY_OFFENSIVE,
            None,
            _make_backtest_result(),
            _make_model(),
            self._styles(),
        )
        worksheet.write.assert_called_once_with(
            0, 0, "Offensive - data not available", "FORMAT"
        )


class TestHubColumnWidths:
    @pytest.mark.parametrize("ticker_shift", [0, 1])
    def test_summary_metric_widths_are_fixed_for_both_ticker_paths(
        self, tmp_path, ticker_shift
    ):
        openpyxl = pytest.importorskip("openpyxl")
        import xlsxwriter

        path = tmp_path / f"hub-widths-{ticker_shift}.xlsx"
        workbook = xlsxwriter.Workbook(path)
        worksheet = workbook.add_worksheet("Hub")
        _set_hub_column_widths(worksheet, ticker_shift)
        workbook.close()

        loaded = openpyxl.load_workbook(path)
        dimensions = list(loaded["Hub"].column_dimensions.values())

        for column in range(6, 16):
            matching = [dim for dim in dimensions if dim.min <= column <= dim.max]
            assert len(matching) == 1
            assert matching[0].width > 14

        # Physical column 1 (1-based 2) holds the never-shifted summary's
        # Start Date on every tab - and also the monthly Ticker column when
        # ticker_shift == 1. It must stay wide enough for a YYYY-MM-DD date
        # on both paths (#210).
        start_date_dims = [dim for dim in dimensions if dim.min <= 2 <= dim.max]
        assert len(start_date_dims) == 1
        assert start_date_dims[0].width > 14

        assert not any(dim.min <= 16 <= dim.max for dim in dimensions)
        loaded.close()

    def test_shift_two_width_requests_match_model_layout(self):
        from unittest.mock import MagicMock

        worksheet = MagicMock()
        _set_hub_column_widths(worksheet, 2)

        expected = {
            (0, 0): 20,
            (1, 1): 14,
            (2, 2): 14,
            (3, 3): 14,
            (4, 4): 18,
            (5, 5): 16,
            (6, 6): 14,
            (7, 7): 14,
            (8, 8): 14,
            (5, len(_SUMMARY_COLS) - 1): 14,
        }
        actual = {
            call.args[:2]: call.args[2] for call in worksheet.set_column.call_args_list
        }
        assert actual == expected


# ===========================================================================
# TestBuildAnnualHubTable
# ===========================================================================


class TestBuildAnnualHubTable:
    def test_returns_dataframe(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert isinstance(df, pd.DataFrame)
        assert not df.empty

    def test_expected_columns(self):
        """Annual table includes precomputed Inflation and no Drawdown."""
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert "Inflation" in df.columns
        assert "Return" in df.columns
        assert "Cumulative Return" in df.columns
        assert "Compound Return" in df.columns
        assert "Balance" in df.columns
        assert "Drawdown" not in df.columns

    def test_inflation_is_reindexed_to_annual_rows(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(
            COL_KEY_MODEL,
            result,
            _make_model(),
            annual_inflation={1998: 0.016},
        )
        assert np.isclose(df.loc[1998, "Inflation"], 0.016)
        assert np.isnan(df.loc[1999, "Inflation"])

    def test_integer_year_index(self):
        result = _make_backtest_result(n=24, start="1998-01-31")
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        for yr in df.index:
            assert isinstance(yr, (int, np.integer)), f"Non-integer year: {yr!r}"

    def test_correct_year_range(self):
        result = _make_backtest_result(n=24, start="1998-01-31")
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert 1998 in df.index
        assert 1999 in df.index

    def test_balance_positive(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert (df["Balance"] > 0).all()

    def test_annual_return_is_compound_product(self):
        """Return column = (1+r1)*(1+r2)*...(1+r12) - 1, not simple sum."""
        n = 12
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame(
            {COL_KEY_MODEL: [monthly_ret] * n},
            index=idx,
        )
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

        result = _make_backtest_result(n=n)
        result.period_returns_df = period_returns_df
        result.portfolio_values_df = portfolio_values_df

        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        expected_annual = (1 + monthly_ret) ** 12 - 1
        assert np.isclose(df.loc[1998, "Return"], expected_annual, rtol=1e-5)

    def test_compound_return_cumulative_product(self):
        """Compound Return = (1+r1)*(1+r2)*...(1+rN) - 1 since inception."""
        n = 12
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame(
            {COL_KEY_MODEL: [monthly_ret] * n},
            index=idx,
        )
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

        result = _make_backtest_result(n=n)
        result.period_returns_df = period_returns_df
        result.portfolio_values_df = portfolio_values_df

        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        expected_compound = (1 + monthly_ret) ** 12 - 1  # only 1 year here
        assert np.isclose(df.loc[1998, "Compound Return"], expected_compound, rtol=1e-5)

    def test_missing_col_key_returns_none(self):
        result = _make_backtest_result(n=12)
        df = build_annual_hub_table("nonexistent_key", result, _make_model())
        assert df is None

    def test_offensive_and_defensive_keys_work(self):
        result = _make_backtest_result(n=24)
        df_off = build_annual_hub_table(COL_KEY_OFFENSIVE, result, _make_model())
        df_def = build_annual_hub_table(COL_KEY_DEFENSIVE, result, _make_model())
        assert df_off is not None and not df_off.empty
        assert df_def is not None and not df_def.empty

    def test_active_return_is_trailing_and_aligned_by_year(self):
        result = _make_backtest_result(n=24)
        active = {1998: 0.03}
        df = build_annual_hub_table(
            COL_KEY_MODEL,
            result,
            _make_model(),
            active_annual_returns=active,
        )
        assert df.columns[-1] == "Active Return"
        assert np.isclose(df.loc[1998, "Active Return"], 0.03)
        assert np.isnan(df.loc[1999, "Active Return"])

    def test_active_return_column_omitted_when_none(self):
        result = _make_backtest_result(n=12)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert "Active Return" not in df.columns


# ===========================================================================
# TestBuildMonthlyHubTable
# ===========================================================================


class TestBuildMonthlyHubTable:
    def test_returns_dataframe(self):
        result = _make_backtest_result(n=24)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert isinstance(df, pd.DataFrame)
        assert not df.empty

    def test_expected_columns(self):
        """Monthly table has all 5 non-date value columns."""
        result = _make_backtest_result(n=24)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        for col in [
            "Return",
            "Cumulative Return",
            "Compound Return",
            "Balance",
            "Drawdown",
        ]:
            assert col in df.columns, f"Missing column: {col}"

    def test_row_count_matches_periods(self):
        n = 24
        result = _make_backtest_result(n=n)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert len(df) == n

    def test_index_is_datetimeindex(self):
        result = _make_backtest_result(n=12)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert isinstance(df.index, pd.DatetimeIndex)

    def test_cumulative_return_is_running_sum(self):
        """Cumulative Return at period k = sum of all returns up to k."""
        n = 6
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame({COL_KEY_MODEL: [monthly_ret] * n}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df = pd.DataFrame({COL_KEY_MODEL: [0.0] * n}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df = drawdown_df

        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert np.isclose(df["Cumulative Return"].iloc[-1], monthly_ret * n, rtol=1e-5)

    def test_compound_return_is_cumulative_product(self):
        """Compound Return at period k = (1+r1)*(1+r2)*...*(1+rk) - 1."""
        n = 6
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame({COL_KEY_MODEL: [monthly_ret] * n}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df = pd.DataFrame({COL_KEY_MODEL: [0.0] * n}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df = drawdown_df

        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        expected = (1 + monthly_ret) ** n - 1
        assert np.isclose(df["Compound Return"].iloc[-1], expected, rtol=1e-5)

    def test_balance_positive(self):
        result = _make_backtest_result(n=12)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert (df["Balance"] > 0).all()

    def test_drawdown_non_positive(self):
        """All drawdown values must be <= 0 for a monotone rising series."""
        result = _make_backtest_result(n=12)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert (df["Drawdown"] <= 1e-10).all()

    def test_missing_col_key_returns_none(self):
        result = _make_backtest_result(n=12)
        df = build_monthly_hub_table("nonexistent_key", result)
        assert df is None

    def test_single_period(self):
        """One period → one-row DataFrame with all columns populated."""
        n = 1
        idx = _monthly_index(n, start="1998-01-31")
        period_returns_df = pd.DataFrame({COL_KEY_MODEL: [0.05]}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df = pd.DataFrame({COL_KEY_MODEL: [0.0]}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df = drawdown_df

        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert len(df) == 1
        assert not df["Return"].isna().any()

    def test_active_return_is_trailing_and_aligned_by_date(self):
        result = _make_backtest_result(n=4)
        idx = result.period_returns_df.index
        active = pd.Series([0.01, -0.02], index=idx[[0, 2]])
        df = build_monthly_hub_table(
            COL_KEY_MODEL, result, active_period_returns=active
        )
        assert df.columns[-1] == "Active Return"
        assert np.isclose(df.loc[idx[0], "Active Return"], 0.01)
        assert np.isnan(df.loc[idx[1], "Active Return"])
        assert np.isclose(df.loc[idx[2], "Active Return"], -0.02)

    def test_active_return_column_omitted_when_none(self):
        result = _make_backtest_result(n=4)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert "Active Return" not in df.columns


# ===========================================================================
# TestBuildMetricsTable
# ===========================================================================


class TestBuildMetricsTable:
    def test_three_columns(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        assert list(df.columns) == ["Metric", "Strategy", "Benchmark"]

    def test_metric_labels_are_unique(self):
        # Cell formatting is keyed by label, so one label can carry only one
        # meaning; #306 was a "Best Year" year/return collision.
        df = build_metrics_table(_make_metrics(), _make_model())
        labels = [m for m in df["Metric"] if m and not m.startswith("--")]
        assert len(labels) == len(set(labels)), sorted(
            m for m in set(labels) if labels.count(m) > 1
        )

    def test_best_worst_year_rows_live_in_portfolio_performance(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        labels = list(df["Metric"])
        assert "-- Annual Statistics --" not in labels
        start = labels.index("Standard Deviation (annualized)")
        assert labels[start + 1 : start + 6] == [
            "Best Year",
            "Best Year Return",
            "Worst Year",
            "Worst Year Return",
            "Maximum Drawdown",
        ]
        by_label = df.set_index("Metric")
        assert by_label.loc["Best Year", "Strategy"] == 2013
        assert by_label.loc["Best Year Return", "Strategy"] == _TDM_BEST_YEAR
        assert by_label.loc["Worst Year", "Strategy"] == 2000
        assert by_label.loc["Worst Year Return", "Strategy"] == _TDM_WORST_YEAR
        assert by_label.loc["Best Year", "Benchmark"] == 2013
        assert by_label.loc["Worst Year Return", "Benchmark"] == -0.3702

    def test_rendered_best_worst_year_cells_keep_their_values(self, tmp_path):
        # Regression for #306: the year rows write integers and the return
        # rows write percents; neither is int-truncated.
        openpyxl = pytest.importorskip("openpyxl")
        path = ExcelPresenter().render(
            _make_backtest_result(n=24),
            _make_metrics(n=24),
            model=_make_model(),
            output_dir=tmp_path,
        )
        ws = openpyxl.load_workbook(path)["Metrics"]
        cells = {ws.cell(r, 1).value: ws.cell(r, 2) for r in range(1, 80)}
        assert cells["Best Year"].value == 2013
        assert cells["Best Year"].number_format == "0"
        assert cells["Best Year Return"].value == pytest.approx(_TDM_BEST_YEAR)
        assert "%" in cells["Best Year Return"].number_format
        assert cells["Worst Year"].value == 2000
        assert cells["Worst Year Return"].value == pytest.approx(_TDM_WORST_YEAR)
        assert "%" in cells["Worst Year Return"].number_format

    def test_cagr_row_present(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        assert "Annualized Return (CAGR)" in df["Metric"].values

    def test_real_rows_follow_nominal_counterparts_and_include_benchmark(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        labels = df["Metric"].tolist()
        assert labels.index("Real End Balance") == labels.index("End Balance") + 1
        assert labels.index("Real CAGR (inflation-adjusted)") == (
            labels.index("Annualized Return (CAGR)") + 1
        )
        end_row = df[df["Metric"] == "Real End Balance"].iloc[0]
        cagr_row = df[df["Metric"] == "Real CAGR (inflation-adjusted)"].iloc[0]
        assert np.isclose(end_row["Strategy"], metrics.real_end_balance)
        assert np.isclose(
            end_row["Benchmark"],
            metrics.benchmark_metrics.real_end_balance,
        )
        assert np.isclose(cagr_row["Strategy"], metrics.real_cagr)

    def test_sharpe_value_correct(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        row = df[df["Metric"] == "Sharpe Ratio"].iloc[0]
        assert np.isclose(float(row["Strategy"]), _TDM_SHARPE)

    def test_benchmark_na_for_active_return(self):
        """Active Return benchmark value should be 'N/A'."""
        metrics = _make_metrics(with_benchmark=True)
        df = build_metrics_table(metrics, _make_model())
        row = df[df["Metric"] == "Active Return"].iloc[0]
        assert row["Benchmark"] == "N/A"

    def test_section_markers_present(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        assert any("Portfolio Performance" in str(m) for m in df["Metric"].values)
        assert any("Risk and Return Metrics" in str(m) for m in df["Metric"].values)
        assert "-- Trading Activity --" in df["Metric"].values

    def test_trading_activity_rows_follow_annual_statistics(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        labels = df["Metric"].tolist()
        activity_index = labels.index("-- Trading Activity --")
        assert labels[activity_index - 1] == ""
        assert labels[activity_index + 1 : activity_index + 4] == [
            "Trade Count",
            "Turnover (annualized)",
            "Turnover (avg per period)",
        ]
        activity = df.iloc[activity_index + 1 : activity_index + 4]
        assert activity["Benchmark"].tolist() == ["N/A", "N/A", "N/A"]
        assert activity["Strategy"].tolist() == [4, 0.24, 0.02]

    def test_trading_activity_none_renders_na(self):
        metrics = _make_metrics()
        metrics.trade_count = None
        metrics.annualized_turnover = None
        metrics.average_turnover_per_period = None
        df = build_metrics_table(metrics, _make_model())
        activity = df[
            df["Metric"].isin(
                ["Trade Count", "Turnover (annualized)", "Turnover (avg per period)"]
            )
        ]
        assert activity["Strategy"].tolist() == ["N/A", "N/A", "N/A"]

    def test_no_benchmark_gives_na_strings(self):
        metrics = _make_metrics(with_benchmark=False)
        df = build_metrics_table(metrics, _make_model())
        numeric_rows = df[~df["Metric"].str.startswith("──") & (df["Metric"] != "")]
        na_rows = numeric_rows[numeric_rows["Benchmark"] == "N/A"]
        assert len(na_rows) > 0

    def test_max_drawdown_is_negative(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        row = df[df["Metric"] == "Maximum Drawdown"].iloc[0]
        assert float(row["Strategy"]) < 0


def _alloc(periods_held: int) -> AllocationStats:
    return AllocationStats(
        periods_held=periods_held,
        pct_of_periods=periods_held / 100,
        average_gain=0.02,
        average_loss=-0.01,
        geometric_mean_period=0.005,
    )


def _two_universe_model() -> Model:
    model = _make_model()
    model.offensive_tickers = [
        TickerConfig(ticker="SPY", source="YF"),
        TickerConfig(ticker="EFA", source="YF"),
        TickerConfig(ticker="EEM", source="YF"),
    ]
    model.defensive_tickers = [
        TickerConfig(ticker="TLT", source="YF"),
        TickerConfig(ticker="BIL", source="YF"),
    ]
    return model


# ===========================================================================
# TestBuildAllocationTable (#319)
# ===========================================================================


class TestBuildAllocationTable:
    """Metrics-tab allocation panel: Universes first, Universe column leading,
    assets grouped by label and ordered by Periods Held desc, ticker asc."""

    def _table(self):
        metrics = _make_metrics()
        # Analytics dict order: possession -> offensive -> defensive -> universes
        metrics.allocation_stats = {
            "SPY": _alloc(40),
            "EFA": _alloc(10),
            "EEM": _alloc(40),
            "TLT": _alloc(5),
            "BIL": _alloc(15),
            COL_KEY_OFFENSIVE: _alloc(90),
            COL_KEY_DEFENSIVE: _alloc(20),
        }
        return build_allocation_table(metrics, _two_universe_model())

    def test_column_order_leads_with_universe(self):
        assert list(self._table().columns) == [
            "Universe",
            "Asset",
            "Periods Held",
            "% of Periods",
            "Avg Return",
            "Avg Gain",
            "Avg Loss",
        ]

    def test_universes_section_precedes_assets_section(self):
        first_col = list(self._table()["Universe"])
        assert first_col.index("-- Universes --") < first_col.index("-- Assets --")
        assert first_col[0] == "-- Universes --"

    def test_universe_rows_name_in_universe_column_asset_blank(self):
        table = self._table()
        universe_rows = table[(table["Asset"] == "") & (table["Periods Held"] != "")]
        assert list(universe_rows["Universe"]) == ["Offensive", "Defensive"]
        assert list(universe_rows["Periods Held"]) == [90, 20]
        assert "-" not in set(table["Universe"]) | set(table["Asset"])

    def test_assets_grouped_then_periods_held_desc_ticker_asc(self):
        table = self._table()
        asset_rows = table[table["Asset"] != ""]
        assert list(asset_rows["Universe"]) == ["Offensive"] * 3 + ["Defensive"] * 2
        # EEM/SPY tie at 40 -> alphabetical; EFA 10 last in group
        assert list(asset_rows["Asset"]) == ["EEM", "SPY", "EFA", "BIL", "TLT"]

    def test_dual_universe_ticker_labeled_offensive_once(self):
        model = _two_universe_model()
        model.defensive_tickers.append(TickerConfig(ticker="SPY", source="YF"))
        metrics = _make_metrics()
        metrics.allocation_stats = {"SPY": _alloc(3), "TLT": _alloc(9)}
        table = build_allocation_table(metrics, model)
        asset_rows = table[table["Asset"] != ""]
        assert list(zip(asset_rows["Universe"], asset_rows["Asset"])) == [
            ("Offensive", "SPY"),
            ("Defensive", "TLT"),
        ]

    def test_possession_is_never_a_label(self):
        model = _two_universe_model()
        model.possession_tickers = [
            TickerConfig(ticker="VT", source="YF"),
            TickerConfig(ticker="SPY", source="YF"),
        ]
        metrics = _make_metrics()
        metrics.allocation_stats = {"SPY": _alloc(3)}
        table = build_allocation_table(metrics, model)
        assert "Possession" not in set(table["Universe"])
        assert table[table["Asset"] == "SPY"]["Universe"].iloc[0] == "Offensive"

    def test_no_universe_stats_gives_assets_section_only(self):
        metrics = _make_metrics()
        metrics.allocation_stats = {"SPY": _alloc(3)}
        table = build_allocation_table(metrics, _two_universe_model())
        assert list(table["Universe"]) == ["-- Assets --", "Offensive"]

    def test_empty_stats_gives_empty_table_with_columns(self):
        metrics = _make_metrics()
        metrics.allocation_stats = {}
        table = build_allocation_table(metrics, _make_model())
        assert table.empty and list(table.columns)[:2] == ["Universe", "Asset"]

    def test_rendered_panel_headers_sections_and_universe_fills(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        result = _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        metrics.allocation_stats = {
            "SPY": _alloc(20),
            "TLT": _alloc(4),
            COL_KEY_OFFENSIVE: _alloc(20),
            COL_KEY_DEFENSIVE: _alloc(4),
        }
        path = ExcelPresenter().render(
            result, metrics, model=_two_universe_model(), output_dir=tmp_path
        )
        ws = openpyxl.load_workbook(path)["Metrics"]
        headers = [ws.cell(1, c).value for c in range(5, 12)]
        assert headers[:2] == ["Universe", "Asset"]

        col_e = [ws.cell(r, 5).value for r in range(2, 10)]
        assert col_e == [
            "-- Universes --",
            "Offensive",
            "Defensive",
            None,
            "-- Assets --",
            "Offensive",
            "Defensive",
            None,
        ]
        # Universe cells (col E) carry the offensive / defensive highlight;
        # the neighbouring Asset cell does not.
        assert ws.cell(3, 5).fill.fgColor.rgb == "FFDBF5E0"
        assert ws.cell(4, 5).fill.fgColor.rgb == "FFFFD9DE"
        assert ws.cell(7, 5).fill.fgColor.rgb == "FFDBF5E0"
        assert ws.cell(8, 5).fill.fgColor.rgb == "FFFFD9DE"
        assert ws.cell(7, 5).font.name == "Arial"
        assert ws.cell(7, 6).value == "SPY"
        assert ws.cell(7, 6).fill.fgColor.rgb != "FFDBF5E0"
        # Universe rows leave the Asset cell blank
        assert ws.cell(3, 6).value is None
        # Section markers span the panel in heading style
        assert ws.cell(2, 5).font.bold and ws.cell(2, 5).font.size == 13


# ===========================================================================
# TestBuildParametersTable
# ===========================================================================


class TestBuildParametersTable:
    def test_returns_list_of_tuples(self):
        rows = build_parameters_table(_make_model())
        assert isinstance(rows, list)
        assert all(isinstance(r, tuple) and len(r) == 3 for r in rows)

    def test_section_headers_present(self):
        rows = build_parameters_table(_make_model())
        sections = [key for key, _, is_sec in rows if is_sec]
        assert "Model Identity" in sections
        assert "Simulation" in sections
        assert "Universe Compositions" in sections
        assert "LBP Settings" in sections
        assert "Decision Parameters" in sections
        assert "Reference Tickers" in sections

    def test_model_name_row_present(self):
        rows = build_parameters_table(_make_model(name="MyModel"))
        data_rows = {key: val for key, val, is_sec in rows if not is_sec}
        assert "Name" in data_rows
        assert data_rows["Name"] == "MyModel"

    def test_defensive_cardinality_follows_num_assets_row(self):
        rows = build_parameters_table(
            replace(_make_model(), num_assets=2, num_defensive_assets=3)
        )
        keys = [key for key, _, is_sec in rows if not is_sec]
        values = {key: value for key, value, is_sec in rows if not is_sec}

        assert keys.index("Num Defensive Assets") == keys.index("Num Assets") + 1
        assert values["Num Defensive Assets"] == "3"

    def test_inflation_ticker_row_present(self):
        rows = build_parameters_table(_make_model())
        data_rows = {key: value for key, value, is_sec in rows if not is_sec}
        assert data_rows["Inflation Ticker"] == "FRED|CPIAUCSL"

    def test_trade_execution_row_records_model_value(self):
        rows = build_parameters_table(
            replace(_make_model(), trade_execution="next_close")
        )
        data_rows = {key: value for key, value, is_sec in rows if not is_sec}

        assert data_rows["Trade Execution"] == "next_close"

    def test_no_empty_section_headers(self):
        rows = build_parameters_table(_make_model())
        for key, val, is_sec in rows:
            if is_sec:
                assert key.strip() != "", "Section header must not be empty"

    def test_all_values_are_strings(self):
        rows = build_parameters_table(_make_model())
        for _, val, _ in rows:
            assert isinstance(val, str), f"Non-string value: {val!r}"

    def test_source_row_follows_strategy(self):
        rows = build_parameters_table(_make_model())
        keys = [key for key, _, is_sec in rows if not is_sec]
        values = {key: value for key, value, is_sec in rows if not is_sec}

        assert keys.index("Source") == keys.index("Strategy") + 1
        assert values["Source"] == "YF"

    def test_ticker_rows_use_effective_source_and_preserve_date_bounds(self):
        model = replace(
            _make_model(),
            source="PV",
            tickers=[
                TickerConfig(
                    ticker="SPY",
                    source="PV",
                    valid_from=date(2020, 1, 1),
                )
            ],
            possession_tickers=[TickerConfig(ticker="EFA", source="PV")],
            offensive_tickers=[TickerConfig(ticker="DGS10", source="FRED")],
            defensive_tickers=[TickerConfig(ticker="BND", source="PV")],
            benchmark_ticker=TickerConfig(
                ticker="SPY",
                source="PV",
                valid_from=date(2010, 1, 1),
                valid_to=date(2020, 12, 31),
            ),
            risk_free_ticker=TickerConfig(
                ticker="DTB3",
                source="FRED",
                valid_to=date(2020, 12, 31),
            ),
        )

        rows = build_parameters_table(model)
        values = {key: value for key, value, is_sec in rows if not is_sec}

        assert values["Traded Tickers"] == "SPY:2020-01-01:"
        assert values["Possession Tickers"] == "EFA"
        assert values["Offensive Tickers"] == "FRED|DGS10"
        assert values["Defensive Tickers"] == "BND"
        assert values["Benchmark Ticker"] == "SPY:2010-01-01:2020-12-31"
        assert values["Risk-Free Ticker"] == "FRED|DTB3::2020-12-31"

    def test_empty_possession_renders_derived(self):
        # _make_model() leaves possession_tickers empty (derived from offense).
        rows = build_parameters_table(_make_model())
        values = {key: value for key, value, is_sec in rows if not is_sec}
        assert values["Possession Tickers"] == "(derived)"


# ===========================================================================
# TestOutputPath
# ===========================================================================


class TestOutputPath:
    def test_run_id_in_filename(self):
        metrics = _make_metrics(run_id="MyModel_Results_20260319T120000")
        path = _output_path(metrics, Path("/tmp"))
        assert "MyModel_Results_20260319T120000" in path.name

    def test_xlsx_extension(self):
        metrics = _make_metrics()
        path = _output_path(metrics, Path("/tmp"))
        assert path.suffix == ".xlsx"

    def test_fallback_without_run_id(self):
        """When run_id is empty string, filename is exactly
        {model_name}_Results.xlsx."""
        metrics = _make_metrics()
        metrics.run_context = _make_run_context(run_id="")
        path = _output_path(metrics, Path("/tmp"))
        assert path.name == "Test Model_Results.xlsx"

    def test_output_in_specified_dir(self):
        metrics = _make_metrics()
        output_dir = Path("/some/dir")
        path = _output_path(metrics, output_dir)
        assert path.parent == output_dir


# ===========================================================================
# TestHubChartSeriesSpecs / TestExcelFileOutput
# ===========================================================================


class TestHubChartSeriesSpecs:
    @pytest.mark.parametrize(
        ("sheet_name", "col_key", "include_benchmark", "expected"),
        [
            (
                "Model",
                COL_KEY_MODEL,
                True,
                [("Test Model", "Model"), ("Benchmark (SPY)", "SPY")],
            ),
            ("Model", COL_KEY_MODEL, False, [("Test Model", "Model")]),
            (
                "Offensive",
                COL_KEY_OFFENSIVE,
                True,
                [
                    ("Test Model", "Model"),
                    ("Benchmark (SPY)", "SPY"),
                    ("Offensive", "Offensive"),
                ],
            ),
            (
                "Defensive",
                COL_KEY_DEFENSIVE,
                True,
                [
                    ("Test Model", "Model"),
                    ("Benchmark (SPY)", "SPY"),
                    ("Defensive", "Defensive"),
                ],
            ),
            (
                "VFINX",
                "VFINX",
                True,
                [
                    ("Test Model", "Model"),
                    ("Benchmark (SPY)", "SPY"),
                    ("VFINX", "VFINX"),
                ],
            ),
            (
                "SPY",
                "SPY",
                True,
                [("Test Model", "Model"), ("SPY", "SPY")],
            ),
            (
                "Offensive",
                COL_KEY_OFFENSIVE,
                False,
                [("Test Model", "Model"), ("Offensive", "Offensive")],
            ),
        ],
    )
    def test_series_order(self, sheet_name, col_key, include_benchmark, expected):
        assert (
            _hub_chart_series_specs(
                sheet_name,
                col_key,
                replace(
                    _make_model(),
                    benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
                ),
                include_benchmark=include_benchmark,
            )
            == expected
        )


class TestHubChartSourceLayouts:
    @pytest.mark.parametrize(
        ("model_shift", "spoke_shift"),
        [(2, 0), (2, 1), (1, 0), (1, 1)],
    )
    def test_each_series_uses_its_source_sheet_layout(self, model_shift, spoke_shift):
        from unittest.mock import MagicMock

        workbook = MagicMock()
        worksheet = MagicMock()
        charts = []
        chart_options = []

        def make_chart(options):
            chart_options.append(options)
            chart = MagicMock()
            charts.append(chart)
            return chart

        workbook.add_chart.side_effect = make_chart
        model = replace(
            _make_model(),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        )
        model_layout = _ModelTabLayout(10, 20, model_shift, "B", "C", 10)
        _write_hub_charts(
            workbook,
            worksheet,
            "Offensive",
            COL_KEY_OFFENSIVE,
            model,
            monthly_hdr_row=30,
            n_periods=4,
            annual_hdr_row=30,
            n_years=2,
            has_bm_tab=True,
            has_active_annual=True,
            has_active_period=True,
            bm_period_returns=pd.Series([0.01, -0.01, np.nan, 0.02]),
            active_period_returns=pd.Series([0.02, -0.02, 0.03, np.nan]),
            chart_col=10,
            styles={},
            label_shift=spoke_shift,
            model_layout=model_layout,
            spoke_label_shift=spoke_shift,
        )

        assert chart_options == ([{"type": "line"}] * 4 + [{"type": "column"}] * 3)
        for base_column, chart in zip((2, 3, 4, 5), charts[:4], strict=True):
            series = [call.args[0] for call in chart.add_series.call_args_list]
            assert [item["values"] for item in series] == [
                ["Model", 21, base_column + model_shift, 24, base_column + model_shift],
                ["SPY", 31, base_column + spoke_shift, 34, base_column + spoke_shift],
                [
                    "Offensive",
                    31,
                    base_column + spoke_shift,
                    34,
                    base_column + spoke_shift,
                ],
            ]
            assert [item["categories"] for item in series] == [
                ["Model", 21, 0, 24, 0],
                ["SPY", 31, 0, 34, 0],
                ["Offensive", 31, 0, 34, 0],
            ]

        annual_series = [call.args[0] for call in charts[4].add_series.call_args_list]
        assert [item["values"] for item in annual_series] == [
            ["Model", 11, 2, 12, 2],
            ["SPY", 31, 2, 32, 2],
            ["Offensive", 31, 2, 32, 2],
        ]
        assert all(
            item["categories"] == ["Offensive", 31, 0, 32, 0] for item in annual_series
        )
        annual_active = charts[5].add_series.call_args.args[0]
        assert annual_active["values"] == ["Offensive", 31, 6, 32, 6]
        period_active = charts[6].add_series.call_args.args[0]
        assert period_active["values"] == [
            "Offensive",
            31,
            6 + spoke_shift,
            34,
            6 + spoke_shift,
        ]
        assert period_active["points"] == [
            {"fill": {"color": "#006100"}},
            {"fill": {"color": "#9C0006"}},
            None,
            None,
        ]
        assert period_active["gap"] == 50
        assert charts[4].set_legend.call_args.args[0] == {"position": "bottom"}
        assert charts[5].set_legend.call_args.args[0] == {"none": True}
        assert charts[6].set_legend.call_args.args[0] == {"none": True}
        assert charts[6].set_x_axis.call_args.args[0] == {
            "name": "Date",
            "date_axis": True,
            "major_unit": 12,
            "major_unit_type": "months",
            "label_position": "low",
        }
        assert [chart.set_title.call_args.args[0]["name"] for chart in charts[4:]] == [
            "Offensive - Annual Returns",
            "Offensive - Annual Active Return",
            "Offensive - Active Returns",
        ]
        assert all(call.args[1] == 10 for call in worksheet.insert_chart.call_args_list)
        assert [call.args[0] for call in worksheet.insert_chart.call_args_list] == [
            5,
            28,
            51,
            74,
            97,
            120,
            143,
        ]

    def test_benchmark_flags_write_five_charts_without_reading_colour_inputs(self):
        from unittest.mock import MagicMock

        workbook = MagicMock()
        worksheet = MagicMock()
        charts = []
        workbook.add_chart.side_effect = lambda options: (
            charts.append(MagicMock(options=options)) or charts[-1]
        )
        benchmark_returns = MagicMock()
        active_returns = MagicMock()

        _write_hub_charts(
            workbook,
            worksheet,
            "VFINX",
            "VFINX",
            _make_model(),
            monthly_hdr_row=20,
            n_periods=4,
            annual_hdr_row=5,
            n_years=2,
            has_bm_tab=False,
            has_active_annual=False,
            has_active_period=False,
            bm_period_returns=benchmark_returns,
            active_period_returns=active_returns,
            chart_col=10,
            styles={},
        )

        assert workbook.add_chart.call_count == 5
        assert benchmark_returns.mock_calls == []
        assert active_returns.mock_calls == []
        assert [call.args[0] for call in worksheet.insert_chart.call_args_list] == [
            5,
            28,
            51,
            74,
            97,
        ]


class TestModelWinnerFormulas:
    def test_formula_uses_model_columns_and_captured_header_offset(self):
        layout = _ModelTabLayout(5, 10, 2, "B", "C", 10)

        assert _compute_winner_formula(COL_KEY_OFFENSIVE, 13, layout) == (
            '=INDIRECT("Model!$B"&(ROW()-3))="offensive"'
        )
        assert _compute_winner_formula(COL_KEY_DEFENSIVE, 13, layout) == (
            '=INDIRECT("Model!$B"&(ROW()-3))="defensive"'
        )
        assert _compute_winner_formula("SPY", 13, layout) == (
            '=ISNUMBER(FIND(" SPY "," "&INDIRECT("Model!$C"&(ROW()-3))&" "))'
        )

    def test_stance_formula_is_gated_but_asset_formula_is_universal(self):
        layout = _ModelTabLayout(5, 10, 1, None, "B", 9)

        assert _compute_winner_formula(COL_KEY_OFFENSIVE, 10, layout) is None
        assert _compute_winner_formula(COL_KEY_DEFENSIVE, 10, layout) is None
        assert _compute_winner_formula("SPY", 10, layout) == (
            '=ISNUMBER(FIND(" SPY "," "&INDIRECT("Model!$B"&(ROW()-0))&" "))'
        )
        assert _compute_winner_formula(COL_KEY_MODEL, 10, layout) is None


class TestExcelFileOutput:
    @staticmethod
    def _annual_header_row(worksheet):
        for row in range(1, worksheet.max_row + 1):
            if worksheet.cell(row, 1).value == "Annual Returns":
                return row + 1
        return None

    @staticmethod
    def _monthly_header_row(worksheet):
        for row in range(1, worksheet.max_row + 1):
            if worksheet.cell(row, 1).value == "Monthly Returns":
                return row + 1
        return None

    def test_file_is_created(self):
        """render() produces a file at the expected path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            path = ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1, f"Expected 1 xlsx file, found: {files}"
            assert path == files[0]

    def test_fixed_result_sheet_names_match_shared_contract(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        metrics = _make_metrics(n=24)
        metrics.trades_report = _make_trades_report(partial=True)
        path = ExcelPresenter().render(
            _make_backtest_result(n=24),
            metrics,
            model=_make_model(),
            output_dir=tmp_path,
        )

        workbook = openpyxl.load_workbook(path, read_only=True)
        fixed = tuple(
            name for name in workbook.sheetnames if name in RESULT_WORKSHEET_NAMES
        )
        workbook.close()

        assert fixed == RESULT_WORKSHEET_NAMES

    @pytest.mark.parametrize("include_asset_tabs", [False, True])
    def test_read_me_sheet_position_content_and_readability(
        self, tmp_path, include_asset_tabs
    ):
        openpyxl = pytest.importorskip("openpyxl")
        path = ExcelPresenter().render(
            _make_backtest_result(n=24),
            _make_metrics(n=24),
            model=_make_model(),
            output_dir=tmp_path,
            include_asset_tabs=include_asset_tabs,
        )

        workbook = openpyxl.load_workbook(path)
        assert workbook.sheetnames[1] == "Read Me"
        worksheet = workbook["Read Me"]
        written = tuple(cell.value for cell in worksheet["A"] if cell.value is not None)
        asset_tabs_entry = (
            _EXPECTED_READ_ME_ASSET_TABS_INCLUDED
            if include_asset_tabs
            else _EXPECTED_READ_ME_ASSET_TABS_OMITTED
        )
        expected_content = (*_EXPECTED_READ_ME_CONTENT, asset_tabs_entry)
        expected = (
            "Read Me",
            *(value for heading_body in expected_content for value in heading_body),
        )
        assert written == expected

        body_rows = range(4, 4 + 3 * len(expected_content), 3)
        body_cells = [worksheet.cell(row, 1) for row in body_rows]
        assert all(cell.alignment.wrap_text is True for cell in body_cells)
        assert all("\N{EM DASH}" not in str(cell.value) for cell in body_cells)
        assert worksheet.column_dimensions["A"].width >= 80
        workbook.close()

    def test_read_me_name_is_second_in_shared_contract(self):
        assert RESULT_WORKSHEET_NAMES[1] == "Read Me"

    def test_taa_model_layout_asset_winner_and_available_hub_rows(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        result = _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        metrics.universe_metrics = {
            COL_KEY_OFFENSIVE: metrics,
            COL_KEY_DEFENSIVE: metrics,
        }
        metrics.asset_metrics = {"VFINX": metrics}
        path = ExcelPresenter().render(
            result, metrics, model=_make_model(), output_dir=tmp_path
        )
        workbook = openpyxl.load_workbook(path)

        model_header_row = self._monthly_header_row(workbook["Model"])
        assert model_header_row is not None
        model_headers = [cell.value for cell in workbook["Model"][model_header_row][:8]]
        assert model_headers == [
            "Date",
            "Possession",
            "Ticker",
            "Return",
            "Cumulative Return",
            "Compound Return",
            "Balance",
            "Drawdown",
        ]
        available = ["Model", "Offensive", "Defensive", "VFINX"]
        assert {self._monthly_header_row(workbook[name]) for name in available} == {
            model_header_row
        }
        for name in available:
            assert workbook[name]._charts
            assert {chart.anchor._from.col for chart in workbook[name]._charts} == {10}
        assert len(workbook["Model"]._charts) == 7
        formulas = [
            formula
            for rule_group in workbook["VFINX"].conditional_formatting
            for rule in rule_group.rules
            for formula in rule.formula
        ]
        assert (
            'ISNUMBER(FIND(" VFINX "," "&INDIRECT("Model!$C"&(ROW()-0))&" "))'
        ) in formulas
        workbook.close()

    def test_rendered_active_columns_and_sign_cf_ranges(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        n = 24
        path = ExcelPresenter().render(
            _make_backtest_result(n=n),
            _make_metrics(n=n),
            model=_make_model(),
            output_dir=tmp_path,
        )
        workbook = openpyxl.load_workbook(path)
        worksheet = workbook["Model"]
        annual_header = self._annual_header_row(worksheet)
        monthly_header = self._monthly_header_row(worksheet)
        assert annual_header is not None
        assert monthly_header is not None
        assert worksheet.cell(annual_header, 7).value == "Active Return"
        assert worksheet.cell(monthly_header, 9).value == "Active Return"

        ranges = {
            str(formatting.sqref) for formatting in worksheet.conditional_formatting
        }
        assert f"G{annual_header + 1}:G{annual_header + 2}" in ranges
        assert f"I{monthly_header + 1}:I{monthly_header + n}" in ranges
        workbook.close()

    def test_benchmark_asset_entry_omits_active_columns(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        metrics = _make_metrics(n=12)
        benchmark_asset = _make_metrics(model_name="VFINX", n=12, with_benchmark=False)
        benchmark_asset.active_period_returns = None
        benchmark_asset.active_annual_returns = None
        metrics.asset_metrics = {"VFINX": benchmark_asset}
        path = ExcelPresenter().render(
            _make_backtest_result(n=12),
            metrics,
            model=_make_model(),
            output_dir=tmp_path,
            include_asset_tabs=True,
        )
        workbook = openpyxl.load_workbook(path)
        worksheet = workbook["VFINX"]
        annual_header = self._annual_header_row(worksheet)
        monthly_header = self._monthly_header_row(worksheet)
        assert annual_header is not None
        assert monthly_header is not None
        assert "Active Return" not in [cell.value for cell in worksheet[annual_header]]
        assert "Active Return" not in [cell.value for cell in worksheet[monthly_header]]
        assert len(worksheet._charts) == 5
        workbook.close()

    def test_chart_column_reserves_active_width_when_only_spoke_has_data(
        self, tmp_path
    ):
        openpyxl = pytest.importorskip("openpyxl")
        metrics = _make_metrics(n=12)
        metrics.active_period_returns = None
        metrics.active_annual_returns = None
        spoke_metrics = _make_metrics(n=12, with_benchmark=False)
        metrics.universe_metrics = {COL_KEY_OFFENSIVE: spoke_metrics}
        path = ExcelPresenter().render(
            _make_backtest_result(n=12),
            metrics,
            model=_make_model(),
            output_dir=tmp_path,
        )
        workbook = openpyxl.load_workbook(path)
        assert {chart.anchor._from.col for chart in workbook["Model"]._charts} == {10}
        assert {chart.anchor._from.col for chart in workbook["Offensive"]._charts} == {
            10
        }
        workbook.close()

    def test_multi_asset_taa_writes_joined_model_and_possession_labels(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        result = _make_backtest_result(n=12)
        result.allocations.chosen_assets["final_asset_2"] = "VGTSX"
        result.decision_data.final_assets["final_asset_1"] = "VFINX"
        result.decision_data.final_assets["final_asset_2"] = "VGTSX"
        model = replace(
            _make_model(),
            num_assets=2,
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
        )

        path = ExcelPresenter().render(
            result, _make_metrics(n=12), model=model, output_dir=tmp_path
        )
        workbook = openpyxl.load_workbook(path, read_only=True)
        model_sheet = workbook["Model"]
        model_header_row = self._monthly_header_row(model_sheet)
        assert model_header_row is not None
        model_headers = [cell.value for cell in model_sheet[model_header_row]]
        ticker_column = model_headers.index("Ticker") + 1
        assert model_sheet.cell(model_header_row + 1, ticker_column).value == (
            "VFINX VGTSX"
        )

        possession_sheet = workbook["Possession Signals"]
        possession_headers = [cell.value for cell in possession_sheet[2]]
        asset_signal_column = possession_headers.index("Asset Signal") + 1
        assert possession_sheet.cell(3, asset_signal_column).value == "VFINX VGTSX"
        workbook.close()

    @pytest.mark.parametrize("membership", [False, True])
    def test_multi_asset_portfolio_keeps_slot_one_label_and_highlight_anchor(
        self, tmp_path, membership
    ):
        openpyxl = pytest.importorskip("openpyxl")
        member_windows = ((date(1990, 1, 1), None),) if membership else None
        tickers = [
            TickerConfig(ticker="VFINX", source="YF", membership=member_windows),
            TickerConfig(ticker="VGTSX", source="YF", membership=member_windows),
        ]
        model = replace(
            _make_model(),
            strategy="PORTFOLIO",
            taa_config=None,
            portfolio_config=PortfolioConfig(weights=[] if membership else [50, 50]),
            tickers=tickers,
            offensive_tickers=[],
            defensive_tickers=[],
            num_assets=2,
        )
        result = _make_backtest_result(n=12)
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        result.allocations.chosen_assets = pd.DataFrame(
            {"final_asset_1": "VFINX", "final_asset_2": "VGTSX"},
            index=result.allocations.chosen_assets.index,
        )
        metrics = _make_metrics(n=12)
        metrics.asset_metrics = {ticker.ticker: metrics for ticker in tickers}

        path = ExcelPresenter().render(
            result,
            metrics,
            model=model,
            output_dir=tmp_path,
            include_asset_tabs=True,
        )
        workbook = openpyxl.load_workbook(path)
        model_sheet = workbook["Model"]
        model_header_row = self._monthly_header_row(model_sheet)
        assert model_header_row is not None
        headers = [cell.value for cell in model_sheet[model_header_row]]
        ticker_column = headers.index("Ticker") + 1
        assert model_sheet.cell(model_header_row + 1, ticker_column).value == "VFINX"

        formulas = [
            formula
            for group in workbook["VGTSX"].conditional_formatting
            for rule in group.rules
            for formula in rule.formula
        ]
        assert (
            'ISNUMBER(FIND(" VGTSX "," "&INDIRECT("Model!$B"&(ROW()-0))&" "))'
        ) in formulas
        workbook.close()

    @pytest.mark.parametrize("strategy", ["ASSET", "PORTFOLIO"])
    @pytest.mark.parametrize("with_provenance", [False, True])
    def test_buy_and_hold_model_uses_universal_ticker_anchor(
        self, tmp_path, strategy, with_provenance
    ):
        openpyxl = pytest.importorskip("openpyxl")
        if with_provenance:
            result = _make_result_with_source_tickers(n=12)
            for frame in (
                result.period_returns_df,
                result.portfolio_values_df,
                result.drawdown_df,
            ):
                frame["SPY"] = frame[COL_KEY_MODEL]
        else:
            result = _make_backtest_result(
                n=12, tickers=["SPY", "VFINX", "VBMFX", "CASH"]
            )
            result.allocations.chosen_assets["final_asset_1"] = "SPY"
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        model = replace(
            _make_model(),
            strategy=strategy,
            tickers=[TickerConfig(ticker="SPY", source="YF")],
            offensive_tickers=[],
            defensive_tickers=[],
            taa_config=None,
            portfolio_config=(
                PortfolioConfig(weights=[100]) if strategy == "PORTFOLIO" else None
            ),
        )
        metrics = _make_metrics(n=12)
        metrics.asset_metrics = {"SPY": metrics}
        path = ExcelPresenter().render(
            result,
            metrics,
            model=model,
            output_dir=tmp_path,
            include_asset_tabs=True,
        )
        workbook = openpyxl.load_workbook(path)

        header_row = self._monthly_header_row(workbook["Model"])
        assert header_row is not None
        assert [cell.value for cell in workbook["Model"][header_row][:3]] == [
            "Date",
            "Ticker",
            "Return",
        ]
        formulas = [
            formula
            for group in workbook["SPY"].conditional_formatting
            for rule in group.rules
            for formula in rule.formula
        ]
        assert (
            'ISNUMBER(FIND(" SPY "," "&INDIRECT("Model!$B"&(ROW()-0))&" "))'
        ) in formulas
        assert {chart.anchor._from.col for chart in workbook["Model"]._charts} == {9}
        workbook.close()

    def test_empty_allocation_does_not_warn(self):
        """ASSET (single buy-and-hold) models have no allocation breakdown, so
        the allocation table renders with zero data rows. It must still be padded
        so xlsxwriter does not warn 'Must have at least one data row' (regression
        for the warning seen on SAVINGS/CD/VFINX --excel-results)."""
        import warnings

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            metrics.allocation_stats = {}  # -> build_allocation_table returns 0 rows
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                ExcelPresenter().render(
                    result, metrics, model=_make_model(), output_dir=Path(tmpdir)
                )
            assert not any("at least one data row" in str(w.message) for w in caught), [
                str(w.message) for w in caught
            ]

    def test_filename_matches_run_id(self):
        run_id = "TestModel_Results_20260319T120000"
        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24, run_id=run_id)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert any(run_id in f.name for f in files)

    def test_file_is_valid_xlsx_with_hub_sheets(self):
        """File produced by xlsxwriter contains all expected hub tab names."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

            import shutil

            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            # Hub tabs always present
            assert "Model" in wb.sheetnames
            assert "Parameters" in wb.sheetnames
            assert "Metrics" in wb.sheetnames
            assert "Possession Signals" in wb.sheetnames
            assert "Offensive" in wb.sheetnames
            assert "Defensive" in wb.sheetnames
            wb.close()

    def test_model_tab_chart_series_order(self):
        import warnings

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            model = _make_model()
            bm_ticker = model.benchmark_ticker.ticker
            metrics.asset_metrics = {
                bm_ticker: _make_metrics(
                    model_name=bm_ticker,
                    n=24,
                    with_benchmark=False,
                )
            }
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                path = ExcelPresenter().render(
                    result,
                    metrics,
                    model=model,
                    output_dir=Path(tmpdir),
                )
            assert not any(
                "Unknown worksheet reference" in str(warning.message)
                for warning in caught
            )

            namespace = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
            with zipfile.ZipFile(path) as archive:
                chart_parts = sorted(
                    name
                    for name in archive.namelist()
                    if name.startswith("xl/charts/chart") and name.endswith(".xml")
                )
                series_orders = [
                    [
                        node.text
                        for node in ET.fromstring(archive.read(part)).findall(
                            ".//c:ser/c:tx//c:v", namespace
                        )
                    ]
                    for part in chart_parts
                ]

        model_name = _model_display(model)
        benchmark_name = _benchmark_display(model)
        for series_names in series_orders:
            if model_name in series_names and benchmark_name in series_names:
                assert series_names.index(model_name) < series_names.index(
                    benchmark_name
                )
        assert series_orders.count([model_name, benchmark_name]) == 5

    def test_real_nan_cells_are_blank_on_metrics_sheet(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            metrics.real_end_balance = float("nan")
            metrics.real_cagr = float("nan")
            assert metrics.benchmark_metrics is not None
            metrics.benchmark_metrics.real_end_balance = float("nan")
            metrics.benchmark_metrics.real_cagr = float("nan")
            ExcelPresenter().render(
                result,
                metrics,
                model=_make_model(),
                output_dir=Path(tmpdir),
            )
            path = next(Path(tmpdir).glob("*.xlsx"))
            wb = openpyxl.load_workbook(path, data_only=True)
            ws = wb["Metrics"]
            rows = {
                row[0].value: (row[1].value, row[2].value)
                for row in ws.iter_rows(min_col=1, max_col=3)
            }
            assert rows["Real End Balance"] == (None, None)
            assert rows["Real CAGR (inflation-adjusted)"] == (None, None)
            wb.close()

    def test_inflation_header_is_on_every_populated_hub_and_asset_tab(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            metrics.universe_metrics = {
                COL_KEY_OFFENSIVE: _make_metrics(with_benchmark=False),
                COL_KEY_DEFENSIVE: _make_metrics(with_benchmark=False),
            }
            metrics.asset_metrics = {
                "VFINX": _make_metrics(model_name="VFINX", with_benchmark=False)
            }
            ExcelPresenter().render(
                result,
                metrics,
                model=_make_model(),
                output_dir=Path(tmpdir),
            )
            path = next(Path(tmpdir).glob("*.xlsx"))
            wb = openpyxl.load_workbook(path, read_only=True)
            for sheet_name in ("Model", "Offensive", "Defensive", "VFINX"):
                values = {
                    cell.value for row in wb[sheet_name].iter_rows() for cell in row
                }
                assert "Inflation" in values
            wb.close()

    def test_sheet_order_has_model_first(self):
        """Model tab is always the first (leftmost) sheet."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for sheet-order validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            import shutil

            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert wb.sheetnames[0] == "Model"
            wb.close()

    def test_output_dir_created_if_missing(self):
        """render() creates output_dir if it does not exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            new_dir = Path(tmpdir) / "new_subdir" / "deep"
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=new_dir
            )
            assert new_dir.exists()
            assert len(list(new_dir.glob("*.xlsx"))) == 1

    def test_asset_tabs_written_for_each_ticker(self):
        """Each asset ticker in asset_metrics gets its own hub sheet."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            # Inject minimal asset_metrics for two tickers
            m_vfinx = _make_metrics(model_name="VFINX", n=24, with_benchmark=False)
            m_vbmfx = _make_metrics(model_name="VBMFX", n=24, with_benchmark=False)
            metrics.asset_metrics = {"VFINX": m_vfinx, "VBMFX": m_vbmfx}
            ExcelPresenter().render(
                result,
                metrics,
                model=_make_model(),
                output_dir=Path(tmpdir),
                include_asset_tabs=True,
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            import shutil

            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert "VFINX" in wb.sheetnames
            assert "VBMFX" in wb.sheetnames
            wb.close()


class TestAssetTabSelection:
    @staticmethod
    def _metrics(*tickers: str, n: int = 24) -> MetricsResult:
        metrics = _make_metrics(n=n)
        metrics.asset_metrics = {
            ticker: _make_metrics(model_name=ticker, n=n, with_benchmark=False)
            for ticker in tickers
        }
        return metrics

    @staticmethod
    def _render_names(
        output_dir: Path,
        result: BacktestResult,
        metrics: MetricsResult,
        model: Model,
        *,
        include_asset_tabs: bool = False,
    ) -> tuple[Path, list[str]]:
        openpyxl = pytest.importorskip("openpyxl")
        path = ExcelPresenter().render(
            result,
            metrics,
            model=model,
            output_dir=output_dir,
            include_asset_tabs=include_asset_tabs,
        )
        workbook = openpyxl.load_workbook(path, read_only=True)
        names = list(workbook.sheetnames)
        workbook.close()
        return path, names

    @staticmethod
    def _benchmark_model() -> Model:
        return replace(
            _make_model(),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
            defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
        )

    def test_default_keeps_only_benchmark_and_gated_risk_free(self, tmp_path):
        model = self._benchmark_model()
        result = _make_backtest_result(n=24, tickers=["SPY", "DTB3", "VFINX", "VBMFX"])
        metrics = self._metrics("SPY", "DTB3", "VFINX", "VBMFX")

        _, names = self._render_names(tmp_path, result, metrics, model)

        assert names[names.index("Defensive") + 1 :] == ["DTB3", "SPY"]
        assert "VFINX" not in names
        assert "VBMFX" not in names

    def test_forced_mode_writes_every_eligible_asset_sorted(self, tmp_path):
        model = self._benchmark_model()
        result = _make_backtest_result(n=24, tickers=["SPY", "DTB3", "VFINX", "VBMFX"])
        metrics = self._metrics("SPY", "DTB3", "VFINX", "VBMFX")

        _, names = self._render_names(
            tmp_path,
            result,
            metrics,
            model,
            include_asset_tabs=True,
        )

        assert names[names.index("Defensive") + 1 :] == [
            "DTB3",
            "SPY",
            "VBMFX",
            "VFINX",
        ]

    @pytest.mark.parametrize("strategy", ["ASSET", "PORTFOLIO"])
    @pytest.mark.parametrize("include_asset_tabs", [False, True])
    def test_buy_and_hold_risk_free_gate_still_applies(
        self, tmp_path, strategy, include_asset_tabs
    ):
        model = replace(
            _make_model(),
            strategy=strategy,
            taa_config=None,
            portfolio_config=(
                PortfolioConfig(weights=[100]) if strategy == "PORTFOLIO" else None
            ),
            tickers=[TickerConfig(ticker="SPY", source="YF")],
            offensive_tickers=[],
            defensive_tickers=[],
        )
        result = _make_backtest_result(n=24, tickers=["VFINX", "DTB3", "SPY"])
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        metrics = self._metrics("VFINX", "DTB3", "SPY")

        _, names = self._render_names(
            tmp_path,
            result,
            metrics,
            model,
            include_asset_tabs=include_asset_tabs,
        )

        assert "DTB3" not in names
        assert "VFINX" in names

    @pytest.mark.parametrize("include_asset_tabs", [False, True])
    def test_missing_asset_metrics_writes_no_benchmark_tab(
        self, tmp_path, include_asset_tabs
    ):
        metrics = _make_metrics(n=24)
        metrics.asset_metrics = None

        _, names = self._render_names(
            tmp_path,
            _make_backtest_result(n=24),
            metrics,
            _make_model(),
            include_asset_tabs=include_asset_tabs,
        )

        assert "VFINX" not in names

    @pytest.mark.parametrize(
        ("include_asset_tabs", "expected_message"),
        [(False, "2 asset tabs omitted"), (True, None)],
    )
    def test_omission_log_only_in_suppressed_mode(
        self, tmp_path, caplog, include_asset_tabs, expected_message
    ):
        model = self._benchmark_model()
        result = _make_backtest_result(n=24, tickers=["SPY", "DTB3", "VFINX", "VBMFX"])
        metrics = self._metrics("SPY", "DTB3", "VFINX", "VBMFX")

        with caplog.at_level("INFO"):
            self._render_names(
                tmp_path,
                result,
                metrics,
                model,
                include_asset_tabs=include_asset_tabs,
            )

        messages = [record.getMessage() for record in caplog.records]
        if expected_message is None:
            assert not any("asset tabs omitted" in message for message in messages)
        else:
            assert any(expected_message in message for message in messages)

    def test_model_sourced_benchmark_survives_suppression(self, tmp_path):
        model = replace(
            self._benchmark_model(),
            benchmark_ticker=TickerConfig(ticker="CORE", source="MODEL"),
        )
        result = _make_backtest_result(n=24, tickers=["CORE", "VFINX", "VBMFX"])
        metrics = self._metrics("CORE", "VFINX", "VBMFX")

        slim_path, slim_names = self._render_names(
            tmp_path / "slim", result, metrics, model
        )
        _, full_names = self._render_names(
            tmp_path / "full",
            result,
            metrics,
            model,
            include_asset_tabs=True,
        )

        assert slim_names[slim_names.index("Defensive") + 1 :] == ["CORE"]
        assert {"CORE", "VBMFX", "VFINX"}.issubset(full_names)
        namespace = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
        with zipfile.ZipFile(slim_path) as archive:
            series_orders = [
                [
                    node.text
                    for node in ET.fromstring(archive.read(part)).findall(
                        ".//c:ser/c:tx//c:v", namespace
                    )
                ]
                for part in archive.namelist()
                if part.startswith("xl/charts/chart") and part.endswith(".xml")
            ]
        assert [model.name, "Benchmark (CORE)"] in series_orders

    @pytest.mark.parametrize("include_asset_tabs", [False, True])
    def test_benchmark_universe_identity_writes_one_tab(
        self, tmp_path, include_asset_tabs
    ):
        model = _make_model()
        metrics = self._metrics("VFINX", "VBMFX")

        _, names = self._render_names(
            tmp_path,
            _make_backtest_result(n=24),
            metrics,
            model,
            include_asset_tabs=include_asset_tabs,
        )

        assert names.count("VFINX") == 1

    @pytest.mark.parametrize("include_asset_tabs", [False, True])
    def test_benchmark_risk_free_identity_writes_one_tab(
        self, tmp_path, include_asset_tabs
    ):
        base_model = _make_model()
        risk_free = base_model.risk_free_ticker.ticker
        model = replace(base_model, benchmark_ticker=base_model.risk_free_ticker)
        result = _make_backtest_result(n=24, tickers=[risk_free, "VFINX", "VBMFX"])
        metrics = self._metrics(risk_free, "VFINX", "VBMFX")

        _, names = self._render_names(
            tmp_path,
            result,
            metrics,
            model,
            include_asset_tabs=include_asset_tabs,
        )

        assert names.count(risk_free) == 1


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    def test_no_benchmark_summary_row_still_works(self):
        """build_summary_row works fine with no benchmark in MetricsResult."""
        metrics = _make_metrics(with_benchmark=False)
        row = build_summary_row(metrics, _make_model())
        assert "CAGR" in row

    def test_annual_table_missing_period_returns_df_returns_none(self):
        result = _make_backtest_result(n=12)
        result.period_returns_df = None
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is None

    def test_annual_table_missing_portfolio_values_df_returns_none(self):
        result = _make_backtest_result(n=12)
        result.portfolio_values_df = None
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is None

    def test_monthly_table_missing_drawdown_df_returns_none(self):
        result = _make_backtest_result(n=12)
        result.drawdown_df = None
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert df is None

    def test_render_without_benchmark_columns(self):
        """render() completes without error when benchmark columns are absent."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            bm_ticker = _make_model().benchmark_ticker.ticker
            result.period_returns_df = result.period_returns_df.drop(
                columns=[bm_ticker]
            )
            result.portfolio_values_df = result.portfolio_values_df.drop(
                columns=[bm_ticker]
            )
            result.drawdown_df = result.drawdown_df.drop(columns=[bm_ticker])
            metrics = _make_metrics(n=24, with_benchmark=False)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_with_many_tickers(self):
        """render() handles BacktestResult with many ticker columns."""
        tickers = ["VFINX", "VGTSX", "VBMFX", "CASH", "IEF", "GLD"]
        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24, tickers=tickers)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_none_tab_metrics_writes_placeholder(self):
        """A hub sheet with tab_metrics=None writes a placeholder message, not a crash."""
        pytest.importorskip("openpyxl")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            # Force Offensive metrics to None
            metrics.universe_metrics = {
                COL_KEY_OFFENSIVE: None,
                COL_KEY_DEFENSIVE: None,
            }
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1  # should not crash


# ===========================================================================
# TestPossessionTickerOrder
# ===========================================================================


class TestPossessionTickerOrder:
    """_possession_ticker_order returns correctly ordered, deduplicated tickers."""

    def test_basic_order(self):
        """Derived possession is risk-free followed by offensive model order."""
        model = Model(
            name="T",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
            defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
        )
        result = _possession_ticker_order(model)
        assert result == ["CASH", "VFINX", "VGTSX"]

    def test_possession_tickers_after_risk_free(self):
        """Explicit possession universe tickers follow the risk-free ticker."""
        model = Model(
            name="T",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            possession_tickers=[TickerConfig(ticker="VEIEX", source="YF")],
            offensive_tickers=[TickerConfig(ticker="VFINX", source="YF")],
            defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
        )
        result = _possession_ticker_order(model)
        assert result == ["CASH", "VEIEX"]

    def test_deduplication_rf_in_derived_possession(self):
        """Risk-free ticker appearing in offensive is not duplicated."""
        model = Model(
            name="T",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            offensive_tickers=[
                TickerConfig(ticker="CASH", source="PV"),
                TickerConfig(ticker="VFINX", source="YF"),
            ],
        )
        result = _possession_ticker_order(model)
        assert result.count("CASH") == 1
        assert result[0] == "CASH"

    def test_derived_possession_preserves_offensive_order(self):
        """Derived possession preserves offensive model order."""
        model = Model(
            name="T",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            offensive_tickers=[
                TickerConfig(ticker="VGTSX", source="YF"),
                TickerConfig(ticker="VFINX", source="YF"),
            ],
            defensive_tickers=[],
        )
        result = _possession_ticker_order(model)
        assert result == ["CASH", "VGTSX", "VFINX"]

    def test_empty_universes(self):
        """Only risk-free ticker when all universes are empty."""
        model = Model(
            name="T",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        )
        result = _possession_ticker_order(model)
        assert result == ["CASH"]


# ===========================================================================
# TestJoinSlotLabels
# ===========================================================================


class TestJoinSlotLabels:
    def test_joins_filled_slots_in_order_and_ignores_gaps(self):
        index = _monthly_index(4)
        slots = pd.DataFrame(
            [
                ["SPY", "EFA", None],
                ["SPY", None, None],
                [None, "BOND", None],
                [np.nan, None, ""],
            ],
            index=index,
            columns=["final_asset_1", "final_asset_2", "final_asset_3"],
            dtype=object,
        )

        labels = _join_slot_labels(slots)

        assert labels.tolist() == ["SPY EFA", "SPY", "BOND", ""]
        assert labels.index.equals(index)
        assert labels.dtype == object

    def test_single_slot_values_are_verbatim_and_nulls_are_blank(self):
        slots = pd.DataFrame({"final_asset_1": ["SPY", None, np.nan, ""]}, dtype=object)

        assert _join_slot_labels(slots).tolist() == ["SPY", "", "", ""]


class TestLabelColumnWidth:
    def test_single_ticker_labels_keep_the_shared_minimum(self):
        labels = pd.Series(["SPY", "VFINX", None, ""], dtype=object)

        assert _label_column_width(labels) == 14
        assert _label_column_width(None) == 14
        assert _label_column_width(pd.Series([], dtype=object)) == 14

    def test_long_joined_labels_widen_past_the_minimum(self):
        labels = pd.Series(["VFINX VGTSX VBMFX", "SPY"], dtype=object)

        assert _label_column_width(labels) == len("VFINX VGTSX VBMFX") + 2

    def test_monthly_ticker_width_reads_the_ticker_column(self):
        monthly = pd.DataFrame({"Ticker": ["VFINX VGTSX VBMFX"], "Return": [0.01]})

        assert _monthly_ticker_width(monthly) == len("VFINX VGTSX VBMFX") + 2
        assert _monthly_ticker_width(None) == 14
        assert _monthly_ticker_width(pd.DataFrame({"Return": [0.01]})) == 14


# ===========================================================================
# TestBuildPossessionTable
# ===========================================================================


class TestBuildPossessionTable:
    """build_possession_table returns a correctly shaped and populated DataFrame."""

    def _make_result_with_preperiod(self, n: int = 12) -> tuple:
        """
        Build a BacktestResult where decision_data.final_possession includes
        n+1 rows: one pre-period (T₀) row at 1997-12-31 plus n live rows.
        """
        live_start = "1998-01-31"
        pre_start = "1997-12-31"

        live_idx = _monthly_index(n, start=live_start)
        full_idx = _monthly_index(n + 1, start=pre_start)

        model = _make_model()
        result = _make_backtest_result(n=n, start=live_start)

        # Override decision_data to include T₀ row
        dec = pd.DataFrame(
            {
                "signal_reason": ["best_asset"] * (n + 1),
                "final_reason": ["best_asset"] * (n + 1),
                "overridden": [False] * (n + 1),
                "override_cause": [None] * (n + 1),
            },
            index=full_idx,
        )
        assets = pd.DataFrame({"final_asset_1": ["VFINX"] * (n + 1)}, index=full_idx)
        poss = pd.Series(["offensive"] * (n + 1), index=full_idx)
        result.decision_data = DecisionData(
            decisions=dec,
            final_assets=assets,
            universe_assets={},
            final_possession=poss,
            trading_frequency="ME",
        )

        # Override indicator_data to match full_idx
        mi = pd.MultiIndex.from_product(
            [["VFINX", "VBMFX"], ["lbp_score"]],
            names=["ticker", "indicator"],
        )
        ind_df = pd.DataFrame(0.10, index=full_idx, columns=mi)
        result.indicator_data = IndicatorData(
            by_universe={"possession": ind_df},
            trading_frequency="ME",
        )

        return result, model, full_idx, live_idx

    def test_returns_dataframe(self):
        result, model, _, _ = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        assert df is not None
        assert isinstance(df, pd.DataFrame)

    def test_row_count_is_t0_plus_live(self):
        """Table has exactly n+1 rows: one T₀ row plus n live rows."""
        n = 12
        result, model, full_idx, live_idx = self._make_result_with_preperiod(n)
        df = build_possession_table(result, model)
        assert len(df) == n + 1

    def test_first_row_is_t0(self):
        """First row of table is T₀ (the period immediately before live_index[0])."""
        result, model, full_idx, live_idx = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        assert df.index[0] < live_idx[0]

    def test_second_row_is_t1(self):
        """Second row of table is T₁ (first live period)."""
        result, model, full_idx, live_idx = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        assert df.index[1] == live_idx[0]

    def test_excess_warmup_rows_trimmed(self):
        """When decision_data contains many warmup rows, only T₀ is included."""
        n = 6
        live_start = "1998-01-31"
        live_idx = _monthly_index(n, start=live_start)
        # Build decision_data with 13 warmup rows (1997-01-31 .. 1997-12-31) + n live
        many_warmup_idx = _monthly_index(n + 13, start="1997-01-31")
        model = _make_model()
        result = _make_backtest_result(n=n, start=live_start)

        dec = pd.DataFrame(
            {
                "signal_reason": ["best_asset"] * len(many_warmup_idx),
                "final_reason": ["best_asset"] * len(many_warmup_idx),
                "overridden": [False] * len(many_warmup_idx),
                "override_cause": [None] * len(many_warmup_idx),
            },
            index=many_warmup_idx,
        )
        assets = pd.DataFrame(
            {"final_asset_1": ["VFINX"] * len(many_warmup_idx)}, index=many_warmup_idx
        )
        poss = pd.Series(["offensive"] * len(many_warmup_idx), index=many_warmup_idx)
        result.decision_data = DecisionData(
            decisions=dec,
            final_assets=assets,
            universe_assets={},
            final_possession=poss,
            trading_frequency="ME",
        )
        mi = pd.MultiIndex.from_product(
            [["VFINX", "VBMFX"], ["lbp_score"]],
            names=["ticker", "indicator"],
        )
        ind_df = pd.DataFrame(0.10, index=many_warmup_idx, columns=mi)
        result.indicator_data = IndicatorData(
            by_universe={"possession": ind_df}, trading_frequency="ME"
        )

        df = build_possession_table(result, model)
        # Should have exactly n+1 rows: one T₀ (1997-12-31) + n live
        assert len(df) == n + 1
        assert df.index[0] == live_idx[0] - pd.DateOffset(months=1)
        assert df.index[1] == live_idx[0]

    def test_required_columns_present(self):
        """Table has ticker scores plus possession and asset signals."""
        result, model, _, _ = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        assert "Possession" not in df.columns
        assert "Asset" not in df.columns
        assert "Possession Signal" in df.columns
        assert "Asset Signal" in df.columns

    def test_ticker_columns_present(self):
        """Each ticker from _possession_ticker_order appears as a column."""
        result, model, _, _ = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        ticker_order = _possession_ticker_order(model)
        for t in ticker_order:
            if t in ["VFINX", "VBMFX"]:  # only those in indicator_data
                assert t in df.columns, f"Missing ticker column: {t}"

    def test_t0_row_has_signal_columns(self):
        """The T₀ row has Possession Signal and Asset Signal populated."""
        result, model, full_idx, _ = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        t0 = full_idx[0]
        assert df.loc[t0, "Possession Signal"] != ""
        assert df.loc[t0, "Asset Signal"] != ""

    def test_multi_asset_signal_joins_every_filled_slot(self):
        result, model, full_idx, _ = self._make_result_with_preperiod()
        result.decision_data.final_assets["final_asset_2"] = "VGTSX"
        model = replace(
            model,
            num_assets=2,
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
        )

        table = build_possession_table(result, model)

        assert table is not None
        assert (table.loc[full_idx, "Asset Signal"] == "VFINX VGTSX").all()

    def test_canary_columns_and_scores_come_only_from_possession(self):
        """Explicit possession excludes separate offensive and defensive scores."""
        model = Model(
            name="Canary",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            possession_tickers=[
                TickerConfig(ticker="CAN2", source="YF"),
                TickerConfig(ticker="CAN1", source="YF"),
            ],
            offensive_tickers=[TickerConfig(ticker="OFF", source="YF")],
            defensive_tickers=[TickerConfig(ticker="DEF", source="YF")],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        result = _make_backtest_result(n=3)
        index = result.period_returns.index
        result.indicator_data = IndicatorData(
            by_universe={
                "possession": _make_indicator_frame(
                    index, {"CASH": 0.01, "CAN2": 0.12, "CAN1": 0.11}
                ),
                "offensive": _make_indicator_frame(index, {"OFF": 9.0}),
                "defensive": _make_indicator_frame(index, {"DEF": -9.0}),
            },
            trading_frequency="ME",
        )

        table = build_possession_table(result, model)

        assert table is not None
        assert list(table.columns) == [
            "CASH",
            "CAN2",
            "CAN1",
            "Possession Signal",
            "Asset Signal",
        ]
        assert table.iloc[0]["CAN2"] == 0.12
        assert "OFF" not in table.columns
        assert "DEF" not in table.columns

    def test_derived_possession_columns_preserve_offensive_order(self):
        """Blank possession_tickers derives rf plus offensive model order."""
        model = Model(
            name="Derived",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            offensive_tickers=[
                TickerConfig(ticker="OFF2", source="YF"),
                TickerConfig(ticker="OFF1", source="YF"),
            ],
            defensive_tickers=[TickerConfig(ticker="DEF", source="YF")],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        result = _make_backtest_result(n=3)
        index = result.period_returns.index
        result.indicator_data = IndicatorData(
            by_universe={
                "possession": _make_indicator_frame(
                    index, {"CASH": 0.01, "OFF2": 0.12, "OFF1": 0.11}
                ),
                "offensive": _make_indicator_frame(index, {"OFF2": 8.0, "OFF1": 7.0}),
                "defensive": _make_indicator_frame(index, {"DEF": -9.0}),
            },
            trading_frequency="ME",
        )

        table = build_possession_table(result, model)

        assert table is not None
        assert list(table.columns[:3]) == ["CASH", "OFF2", "OFF1"]
        assert table.iloc[0]["OFF2"] == 0.12

    def test_missing_possession_score_renders_blank_configured_column(self):
        """A configured ticker dropped from IndicatorData remains a blank column."""
        model = Model(
            name="Missing",
            description="",
            strategy="XDM",
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            possession_tickers=[
                TickerConfig(ticker="CAN", source="YF"),
                TickerConfig(ticker="MISSING", source="YF"),
            ],
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        result = _make_backtest_result(n=3)
        index = result.period_returns.index
        result.indicator_data = IndicatorData(
            by_universe={
                "possession": _make_indicator_frame(index, {"CASH": 0.01, "CAN": 0.12})
            },
            trading_frequency="ME",
        )

        table = build_possession_table(result, model)

        assert table is not None
        assert "MISSING" in table.columns
        assert table["MISSING"].isna().all()

    def test_returns_none_when_indicator_data_is_none(self, caplog):
        """Returns None when result.indicator_data is None."""
        result, model, _, _ = self._make_result_with_preperiod()
        result.indicator_data = None
        with caplog.at_level("WARNING", logger="tassall.presentation"):
            df = build_possession_table(result, model)
        assert df is None
        assert (
            "build_possession_table: result.indicator_data is None - "
            "Possession Signals tab will be empty."
        ) in caplog.messages

    def test_returns_none_when_possession_frame_is_missing(self):
        result, model, _, _ = self._make_result_with_preperiod()
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        assert build_possession_table(result, model) is None

    def test_indicator_scores_are_numeric(self):
        """Ticker score columns contain numeric (float) values for non-T₀ rows."""
        result, model, _, live_idx = self._make_result_with_preperiod()
        df = build_possession_table(result, model)
        for ticker in ["VFINX", "VBMFX"]:
            if ticker in df.columns:
                val = df.loc[live_idx[0], ticker]
                assert isinstance(val, float), (
                    f"{ticker} score should be float, got {type(val)}"
                )


# ===========================================================================
# TestWritePossessionSheet
# ===========================================================================


class TestWriteTradesSheet:
    @staticmethod
    def _render(tmp_path: Path, report: ModelTradesReport | None):
        openpyxl = pytest.importorskip("openpyxl")
        metrics = _make_metrics()
        metrics.trades_report = report
        path = ExcelPresenter().render(
            _make_backtest_result(n=24), metrics, _make_model(), output_dir=tmp_path
        )
        return openpyxl.load_workbook(path)

    def test_trades_sheet_order_log_and_signal_context(self, tmp_path):
        wb = self._render(tmp_path, _make_trades_report(partial=True))

        assert wb.sheetnames[3:6] == ["Metrics", "Trades", "Possession Signals"]
        ws = wb["Trades"]
        assert ws["A1"].value == "Test Model Trades"
        assert [ws.cell(4, col).value for col in range(1, 10)] == [
            "#",
            "Start Date",
            "End Date",
            "Duration",
            "Possession",
            "Asset",
            "Model Return",
            "Benchmark Return",
            "Excess Return",
        ]
        assert ws["A5"].value == 1
        assert ws["A6"].value == 2
        assert ws["H5"].value is None
        assert ws["I5"].value is None
        assert ws["A9"].value == "Current Model Signal - as of 2026-08-14"
        assert ws["A10"].value == "Next: offensive - SPY"
        assert ws["A12"].value == (
            "Possession Gate (1 positive, threshold 1 -> offensive)"
        )
        values = [cell.value for row in ws.iter_rows() for cell in row]
        assert "Current Model Signal - as of 2026-08-14" in values
        assert "Next: offensive - SPY" in values
        assert "Possession Gate (1 positive, threshold 1 -> offensive)" in values
        assert any(
            cell.value == "SPY" and cell.fill.fgColor.rgb == "FFFDF0CF"
            for row in ws.iter_rows()
            for cell in row
        )
        assert ws["F6"].value == "SPY"
        assert ws["F6"].alignment.wrap_text is None
        assert ws.row_dimensions[6].height is None

    def test_holding_formatter_preserves_single_and_itemizes_multi(self):
        assert _format_holding_cell(("SPY",), (1.0,)) == ("SPY", False)
        assert _format_holding_cell(("SPY", "VEU", "BND"), (1 / 3, 1 / 3, 1 / 3)) == (
            "33.33% SPY\n33.33% VEU\n33.33% BND",
            True,
        )

    def test_multi_asset_trade_cell_and_next_block(self, tmp_path):
        report = _make_trades_report(
            partial=False,
            selected_assets=("SPY", "VEU"),
            selected_weights=(0.5, 0.5),
        )
        ws = self._render(tmp_path, report)["Trades"]

        assert ws["F6"].value == "50.00% SPY\n50.00% VEU"
        assert ws["F6"].alignment.wrap_text
        assert ws.row_dimensions[6].height == 30
        assert ws["A8"].value == "Current Model Signal - as of 2026-08-14"
        assert ws["A9"].value == "Next: offensive -"
        assert ws["A10"].value == "50.00% SPY"
        assert ws["A11"].value == "50.00% VEU"
        assert ws["A12"].value is None  # blank separator, matching other branches
        assert ws["A13"].value == (
            "Possession Gate (1 positive, threshold 1 -> offensive)"
        )

    def test_partial_current_signal_suppresses_pick_and_uses_bad_style(self, tmp_path):
        wb = self._render(
            tmp_path,
            _make_trades_report(
                partial=True,
                selected_assets=("SPY", "VEU"),
                selected_weights=(0.5, 0.5),
                awaiting=["VEU", "PRWCX"],
            ),
        )
        ws = wb["Trades"]
        cell = ws["A10"]

        assert cell.value == ("Next: offensive - PARTIAL DATA (awaiting: VEU, PRWCX)")
        assert "SPY" not in cell.value
        assert cell.fill.fgColor.rgb == "FFFFC7CE"
        assert cell.font.color.rgb == "FF9C0006"
        assert cell.font.bold
        assert ws["A11"].value is None
        assert ws["A12"].value == (
            "Possession Gate (1 positive, threshold 1 -> offensive)"
        )
        wb.close()

    def test_open_trade_only_for_partial_final_episode(self, tmp_path):
        partial_ws = self._render(
            tmp_path / "partial", _make_trades_report(partial=True)
        )["Trades"]
        partial_values = [cell.value for row in partial_ws.iter_rows() for cell in row]
        assert "Open Trade" not in partial_values
        assert partial_ws["A5"].value == 1
        assert partial_ws["A6"].value == 2
        assert partial_ws["C6"].value == "open"
        assert partial_ws["D6"].value == 2
        assert partial_ws["A7"].value == (
            "partial - includes returns through 2026-08-14"
        )
        assert partial_ws["A8"].value is None
        assert partial_ws["A9"].value == ("Current Model Signal - as of 2026-08-14")
        assert partial_ws.tables["tbl_trades"].ref == "A4:I6"
        cf_ranges = {
            str(formatting.sqref) for formatting in partial_ws.conditional_formatting
        }
        assert "G5:I6" in cf_ranges

        completed_ws = self._render(
            tmp_path / "completed", _make_trades_report(partial=False)
        )["Trades"]
        completed_values = [
            cell.value for row in completed_ws.iter_rows() for cell in row
        ]
        assert "Open Trade" not in completed_values
        assert "partial - includes returns through 2026-08-14" not in completed_values
        assert completed_ws["A5"].value == 1
        assert completed_ws["A6"].value == 2
        assert completed_ws["C6"].value == datetime(2026, 8, 31)
        assert completed_ws["A7"].value is None
        assert completed_ws["A8"].value == ("Current Model Signal - as of 2026-08-14")

    def test_open_only_trade_renders_trade_log_table(self, tmp_path):
        ws = self._render(tmp_path, _make_trades_report(partial=True, open_only=True))[
            "Trades"
        ]

        assert ws["A3"].value == "Trade Log"
        assert [ws.cell(4, col).value for col in range(1, 10)] == [
            "#",
            "Start Date",
            "End Date",
            "Duration",
            "Possession",
            "Asset",
            "Model Return",
            "Benchmark Return",
            "Excess Return",
        ]
        assert ws["A5"].value == 1
        assert ws["C5"].value == "open"
        assert ws["A6"].value == "partial - includes returns through 2026-08-14"
        assert ws["A7"].value is None
        assert ws["A8"].value == "Current Model Signal - as of 2026-08-14"
        assert ws.tables["tbl_trades"].ref == "A4:I5"

    def test_empty_terminal_selection_renders_without_good_row(self, tmp_path):
        ws = self._render(
            tmp_path, _make_trades_report(partial=False, selected_assets=())
        )["Trades"]
        values = [cell.value for row in ws.iter_rows() for cell in row]

        assert "Next: offensive - no eligible asset" in values
        assert ws["A10"].value is None
        assert ws["A11"].value == (
            "Possession Gate (1 positive, threshold 1 -> offensive)"
        )
        assert not any(
            cell.fill.fgColor.rgb == "FFFDF0CF"
            for row in ws.iter_rows()
            for cell in row
        )

    @pytest.mark.parametrize(
        ("strategy", "num_assets", "frequency"),
        [
            ("XDM", 1, "W-FRI"),
            ("ASSET", 1, "ME"),
            ("PORTFOLIO", 1, "ME"),
        ],
    )
    def test_out_of_scope_model_has_no_trades_sheet(
        self, tmp_path, strategy, num_assets, frequency
    ):
        model = _make_model()
        model.strategy = strategy
        model.num_assets = num_assets
        model.trading_frequency = frequency
        metrics = _make_metrics()
        metrics.trades_report = None
        openpyxl = pytest.importorskip("openpyxl")
        path = ExcelPresenter().render(
            _make_backtest_result(n=24), metrics, model, output_dir=tmp_path
        )

        assert "Trades" not in openpyxl.load_workbook(path, read_only=True).sheetnames


class TestBuildRoleSignalsTable:
    @staticmethod
    def _result_with_role_frames(n=3):
        result = _make_backtest_result(n=n)
        full_index = _monthly_index(n + 1, start="1997-12-31")
        result.indicator_data = IndicatorData(
            by_universe={
                "possession": _make_indicator_frame(
                    full_index, {"VFINX": 0.1, "VBMFX": -0.1}
                ),
                "offensive": _make_indicator_frame(full_index, {"VFINX": 0.2}),
                "defensive": _make_indicator_frame(full_index, {"VBMFX": -0.2}),
            },
            trading_frequency="ME",
        )
        result.decision_data.final_possession = pd.Series(
            ["offensive"] * len(full_index), index=full_index
        )
        result.decision_data.final_assets = pd.DataFrame(
            {"final_asset_1": ["VFINX"] * len(full_index)}, index=full_index
        )
        result.decision_data.universe_assets = {
            "offensive": pd.DataFrame(
                {
                    "next_asset_1": ["VFINX"] * len(full_index),
                    "next_asset_2": ["VGTSX"] * len(full_index),
                },
                index=full_index,
            ),
            "defensive": pd.DataFrame(
                {
                    "next_asset_1": ["VBMFX"] * len(full_index),
                    "next_asset_2": ["CASH"] * len(full_index),
                },
                index=full_index,
            ),
        }
        return result

    def test_single_asset_name_scores_picks_and_blank_configured_ticker(self):
        result = self._result_with_role_frames()
        model = replace(
            _make_model(),
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
        )

        table = build_role_signals_table(result, model, Universe.OFFENSIVE)

        assert table is not None
        assert list(table.columns) == ["VFINX", "VGTSX", "Asset Signal"]
        assert len(table) == 4
        assert (table["VFINX"] == 0.2).all()
        assert table["VGTSX"].isna().all()
        assert (table["Asset Signal"] == "VFINX").all()

    def test_multi_asset_names_include_every_slot(self):
        result = self._result_with_role_frames()
        model = replace(_make_model(), num_assets=2, num_defensive_assets=2)

        table = build_role_signals_table(result, model, Universe.DEFENSIVE)

        assert table is not None
        assert list(table.columns) == [
            "VBMFX",
            "Asset Signal 1",
            "Asset Signal 2",
        ]
        assert (table["Asset Signal 1"] == "VBMFX").all()
        assert (table["Asset Signal 2"] == "CASH").all()

    def test_three_signal_tables_share_the_same_t0_and_live_index(self):
        result = self._result_with_role_frames()
        model = _make_model()

        possession = build_possession_table(result, model)
        offensive = build_role_signals_table(result, model, Universe.OFFENSIVE)
        defensive = build_role_signals_table(result, model, Universe.DEFENSIVE)

        assert possession is not None
        assert offensive is not None
        assert defensive is not None
        assert possession.index.equals(offensive.index)
        assert possession.index.equals(defensive.index)

    def test_missing_role_frame_returns_none(self):
        result = self._result_with_role_frames()
        result.indicator_data.by_universe.pop("offensive")
        assert (
            build_role_signals_table(result, _make_model(), Universe.OFFENSIVE) is None
        )


class TestWritePossessionSignalsSheet:
    """The Possession Signals sheet exposes decisions without hold columns."""

    @staticmethod
    def _render_and_load(tmp_path, result, model):
        openpyxl = pytest.importorskip("openpyxl")
        path = ExcelPresenter().render(
            result,
            _make_metrics(model_name=model.name, n=len(result.period_returns)),
            model=model,
            output_dir=tmp_path,
        )
        return openpyxl.load_workbook(path)

    @staticmethod
    def _cf_rules(ws):
        return [
            (str(formatting.sqref), rule)
            for formatting in ws.conditional_formatting
            for rule in formatting.rules
        ]

    @staticmethod
    def _score_range(ws) -> str:
        headers = [cell.value for cell in ws[2]]
        poss_signal_col = headers.index("Possession Signal") + 1
        last_score_letter = ws.cell(2, poss_signal_col - 1).column_letter
        return f"B3:{last_score_letter}{ws.max_row}"

    @staticmethod
    def _set_possession_winner(result, model, ticker="VFINX", row_offset=0):
        table = build_possession_table(result, model)
        assert table is not None
        ticker_cols = _possession_ticker_order(model)
        winners = pd.DataFrame(
            False, index=table.index, columns=ticker_cols, dtype=bool
        )
        winners.loc[table.index[row_offset], ticker] = True
        result.signal_data.possession_winners = winners
        return table

    def test_possession_sheet_exists_in_output(self):
        """render() always produces a Possession Signals sheet."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            import shutil

            files = list(Path(tmpdir).glob("*.xlsx"))
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert "Possession Signals" in wb.sheetnames
            wb.close()

    def test_possession_sheet_is_fifth_tab(self):
        """Possession Signals follows Metrics when Trades is absent."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available")

        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            import shutil

            files = list(Path(tmpdir).glob("*.xlsx"))
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert wb.sheetnames[4] == "Possession Signals"
            wb.close()

    def test_render_succeeds_with_none_indicator_data(self):
        """render() completes without error when indicator_data is None."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = _make_backtest_result(n=24)
            result.indicator_data = None
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(
                result, metrics, model=_make_model(), output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    @pytest.mark.parametrize(
        ("weighting", "expected_format"),
        [("PERF", "#,##0.00%"), ("RANK", "0.00")],
    )
    def test_score_number_format_tracks_possession_weighting(
        self, tmp_path, weighting, expected_format
    ):
        result = _make_backtest_result(n=4)
        model = _make_model(weighting=weighting)

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        headers = [cell.value for cell in ws[2]]
        poss_signal_col = headers.index("Possession Signal") + 1
        for col in range(2, poss_signal_col):
            assert ws.cell(3, col).number_format == expected_format
        wb.close()

    @pytest.mark.parametrize(
        ("weighting", "expected_format"),
        [("PERF", "#,##0.00%"), ("RANK", "0.00")],
    )
    def test_winner_cell_uses_gold_numeric_style(
        self, tmp_path, weighting, expected_format
    ):
        result = _make_backtest_result(n=4)
        model = _make_model(weighting=weighting)
        self._set_possession_winner(result, model)

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        headers = [cell.value for cell in ws[2]]
        winner = ws.cell(3, headers.index("VFINX") + 1)
        non_winner = ws.cell(3, headers.index(model.risk_free_ticker.ticker) + 1)

        assert winner.fill.fgColor.rgb == "FFFDF0CF"
        assert winner.font.bold is True
        assert winner.number_format == expected_format
        for side in (
            winner.border.left,
            winner.border.right,
            winner.border.top,
            winner.border.bottom,
        ):
            assert side.style == "thin"
            assert side.color is not None
            assert str(side.color.rgb).endswith("E0BC6A")
        assert non_winner.fill.fgColor.rgb != "FFFDF0CF"
        wb.close()

    def test_none_and_false_winners_use_normal_style(self, tmp_path):
        model = _make_model()
        none_result = _make_backtest_result(n=4)
        false_result = _make_backtest_result(n=4)
        table = build_possession_table(false_result, model)
        assert table is not None
        false_result.signal_data.possession_winners = pd.DataFrame(
            False,
            index=table.index,
            columns=_possession_ticker_order(model),
            dtype=bool,
        )
        assert false_result.indicator_data is not None
        false_result.indicator_data.by_universe["possession"].loc[
            table.index[0], ("VFINX", "lbp_score")
        ] = np.nan

        for subdir, result in (("none", none_result), ("false", false_result)):
            wb = self._render_and_load(tmp_path / subdir, result, model)
            ws = wb["Possession Signals"]
            headers = [cell.value for cell in ws[2]]
            cell = ws.cell(3, headers.index("VFINX") + 1)
            assert cell.fill.fgColor.rgb != "FFFDF0CF"
            wb.close()

    def test_winner_takes_precedence_over_terminal_warning(self, tmp_path):
        result = _make_backtest_result(n=4)
        model = _make_model()
        table = self._set_possession_winner(result, model, row_offset=-1)
        terminal = table.index[-1].date()
        result.price_data.coverage_gaps = [
            CoverageGap(
                ticker="VFINX",
                gap_type="partial",
                data_start=date(1998, 1, 1),
                data_end=terminal,
                window_start=date(1998, 1, 1),
                window_end=terminal,
            )
        ]

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        headers = [cell.value for cell in ws[2]]
        cell = ws.cell(ws.max_row, headers.index("VFINX") + 1)
        assert cell.fill.fgColor.rgb == "FFFDF0CF"
        assert cell.fill.fgColor.rgb != "FFFFEB9C"
        wb.close()

    def test_breadth_missing_rf_winner_column_is_false(self, tmp_path):
        result = _make_backtest_result(n=4)
        base = _make_model()
        assert base.taa_config is not None
        model = replace(
            base,
            taa_config=replace(base.taa_config, possession_mode="BREADTH"),
        )
        table = build_possession_table(result, model)
        assert table is not None
        result.signal_data.possession_winners = pd.DataFrame(
            {"VFINX": True}, index=table.index
        )

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        headers = [cell.value for cell in ws[2]]
        rf_cell = ws.cell(3, headers.index(model.risk_free_ticker.ticker) + 1)
        asset_cell = ws.cell(3, headers.index("VFINX") + 1)
        assert rf_cell.fill.fgColor.rgb != "FFFDF0CF"
        assert asset_cell.fill.fgColor.rgb == "FFFDF0CF"
        wb.close()

    def test_perf_cf_rules_have_exact_ranges_formulas_and_formats(self, tmp_path):
        result = _make_backtest_result(n=4)
        model = _make_model(weighting="PERF")

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        rules = self._cf_rules(ws)
        headers = [cell.value for cell in ws[2]]
        score_range = self._score_range(ws)
        possession_letter = ws.cell(
            2, headers.index("Possession Signal") + 1
        ).column_letter
        possession_range = f"{possession_letter}3:{possession_letter}{ws.max_row}"

        sign_rules = [
            (cell_range, rule) for cell_range, rule in rules if rule.type == "cellIs"
        ]
        assert len(sign_rules) == 2
        by_operator = {
            rule.operator: (cell_range, rule) for cell_range, rule in sign_rules
        }
        assert set(by_operator) == {"greaterThan", "lessThan"}
        for operator in ("greaterThan", "lessThan"):
            cell_range, rule = by_operator[operator]
            assert cell_range == score_range
            assert rule.formula == ["0"]
        assert str(by_operator["greaterThan"][1].dxf.font.color.rgb).endswith("006100")
        assert str(by_operator["lessThan"][1].dxf.font.color.rgb).endswith("9C0006")

        stance_rules = [
            (cell_range, rule)
            for cell_range, rule in rules
            if rule.type == "expression"
        ]
        assert len(stance_rules) == 2
        assert {cell_range for cell_range, _ in stance_rules} == {possession_range}
        assert {rule.formula[0] for _, rule in stance_rules} == {
            f'${possession_letter}3="offensive"',
            f'${possession_letter}3="defensive"',
        }
        wb.close()

    def test_rank_has_stance_cf_but_no_sign_or_winner_cf(self, tmp_path):
        result = _make_backtest_result(n=4)
        model = _make_model(weighting="RANK")

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        rules = self._cf_rules(ws)
        assert not [rule for _, rule in rules if rule.type == "cellIs"]
        stance_rules = [
            (cell_range, rule)
            for cell_range, rule in rules
            if rule.type == "expression"
        ]
        assert len(stance_rules) == 2
        headers = [cell.value for cell in ws[2]]
        stance_letter = ws.cell(2, headers.index("Possession Signal") + 1).column_letter
        assert {cell_range for cell_range, _ in stance_rules} == {
            f"{stance_letter}3:{stance_letter}{ws.max_row}"
        }
        wb.close()

    @pytest.mark.parametrize("strategy", ["ASSET", "PORTFOLIO"])
    def test_non_taa_empty_indicators_have_no_sign_cf(self, tmp_path, strategy):
        model = Model(
            name=f"{strategy} Test",
            description="",
            strategy=strategy,
            tickers=[TickerConfig(ticker="VFINX", source="YF")],
            portfolio_config=(
                PortfolioConfig(weights=[100]) if strategy == "PORTFOLIO" else None
            ),
        )
        result = _make_backtest_result(n=4)
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")

        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        rules = self._cf_rules(ws)
        assert not [rule for _, rule in rules if rule.type == "cellIs"]
        assert ws["A1"].value == "Possession Signals data not available."
        wb.close()

    def test_model_c_uses_default_perf_through_indicator_and_presentation(
        self, tmp_path
    ):
        default_lbp = LbpConfig(
            lengths=[1], units=["M"], weights=[100], weighting="PERF"
        )
        offensive_lbp = LbpConfig(
            lengths=[1], units=["M"], weights=[100], weighting="RANK"
        )
        model = Model(
            name="Model C",
            description="",
            strategy="XDM",
            start_date=date(1998, 1, 1),
            end_date=date(1998, 12, 31),
            offensive_tickers=[
                TickerConfig(ticker="SPY", source="YF"),
                TickerConfig(ticker="EFA", source="YF"),
            ],
            defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="YF"),
            indicators=["LBP"],
            taa_config=TaaConfig(
                default_lbp=default_lbp,
                offensive_lbp=offensive_lbp,
            ),
        )
        price_index = pd.date_range("1997-01-31", periods=36, freq="ME")
        price_frame = pd.DataFrame(
            {
                "CASH": [100.0 * (1.001**i) for i in range(36)],
                "SPY": [100.0 * (1.020**i) for i in range(36)],
                "EFA": [100.0 * (1.010**i) for i in range(36)],
                "VBMFX": [100.0 * (1.005**i) for i in range(36)],
            },
            index=price_index,
        )
        prices = PriceData(
            prices=price_frame,
            returns=price_frame.pct_change(),
            availability=pd.DataFrame(
                True, index=price_index, columns=price_frame.columns
            ),
            date_range=(price_index[0].date(), price_index[-1].date()),
            tickers=list(price_frame.columns),
            source_frequencies={ticker: "ME" for ticker in price_frame.columns},
        )

        indicator_data = IndicatorLayer().compute(prices, model)
        assert model.indicator_config(Universe.POSSESSION, "LBP") is default_lbp
        possession_scores = indicator_data.by_universe["possession"].xs(
            "lbp_score", axis=1, level="indicator"
        )
        assert set(possession_scores.columns) == {"CASH", "SPY", "EFA"}
        expected = price_frame[["CASH", "SPY", "EFA"]].pct_change(1)
        valid_index = possession_scores.dropna().index
        assert np.allclose(
            possession_scores.loc[valid_index, ["CASH", "SPY", "EFA"]].values,
            expected.loc[valid_index, ["CASH", "SPY", "EFA"]].values,
        )

        result = _make_backtest_result(
            n=12,
            start="1998-01-31",
            tickers=["VFINX", "SPY", "EFA", "VBMFX", "CASH"],
        )
        result.indicator_data = indicator_data
        wb = self._render_and_load(tmp_path, result, model)
        ws = wb["Possession Signals"]
        headers = [cell.value for cell in ws[2]]
        poss_signal_col = headers.index("Possession Signal") + 1
        for col in range(2, poss_signal_col):
            assert ws.cell(3, col).number_format == "#,##0.00%"
        sign_rules = [
            (cell_range, rule)
            for cell_range, rule in self._cf_rules(ws)
            if rule.type == "cellIs"
        ]
        assert len(sign_rules) == 2
        assert {rule.operator for _, rule in sign_rules} == {
            "greaterThan",
            "lessThan",
        }
        wb.close()


class TestWriteRoleSignalsSheets:
    @staticmethod
    def _render(tmp_path, result, model):
        import openpyxl

        path = ExcelPresenter().render(
            result, _make_metrics(n=3), model=model, output_dir=tmp_path
        )
        return openpyxl.load_workbook(path)

    @staticmethod
    def _cf_rules(ws):
        return [
            (str(formatting.sqref), rule)
            for formatting in ws.conditional_formatting
            for rule in formatting.rules
        ]

    @staticmethod
    def _multi_ticker_case(
        weighting="PERF",
        num_assets=1,
        num_defensive_assets=None,
    ):
        result = TestBuildRoleSignalsTable._result_with_role_frames()
        assert result.indicator_data is not None
        index = result.indicator_data.by_universe["offensive"].index
        result.indicator_data.by_universe["offensive"] = _make_indicator_frame(
            index, {"VFINX": 0.2, "VGTSX": -0.1}
        )
        result.indicator_data.by_universe["defensive"] = _make_indicator_frame(
            index, {"VBMFX": -0.2, "CASH": 0.01}
        )
        model = replace(
            _make_model(weighting=weighting),
            num_assets=num_assets,
            num_defensive_assets=(
                num_assets if num_defensive_assets is None else num_defensive_assets
            ),
            offensive_tickers=[
                TickerConfig(ticker="VFINX", source="YF"),
                TickerConfig(ticker="VGTSX", source="YF"),
            ],
            defensive_tickers=[
                TickerConfig(ticker="VBMFX", source="YF"),
                TickerConfig(ticker="CASH", source="PV"),
            ],
        )
        return result, model

    @staticmethod
    def _assert_winner_style(rule):
        assert rule.dxf is not None
        assert rule.dxf.font is not None
        assert rule.dxf.font.b is True
        assert rule.dxf.fill is not None
        fill_colors = (rule.dxf.fill.fgColor, rule.dxf.fill.bgColor)
        assert any(
            color.rgb and str(color.rgb).endswith("FDF0CF") for color in fill_colors
        )
        assert rule.dxf.border is not None
        for side in (
            rule.dxf.border.left,
            rule.dxf.border.right,
            rule.dxf.border.top,
            rule.dxf.border.bottom,
        ):
            assert side.style == "thin"
            assert side.color is not None
            assert side.color.rgb and str(side.color.rgb).endswith("E0BC6A")

    def test_role_tabs_have_tables_and_single_asset_signal_header(self, tmp_path):
        result = TestBuildRoleSignalsTable._result_with_role_frames()
        workbook = self._render(tmp_path, result, _make_model())

        for sheet_name, table_name, ticker in (
            ("Offensive Signals", "tbl_offensive_signals", "VFINX"),
            ("Defensive Signals", "tbl_defensive_signals", "VBMFX"),
        ):
            sheet = workbook[sheet_name]
            assert [cell.value for cell in sheet[2]] == [
                "Date",
                ticker,
                "Asset Signal",
            ]
            assert table_name in sheet.tables
        workbook.close()

    def test_empty_indicator_stub_writes_all_three_fallback_lines(self, tmp_path):
        result = _make_backtest_result(n=3)
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        workbook = self._render(tmp_path, result, _make_model())

        for sheet_name in (
            "Possession Signals",
            "Offensive Signals",
            "Defensive Signals",
        ):
            sheet = workbook[sheet_name]
            assert sheet["A1"].value == f"{sheet_name} data not available."
            assert not sheet.tables
        workbook.close()

    def test_per_universe_rank_mode_suppresses_only_its_sign_cf(self, tmp_path):
        result = TestBuildRoleSignalsTable._result_with_role_frames()
        rank = LbpConfig(lengths=[12], units=["M"], weights=[100], weighting="RANK")
        model = replace(
            _make_model(),
            taa_config=replace(_make_model().taa_config, offensive_lbp=rank),
        )
        workbook = self._render(tmp_path, result, model)

        for sheet_name, expected_sign_rules, ticker in (
            ("Offensive Signals", 0, "VFINX"),
            ("Defensive Signals", 2, "VBMFX"),
        ):
            rules = self._cf_rules(workbook[sheet_name])
            winner_rules = [rule for _, rule in rules if rule.type == "expression"]
            sign_rules = [rule for _, rule in rules if rule.type == "cellIs"]
            assert len(winner_rules) == 1
            assert winner_rules[0].formula == [f'$C3="{ticker}"']
            assert len(sign_rules) == expected_sign_rules
        workbook.close()

    def test_role_signal_winner_cf_applied(self, tmp_path):
        result, model = self._multi_ticker_case()
        workbook = self._render(tmp_path, result, model)

        for sheet_name, tickers in (
            ("Offensive Signals", ("VFINX", "VGTSX")),
            ("Defensive Signals", ("VBMFX", "CASH")),
        ):
            sheet = workbook[sheet_name]
            winner_rules = {
                cell_range: rule
                for cell_range, rule in self._cf_rules(sheet)
                if rule.type == "expression"
            }
            assert set(winner_rules) == {
                f"B3:B{sheet.max_row}",
                f"C3:C{sheet.max_row}",
            }
            for column, ticker in zip(("B", "C"), tickers, strict=True):
                rule = winner_rules[f"{column}3:{column}{sheet.max_row}"]
                assert rule.formula == [f'$D3="{ticker}"']
                self._assert_winner_style(rule)

        workbook.close()

    def test_role_signal_winner_cf_multi_asset(self, tmp_path):
        result, model = self._multi_ticker_case(num_assets=2)
        workbook = self._render(tmp_path, result, model)

        for sheet_name, tickers in (
            ("Offensive Signals", ("VFINX", "VGTSX")),
            ("Defensive Signals", ("VBMFX", "CASH")),
        ):
            winner_rules = [
                rule
                for _, rule in self._cf_rules(workbook[sheet_name])
                if rule.type == "expression"
            ]
            assert len(winner_rules) == 2
            assert {rule.formula[0] for rule in winner_rules} == {
                f'OR($D3="{ticker}",$E3="{ticker}")' for ticker in tickers
            }

        workbook.close()

    def test_role_tabs_use_independent_signal_widths(self, tmp_path):
        result, model = self._multi_ticker_case(
            num_assets=2,
            num_defensive_assets=1,
        )
        workbook = self._render(tmp_path, result, model)

        assert [cell.value for cell in workbook["Offensive Signals"][2]] == [
            "Date",
            "VFINX",
            "VGTSX",
            "Asset Signal 1",
            "Asset Signal 2",
        ]
        assert [cell.value for cell in workbook["Defensive Signals"][2]] == [
            "Date",
            "VBMFX",
            "CASH",
            "Asset Signal",
        ]
        workbook.close()

    def test_role_signal_winner_cf_rank_mode(self, tmp_path):
        result, model = self._multi_ticker_case(weighting="RANK")
        workbook = self._render(tmp_path, result, model)

        for sheet_name in ("Offensive Signals", "Defensive Signals"):
            rules = self._cf_rules(workbook[sheet_name])
            assert len([rule for _, rule in rules if rule.type == "expression"]) == 2
            assert not [rule for _, rule in rules if rule.type == "cellIs"]

        workbook.close()

    def test_role_signal_winner_cf_composition(self, tmp_path):
        result = TestBuildRoleSignalsTable._result_with_role_frames()
        workbook = self._render(tmp_path, result, _make_model(weighting="PERF"))
        rules = self._cf_rules(workbook["Offensive Signals"])

        winner_rules = [
            rule
            for cell_range, rule in rules
            if cell_range == "B3:B6" and rule.type == "expression"
        ]
        sign_rules = [
            rule
            for cell_range, rule in rules
            if cell_range == "B3:B6" and rule.type == "cellIs"
        ]
        assert len(winner_rules) == 1
        self._assert_winner_style(winner_rules[0])
        assert len(sign_rules) == 2
        assert {
            str(rule.dxf.font.color.rgb)[-6:]
            for rule in sign_rules
            if rule.dxf is not None
            and rule.dxf.font is not None
            and rule.dxf.font.color is not None
        } == {"006100", "9C0006"}

        workbook.close()

    def test_role_signal_winner_cf_escapes_ticker_quotes(self):
        class RecordingWorksheet:
            def __init__(self):
                self.calls = []

            def set_column(self, *_args):
                pass

            def conditional_format(self, cell_range, options):
                self.calls.append((cell_range, options))

        worksheet = RecordingWorksheet()
        winner_style = object()
        _format_role_signal_sheet(
            worksheet,
            ['AB"C'],
            ["Asset Signal"],
            last_row=5,
            has_sign_cf=False,
            styles={"cf_winner": winner_style},
        )

        assert worksheet.calls == [
            (
                "B3:B6",
                {
                    "type": "formula",
                    "criteria": '=$C3="AB""C"',
                    "format": winner_style,
                },
            )
        ]

    @pytest.mark.parametrize("weighting", ["PERF", "RANK"])
    def test_partial_terminal_cells_preserve_tables_and_cf(self, tmp_path, weighting):
        model = _make_model(weighting=weighting)
        complete = TestBuildRoleSignalsTable._result_with_role_frames()
        partial = TestBuildRoleSignalsTable._result_with_role_frames()
        partial.price_data.coverage_gaps = [
            CoverageGap(
                ticker=ticker,
                gap_type="partial",
                data_start=date(1998, 1, 1),
                data_end=date(1998, 2, 27),
                window_start=date(1998, 1, 1),
                window_end=date(1998, 2, 28),
            )
            for ticker in ("VFINX", "VBMFX")
        ]
        complete_book = self._render(tmp_path / "complete", complete, model)
        partial_book = self._render(tmp_path / "partial", partial, model)

        for sheet_name, table_name, awaited in (
            ("Possession Signals", "tbl_possession_signals", {"VFINX"}),
            ("Offensive Signals", "tbl_offensive_signals", {"VFINX"}),
            ("Defensive Signals", "tbl_defensive_signals", {"VBMFX"}),
        ):
            clean_sheet = complete_book[sheet_name]
            marked_sheet = partial_book[sheet_name]
            assert (
                marked_sheet.tables[table_name].ref
                == clean_sheet.tables[table_name].ref
            )
            assert {
                str(item.sqref) for item in marked_sheet.conditional_formatting
            } == {str(item.sqref) for item in clean_sheet.conditional_formatting}
            headers = [cell.value for cell in marked_sheet[2]]
            for ticker in awaited:
                column = headers.index(ticker) + 1
                marked = marked_sheet.cell(marked_sheet.max_row, column)
                clean = clean_sheet.cell(clean_sheet.max_row, column)
                assert marked.fill.fgColor.rgb == "FFFFEB9C"
                assert clean.fill.fgColor.rgb != "FFFFEB9C"
                # The warning fill must keep the column's score number format
                assert marked.number_format == clean.number_format
                assert marked.alignment.horizontal == clean.alignment.horizontal
            for row in range(3, marked_sheet.max_row):
                for column in range(2, len(headers) + 1):
                    marked = marked_sheet.cell(row, column)
                    clean = clean_sheet.cell(row, column)
                    assert marked.value == clean.value
                    assert marked.number_format == clean.number_format
                    assert str(marked.font) == str(clean.font)
                    assert str(marked.fill) == str(clean.fill)
                    assert str(marked.border) == str(clean.border)
                    assert str(marked.alignment) == str(clean.alignment)

        complete_book.close()
        partial_book.close()

    def test_clipped_tail_suppresses_terminal_markers(self, tmp_path):
        """A partial anchor after the displayed tail must not mark any cell."""
        model = _make_model()
        clipped = TestBuildRoleSignalsTable._result_with_role_frames()
        clipped.price_data.coverage_gaps = [
            CoverageGap(
                ticker="VFINX",
                gap_type="partial",
                data_start=date(1998, 1, 1),
                data_end=date(1998, 2, 27),
                window_start=date(1998, 1, 1),
                window_end=date(2099, 1, 1),
            )
        ]
        book = self._render(tmp_path / "clipped", clipped, model)
        for sheet_name in ("Possession Signals", "Offensive Signals"):
            for row in book[sheet_name].iter_rows():
                for cell in row:
                    assert cell.fill.fgColor.rgb != "FFFFEB9C"
        book.close()


# ===========================================================================
# TestBuildMonthlyHubTableTicker
# ===========================================================================


class TestBuildMonthlyHubTableTicker:
    def test_no_ticker_series_returns_standard_columns(self):
        result = _make_backtest_result(n=24)
        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert list(df.columns) == [
            "Return",
            "Cumulative Return",
            "Compound Return",
            "Balance",
            "Drawdown",
        ]

    def test_with_ticker_series_inserts_ticker_column_first(self):
        n = 24
        result = _make_backtest_result(n=n)
        idx = _monthly_index(n)
        ticker_series = pd.Series(["SPY"] * n, index=idx)
        df = build_monthly_hub_table(COL_KEY_MODEL, result, ticker_series=ticker_series)
        assert list(df.columns) == [
            "Ticker",
            "Return",
            "Cumulative Return",
            "Compound Return",
            "Balance",
            "Drawdown",
        ]

    def test_ticker_values_aligned_to_period_index(self):
        n = 24
        result = _make_backtest_result(n=n)
        idx = _monthly_index(n)
        # First 12 months: VFINX (backfill), last 12: SPY (primary)
        ticker_series = pd.Series(["VFINX"] * 12 + ["SPY"] * 12, index=idx)
        df = build_monthly_hub_table(COL_KEY_MODEL, result, ticker_series=ticker_series)
        assert list(df["Ticker"][:12]) == ["VFINX"] * 12
        assert list(df["Ticker"][12:]) == ["SPY"] * 12

    def test_taa_model_has_possession_and_ticker_without_provenance(self):
        result = _make_backtest_result(n=12)
        possession = _resolve_possession_series(COL_KEY_MODEL, result)
        ticker = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())

        df = build_monthly_hub_table(
            COL_KEY_MODEL,
            result,
            ticker_series=ticker,
            possession_series=possession,
        )

        assert df is not None
        assert list(df.columns[:2]) == ["Possession", "Ticker"]
        assert (df["Possession"] == "offensive").all()
        assert (df["Ticker"] == "VFINX").all()

    @pytest.mark.parametrize("with_provenance", [False, True])
    def test_buy_and_hold_stub_gets_ticker_but_not_possession(self, with_provenance):
        result = (
            _make_result_with_source_tickers(n=12)
            if with_provenance
            else _make_backtest_result(n=12)
        )
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        assert (result.allocations.possession == "offensive").all()

        possession = _resolve_possession_series(COL_KEY_MODEL, result)
        ticker = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())
        df = build_monthly_hub_table(
            COL_KEY_MODEL,
            result,
            ticker_series=ticker,
            possession_series=possession,
        )

        assert possession is None
        assert ticker is not None
        assert df is not None
        assert list(df.columns[:1]) == ["Ticker"]


# ===========================================================================
# TestResolveTickerSeries
# ===========================================================================


def _make_result_with_source_tickers(n: int = 12) -> BacktestResult:
    """
    BacktestResult where price_data.source_tickers is populated with a
    two-phase SPY series (VFINX for first half, SPY for second half) and
    allocations.chosen_assets has a "final_asset_1" column.
    """
    result = _make_backtest_result(n=n)
    idx = _monthly_index(n)

    half = n // 2
    st = pd.DataFrame(
        {
            "SPY": ["VFINX"] * half + ["SPY"] * (n - half),
            "AGG": ["AGG"] * n,
        },
        index=idx,
    )

    result.price_data = PriceData(
        prices=result.price_data.prices,
        returns=result.price_data.returns,
        availability=result.price_data.availability,
        date_range=result.price_data.date_range,
        tickers=result.price_data.tickers,
        source_frequencies=result.price_data.source_frequencies,
        source_tickers=st,
    )

    result.allocations = AllocationSeries(
        weights=result.allocations.weights,
        possession=result.allocations.possession,
        chosen_assets=pd.DataFrame({"final_asset_1": ["SPY"] * n}, index=idx),
        chosen_universe_assets={
            "offensive": pd.DataFrame({"next_asset_1": ["SPY"] * n}, index=idx),
            "defensive": pd.DataFrame({"next_asset_1": ["AGG"] * n}, index=idx),
        },
        signal_period=result.allocations.signal_period,
    )

    return result


class TestResolveTickerSeries:
    def test_taa_model_joins_every_chosen_asset_slot(self):
        result = _make_result_with_source_tickers(n=3)
        result.allocations.chosen_assets = pd.DataFrame(
            {
                "final_asset_1": ["SPY", "SPY", None],
                "final_asset_2": ["EFA", None, "BOND"],
            },
            index=result.allocations.chosen_assets.index,
            dtype=object,
        )

        series = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())

        assert series is not None
        assert series.tolist() == ["SPY EFA", "SPY", "BOND"]

    def test_model_returns_none_without_a_first_slot(self):
        result = _make_result_with_source_tickers(n=2)
        result.allocations.chosen_assets = pd.DataFrame(
            index=result.allocations.chosen_assets.index
        )

        assert _resolve_ticker_series(COL_KEY_MODEL, result, _make_model()) is None

    def test_non_taa_models_keep_slot_one_labels(self):
        result = _make_result_with_source_tickers(n=2)
        result.allocations.chosen_assets["final_asset_2"] = "EFA"
        tickers = [
            TickerConfig(ticker="SPY", source="YF"),
            TickerConfig(ticker="EFA", source="YF"),
        ]
        portfolio = replace(
            _make_model(),
            strategy="PORTFOLIO",
            taa_config=None,
            portfolio_config=PortfolioConfig(weights=[50, 50]),
            tickers=tickers,
            num_assets=2,
        )
        membership_portfolio = replace(
            portfolio,
            tickers=[
                replace(
                    ticker,
                    membership=((date(2000, 1, 1), None),),
                )
                for ticker in tickers
            ],
            portfolio_config=PortfolioConfig(weights=[]),
        )
        asset = replace(
            _make_model(),
            strategy="ASSET",
            taa_config=None,
            tickers=[tickers[0]],
        )

        for model in (portfolio, membership_portfolio, asset):
            series = _resolve_ticker_series(COL_KEY_MODEL, result, model)
            assert series is not None
            assert (series == "SPY").all()

    def test_weekly_trading_index_labels_survive_without_me_collapse(self):
        # Regression: a calendar ME resample of the allocation-derived series
        # blanks every non-month-end row under a weekly trading_frequency,
        # which also kills the Model-anchored winner CF on weekly workbooks.
        result = _make_backtest_result(n=12)
        weekly_idx = pd.date_range("2024-01-05", periods=12, freq="W-FRI")
        weekly_alloc = replace(
            result.allocations,
            chosen_assets=pd.DataFrame({"final_asset_1": "VFINX"}, index=weekly_idx),
            possession=pd.Series("offensive", index=weekly_idx, dtype=object),
        )
        result = replace(
            result,
            allocations=weekly_alloc,
            period_returns_df=result.period_returns_df.set_axis(weekly_idx),
        )

        ticker = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())
        possession = _resolve_possession_series(COL_KEY_MODEL, result)
        assert ticker is not None
        assert possession is not None
        assert ticker.reindex(weekly_idx).notna().all()
        assert possession.reindex(weekly_idx).notna().all()

    def test_model_ticker_is_independent_of_source_provenance(self):
        result = _make_backtest_result(n=12)
        model_ticker = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())
        assert model_ticker is not None
        assert (model_ticker == "VFINX").all()
        model = _make_model()
        assert _resolve_ticker_series(COL_KEY_OFFENSIVE, result, model) is None
        assert _resolve_ticker_series("SPY", result, model) is None

    def test_asset_tab_returns_source_ticker_column(self):
        result = _make_result_with_source_tickers(n=12)
        series = _resolve_ticker_series("SPY", result, _make_model())
        assert series is not None
        assert (series.iloc[:6] == "VFINX").all()
        assert (series.iloc[6:] == "SPY").all()

    def test_model_tab_returns_chosen_model_assets(self):
        result = _make_result_with_source_tickers(n=12)
        series = _resolve_ticker_series(COL_KEY_MODEL, result, _make_model())
        assert series is not None
        assert (series == "SPY").all()

    def test_universe_tabs_return_their_own_shifted_assets(self):
        result = _make_result_with_source_tickers(n=12)
        model = _make_model()
        offensive = _resolve_ticker_series(COL_KEY_OFFENSIVE, result, model)
        defensive = _resolve_ticker_series(COL_KEY_DEFENSIVE, result, model)
        assert offensive is not None
        assert defensive is not None
        assert (offensive == "SPY").all()
        assert (defensive == "AGG").all()

    def test_universe_tabs_allow_same_ticker_overlap(self):
        result = _make_result_with_source_tickers(n=12)
        overlap_date = result.allocations.weights.index[4]
        result.allocations.chosen_universe_assets["defensive"].loc[
            overlap_date, "next_asset_1"
        ] = "SPY"

        model = _make_model()
        offensive = _resolve_ticker_series(COL_KEY_OFFENSIVE, result, model)
        defensive = _resolve_ticker_series(COL_KEY_DEFENSIVE, result, model)

        assert offensive is not None
        assert defensive is not None
        assert offensive.loc[overlap_date] == "SPY"
        assert defensive.loc[overlap_date] == "SPY"

    def test_universe_tab_returns_none_when_shifted_source_is_absent(self):
        result = _make_result_with_source_tickers(n=12)
        result.allocations.chosen_universe_assets = {}
        assert _resolve_ticker_series(COL_KEY_OFFENSIVE, result, _make_model()) is None

    def test_asset_tab_returns_none_when_col_key_not_in_source_tickers(self):
        result = _make_result_with_source_tickers(n=12)
        # "EFA" is not a column in source_tickers (only SPY and AGG are)
        series = _resolve_ticker_series("EFA", result, _make_model())
        assert series is None


# ===========================================================================
# TestWriteBatchSummary — consolidated batch summary workbook
# ===========================================================================


def _make_summary_record(
    model_name: str = "TDM-Test",
    variant: str = "",
    strategy: str = "XDM",
    status: str = "",
    data_source: str = "PV",
    notes: str = "",
    failed: bool = False,
    end_balance: float = 45_000.0,
    cagr: float = 0.10,
    sortino: float = 1.02,
    upi: float = 2.0,
    score: float | None = 3.0,
    trade_count: int | None = 4,
    annualized_turnover: float | None = 0.24,
) -> RunSummaryRecord:
    return RunSummaryRecord(
        model_name=model_name,
        variant=variant,
        start_date="2003-01-01",
        end_date="2022-12-31",
        start_balance=10_000.0,
        end_balance=end_balance,
        cagr=cagr,
        stdev=0.12,
        best_year=0.30,
        worst_year=-0.18,
        max_drawdown=-0.21,
        sharpe=0.68,
        sortino=sortino,
        market_corr=0.74,
        ulcer_index=0.05,
        upi=upi,
        score=None if failed else score,
        trade_count=None if failed else trade_count,
        annualized_turnover=None if failed else annualized_turnover,
        real_end_balance=31_000.0,
        real_cagr=0.075,
        strategy=strategy,
        status=status,
        data_source=data_source,
        notes=notes,
        failed=failed,
        error_msg="boom" if failed else "",
    )


class TestWriteBatchSummary:
    _BATCH_RUN_ID = "batch_Results_20260716T135943"

    def _write_and_read_rows(self, records, output_dir):
        openpyxl = pytest.importorskip("openpyxl")
        path = write_batch_summary(records, self._BATCH_RUN_ID, output_dir)
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb["Summary"]
        headers = [cell.value for cell in ws[1]]
        rows = [
            dict(zip(headers, values))
            for values in ws.iter_rows(
                min_row=2,
                max_row=1 + len(records),
                values_only=True,
            )
        ]
        wb.close()
        return rows

    def test_rows_sorted_by_score_descending_with_winner_at_bottom(self, tmp_path):
        records = [
            _make_summary_record(model_name="Winner", score=3.0),
            _make_summary_record(model_name="Worst", score=12.0),
            _make_summary_record(model_name="Middle", score=7.0),
        ]

        rows = self._write_and_read_rows(records, tmp_path)

        assert [row["Score"] for row in rows] == [12.0, 7.0, 3.0]
        assert [row["Model"] for row in rows] == ["Worst", "Middle", "Winner"]
        assert [row["Model"] for row in rows] != [r.model_name for r in records]

    def test_unrankable_rows_sort_to_top(self, tmp_path):
        records = [
            _make_summary_record(model_name="Winner", score=3.0),
            _make_summary_record(model_name="Unrankable", score=None),
            _make_summary_record(model_name="Worst", score=9.0),
        ]

        rows = self._write_and_read_rows(records, tmp_path)

        assert [row["Model"] for row in rows] == [
            "Unrankable",
            "Worst",
            "Winner",
        ]
        assert rows[0]["Score"] is None

    def test_sort_does_not_mutate_input_list(self, tmp_path):
        records = [
            _make_summary_record(model_name="Winner", score=3.0),
            _make_summary_record(model_name="Worst", score=9.0),
            _make_summary_record(model_name="Middle", score=6.0),
        ]
        original_order = [record.model_name for record in records]

        self._write_and_read_rows(records, tmp_path)

        assert [record.model_name for record in records] == original_order

    def test_failed_record_sorts_first_and_writes_error(self, tmp_path):
        records = [
            _make_summary_record(model_name="Success", end_balance=100.0),
            _make_summary_record(
                model_name="Failed",
                failed=True,
                strategy="",
                data_source="",
                end_balance=0.0,
            ),
        ]

        rows = self._write_and_read_rows(records, tmp_path)

        assert [row["Model"] for row in rows] == ["Failed", "Success"]
        assert rows[0]["Start Date"] == "ERROR: boom"
        assert rows[0]["Final Balance"] is None

    def test_equal_scores_preserve_run_order(self, tmp_path):
        records = [
            _make_summary_record(model_name="Worst", score=9.0),
            _make_summary_record(model_name="First Tie", score=3.0),
            _make_summary_record(model_name="Second Tie", score=3.0),
        ]

        rows = self._write_and_read_rows(records, tmp_path)

        assert [row["Model"] for row in rows] == [
            "Worst",
            "First Tie",
            "Second Tie",
        ]

    def test_all_unrankable_preserves_run_order(self, tmp_path):
        records = [
            _make_summary_record(model_name="First", score=None),
            _make_summary_record(model_name="Second", score=None),
            _make_summary_record(model_name="Third", score=None),
        ]

        rows = self._write_and_read_rows(records, tmp_path)

        assert [row["Model"] for row in rows] == ["First", "Second", "Third"]
        assert all(row["Score"] is None for row in rows)

    def test_filename_matches_batch_run_id_pattern(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(
                [_make_summary_record()], self._BATCH_RUN_ID, Path(tmpdir)
            )
            assert path.name == f"{self._BATCH_RUN_ID}_Summary.xlsx"
            assert path.exists()

    def test_one_worksheet_one_table_correct_row_count(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        records = [_make_summary_record(model_name=f"M{i}") for i in range(5)]
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(records, self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            assert wb.sheetnames == ["Summary"]
            ws = wb["Summary"]
            assert len(ws.tables) == 1
            table = next(iter(ws.tables.values()))
            # Table range: header row + one row per record
            first, last = table.ref.split(":")
            n_table_rows = int(last[1:]) - int(first[1:]) + 1
            assert n_table_rows == 1 + len(records)
            wb.close()

    def test_column_order_matches_layout(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        expected = [
            "Model",
            "Strategy",
            "Status",
            "Score",
            "Variant",
            "Start Date",
            "End Date",
            "Initial Balance",
            "Final Balance",
            "CAGR",
            "Max. Drawdown",
            "Sortino Ratio",
            "UPI",
            "Data Source",
            "Stdev",
            "Trades",
            "Turnover",
            "Best Year",
            "Worst Year",
            "Sharpe Ratio",
            "US Mkt Correlation",
            "Ulcer Index",
            "Real End Balance",
            "Real CAGR",
            "Notes",
        ]
        assert _BATCH_SUMMARY_COLS == expected
        copy_paste_cols = [
            "Variant",
            "Start Date",
            "End Date",
            "Initial Balance",
            "Final Balance",
            "CAGR",
            "Max. Drawdown",
            "Sortino Ratio",
            "UPI",
        ]
        variant_idx = _BATCH_SUMMARY_COLS.index("Variant")
        upi_idx = _BATCH_SUMMARY_COLS.index("UPI")
        assert upi_idx - variant_idx == 8
        assert _BATCH_SUMMARY_COLS[variant_idx : upi_idx + 1] == copy_paste_cols

        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(
                [_make_summary_record()], self._BATCH_RUN_ID, Path(tmpdir)
            )
            wb = openpyxl.load_workbook(path)
            ws = wb["Summary"]
            headers = [c.value for c in ws[1][: len(expected)]]
            assert headers == expected
            wb.close()

    def test_row_values_come_from_record_fields(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        record = _make_summary_record(
            model_name="VFINX (assets.ini)",
            strategy="ASSET",
            status="benchmark",
            data_source="TIINGO",
            notes="Reference",
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([record], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            row = [c.value for c in wb["Summary"][2]]
            assert row[0] == "VFINX (assets.ini)"
            assert row[1] == "ASSET"
            assert row[2] == "benchmark"
            assert row[13] == "TIINGO"
            assert row[4] in ("", None)  # variant blank, not a sweep run
            assert row[5] == "2003-01-01"
            assert row[6] == "2022-12-31"
            assert np.isclose(row[7], 10_000.0)
            assert np.isclose(row[8], 45_000.0)
            assert row[-1] == "Reference"
            wb.close()

    def test_score_cell_contains_exact_guarded_formula_and_cached_score(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        path = write_batch_summary(
            [_make_summary_record(score=3.0)], self._BATCH_RUN_ID, tmp_path
        )

        wb = openpyxl.load_workbook(path)
        ws = wb["Summary"]
        score_col = _BATCH_SUMMARY_COLS.index("Score") + 1
        cell = ws.cell(2, score_col)
        assert cell.value == (
            "=IF(COUNT([[#This Row],[CAGR]],"
            "[[#This Row],[Sortino Ratio]],"
            "[[#This Row],[UPI]])=3,"
            "SUM(RANK([[#This Row],[CAGR]],[CAGR]),"
            "RANK([[#This Row],[Sortino Ratio]],[Sortino Ratio]),"
            'RANK([[#This Row],[UPI]],[UPI])),"")'
        )
        assert "_xlfn." not in cell.value
        assert cell.alignment.horizontal == "center"
        wb.close()

        cached_wb = openpyxl.load_workbook(path, data_only=True)
        assert cached_wb["Summary"].cell(2, score_col).value == 3.0
        cached_wb.close()

    def test_partial_record_formula_has_cached_blank(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        path = write_batch_summary(
            [
                _make_summary_record(
                    sortino=float("nan"),
                    score=None,
                )
            ],
            self._BATCH_RUN_ID,
            tmp_path,
        )

        wb = openpyxl.load_workbook(path)
        score_col = _BATCH_SUMMARY_COLS.index("Score") + 1
        assert wb["Summary"].cell(2, score_col).data_type == "f"
        wb.close()

        cached_wb = openpyxl.load_workbook(path, data_only=True)
        assert cached_wb["Summary"].cell(2, score_col).value in (None, "")
        cached_wb.close()

    def test_failed_record_has_blank_score_cell(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        path = write_batch_summary(
            [_make_summary_record(failed=True)], self._BATCH_RUN_ID, tmp_path
        )
        wb = openpyxl.load_workbook(path)
        score_col = _BATCH_SUMMARY_COLS.index("Score") + 1
        assert wb["Summary"].cell(2, score_col).value is None
        wb.close()

    def test_score_replaces_best_symbols_and_is_low_is_good(self):
        import tassall.presentation.excel as excel_module

        assert _BATCH_CF_DIRECTIONS["Score"] is False
        assert "Score" not in _BATCH_PCT_COLS
        assert "Score" not in _BATCH_CURR_COLS
        assert "Score" not in _BATCH_RATIO_COLS
        for symbol in (
            "_BATCH_PICK_BAND",
            "_BATCH_PICK_MARK",
            "_BATCH_PICK_BLANK",
            "_BATCH_SORT_ASCENDING",
            "_write_best_cell",
            "_sort_key",
        ):
            assert not hasattr(excel_module, symbol)

    def test_nonfinite_real_values_render_blank(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        record = replace(
            _make_summary_record(),
            real_end_balance=float("nan"),
            real_cagr=float("nan"),
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([record], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path, data_only=True)
            ws = wb["Summary"]
            headers = [cell.value for cell in ws[1]]
            assert ws.cell(2, headers.index("Real End Balance") + 1).value is None
            assert ws.cell(2, headers.index("Real CAGR") + 1).value is None
            wb.close()

    def test_shifted_column_widths_and_notes_width(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(
                [_make_summary_record()], self._BATCH_RUN_ID, Path(tmpdir)
            )
            wb = openpyxl.load_workbook(path)
            ws = wb["Summary"]
            dimensions = {
                (dim.min, dim.max): dim.width for dim in ws.column_dimensions.values()
            }
            assert dimensions[(1, 1)] > 24  # Model
            assert dimensions[(2, 3)] > 12  # Strategy, Status
            assert dimensions[(4, 4)] > 8  # Score
            assert dimensions[(5, 5)] > 20  # Variant
            assert dimensions[(6, 7)] > 12  # Start/End Date
            assert dimensions[(8, 13)] > 14  # Initial Balance through UPI
            assert dimensions[(14, 14)] > 12  # Data Source
            assert dimensions[(15, 24)] > 14  # remaining metrics
            assert dimensions[(25, 25)] > 60  # Notes
            wb.close()

    def test_color_scale_applied_once_per_directional_column(self, monkeypatch):
        calls: list[tuple[str, bool]] = []

        def spy(ws, cell_range, high_is_good):
            calls.append((cell_range, high_is_good))

        import tassall.presentation.excel as excel_module

        monkeypatch.setattr(excel_module, "_apply_batch_3color_scale", spy)

        records = [_make_summary_record(model_name=f"M{i}") for i in range(3)]
        with tempfile.TemporaryDirectory() as tmpdir:
            write_batch_summary(records, self._BATCH_RUN_ID, Path(tmpdir))

        assert len(calls) == len(_BATCH_CF_DIRECTIONS)

        # Map each call's column letter back to its column name and check the
        # direction against the doc's table (hardcoded, not self-referential).
        # Stdev and US Mkt Correlation are deliberately absent — no colour
        # scale on either (interpretation depends on the viewer's situation).
        expected_directions = {
            "Score": False,
            "Final Balance": True,
            "CAGR": True,
            "Best Year": True,
            "Worst Year": True,
            "Max. Drawdown": True,
            "Sharpe Ratio": True,
            "Sortino Ratio": True,
            "Ulcer Index": False,  # confirmed: lower = green
            "UPI": True,
            "Real End Balance": True,
            "Real CAGR": True,
        }
        from xlsxwriter.utility import xl_col_to_name

        letter_to_col = {
            xl_col_to_name(i): name for i, name in enumerate(_BATCH_SUMMARY_COLS)
        }
        seen: dict[str, bool] = {}
        for cell_range, high_is_good in calls:
            letter = cell_range.split(":")[0].rstrip("0123456789")
            col_name = letter_to_col[letter]
            assert col_name not in seen, f"duplicate colour scale on {col_name}"
            seen[col_name] = high_is_good
        assert seen == expected_directions
        assert "Stdev" not in seen
        assert "Trades" not in seen
        assert "Turnover" not in seen
        assert "US Mkt Correlation" not in seen

    def test_activity_cells_are_numeric_and_none_stays_blank(self, tmp_path):
        openpyxl = pytest.importorskip("openpyxl")
        records = [
            _make_summary_record(
                model_name="ASSET-ZERO",
                strategy="ASSET",
                trade_count=0,
                annualized_turnover=0.0,
            ),
            _make_summary_record(
                model_name="PORTFOLIO-NA",
                strategy="PORTFOLIO",
                trade_count=None,
                annualized_turnover=None,
            ),
        ]
        path = write_batch_summary(records, self._BATCH_RUN_ID, tmp_path)
        wb = openpyxl.load_workbook(path)
        ws = wb["Summary"]
        headers = [cell.value for cell in ws[1]]
        trades_col = headers.index("Trades") + 1
        turnover_col = headers.index("Turnover") + 1
        rows = {ws.cell(row, 1).value: row for row in range(2, 4)}

        zero_row = rows["ASSET-ZERO"]
        assert ws.cell(zero_row, trades_col).value == 0
        assert ws.cell(zero_row, trades_col).data_type == "n"
        assert ws.cell(zero_row, trades_col).number_format == "0"
        assert ws.cell(zero_row, turnover_col).value == 0
        assert ws.cell(zero_row, turnover_col).data_type == "n"
        assert "%" in ws.cell(zero_row, turnover_col).number_format

        na_row = rows["PORTFOLIO-NA"]
        assert ws.cell(na_row, trades_col).value is None
        assert ws.cell(na_row, turnover_col).value is None
        assert _BATCH_INT_COLS == frozenset({"Trades"})
        wb.close()

    def test_neutral_pct_columns_render_plain_font(self, tmp_path):
        """Stdev / Turnover / US Mkt Correlation get no green/red font even
        with positive values; directional CAGR keeps the green font (#218)."""
        openpyxl = pytest.importorskip("openpyxl")
        path = write_batch_summary(
            [_make_summary_record()], self._BATCH_RUN_ID, tmp_path
        )
        wb = openpyxl.load_workbook(path)
        ws = wb["Summary"]
        headers = [cell.value for cell in ws[1]]
        cagr_cell = ws.cell(2, headers.index("CAGR") + 1)
        assert str(cagr_cell.font.color.rgb).endswith("006100")
        for col_name in sorted(_BATCH_NEUTRAL_PCT_COLS):
            cell = ws.cell(2, headers.index(col_name) + 1)
            assert cell.value > 0, col_name  # would be green if directional
            # Default font renders as a theme colour; an explicit rgb colour
            # here would be the pos/neg signal font.
            color = cell.font.color
            assert color is None or color.type != "rgb", col_name
            assert "%" in cell.number_format, col_name
        wb.close()

    def test_uses_excel_default_palette_colors(self):
        """The batch helper uses #F8696B/#63BE7B (Excel's default colour-scale
        palette — _CLR_SCALE_BAD/_CLR_SCALE_GOOD), swapped by direction.
        Literal hex here on purpose: this pins the rendered contract against
        accidental palette-constant edits."""
        from unittest.mock import MagicMock

        ws = MagicMock()
        _apply_batch_3color_scale(ws, "H2:H4", high_is_good=True)
        opts = ws.conditional_format.call_args.args[1]
        assert opts["min_color"] == "#F8696B"
        assert opts["max_color"] == "#63BE7B"
        assert opts["mid_color"] == "#FFFFFF"
        assert "mid_value" not in opts  # no fixed midpoint

        ws.reset_mock()
        _apply_batch_3color_scale(ws, "Q2:Q4", high_is_good=False)
        opts = ws.conditional_format.call_args.args[1]
        assert opts["min_color"] == "#63BE7B"
        assert opts["max_color"] == "#F8696B"

    def test_no_color_scale_when_records_empty(self, monkeypatch):
        calls = []
        import tassall.presentation.excel as excel_module

        monkeypatch.setattr(
            excel_module, "_apply_batch_3color_scale", lambda *a: calls.append(a)
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([], self._BATCH_RUN_ID, Path(tmpdir))
            assert path.exists()
        assert calls == []

    def test_empty_batch_has_no_conditional_formatting(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            ws = wb["Summary"]
            assert list(ws.conditional_formatting) == []
            score_col = _BATCH_SUMMARY_COLS.index("Score") + 1
            assert ws.cell(2, score_col).value is None
            wb.close()

    def test_status_conditional_formatting_ranges_and_palettes(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        records = [
            _make_summary_record(status="benchmark"),
            _make_summary_record(model_name="EXCLUDED", status="excluded"),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(records, self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            ws = wb["Summary"]
            formula_rules = []
            for formatting in ws.conditional_formatting:
                for rule in formatting.rules:
                    if rule.type == "expression":
                        formula_rules.append((str(formatting.sqref), rule))

            assert len(formula_rules) == 2
            benchmark_range, benchmark_rule = next(
                item for item in formula_rules if "benchmark" in item[1].formula[0]
            )
            excluded_range, excluded_rule = next(
                item for item in formula_rules if "excluded" in item[1].formula[0]
            )

            assert benchmark_range == "C2:C3"
            assert benchmark_rule.formula == ['$C2="benchmark"']
            assert benchmark_rule.dxf.fill.bgColor.rgb == "FFFFEB9C"
            assert benchmark_rule.dxf.font.color.rgb == "FF9C6500"

            assert excluded_range == "C2:C3"
            assert excluded_rule.formula == ['$C2="excluded"']
            assert excluded_rule.dxf.fill.bgColor.rgb == "FFFFC7CE"
            assert excluded_rule.dxf.font.color.rgb == "FF9C0006"
            wb.close()

    def test_benchmark_shortfall_date_keeps_static_bad_format(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        record = _make_summary_record(status="benchmark")
        record.start_date = "*2003-02-01"
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([record], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            ws = wb["Summary"]
            assert ws["F2"].fill.fgColor.rgb == "FFFFC7CE"
            benchmark_range = next(
                str(formatting.sqref)
                for formatting in ws.conditional_formatting
                for rule in formatting.rules
                if rule.type == "expression" and "benchmark" in rule.formula[0]
            )
            assert "F2" not in benchmark_range and "G2" not in benchmark_range
            wb.close()

    def test_formula_like_notes_are_literal_strings(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        record = _make_summary_record(notes="=1+1")
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([record], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path, data_only=False)
            cell = wb["Summary"]["Y2"]
            assert cell.value == "=1+1"
            assert cell.data_type == "s"
            wb.close()

    def test_failed_record_writes_identity_and_error_only(self):
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        record = _make_summary_record(failed=True, strategy="")
        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary([record], self._BATCH_RUN_ID, Path(tmpdir))
            wb = openpyxl.load_workbook(path)
            row = [c.value for c in wb["Summary"][2]]
            assert row[0] == "TDM-Test"
            assert row[5] == "ERROR: boom"  # Start Date column
            assert row[13] == "PV"
            blank_cols = [
                "End Date",
                "Initial Balance",
                "Final Balance",
                "CAGR",
                "Max. Drawdown",
                "Sortino Ratio",
                "UPI",
                "Stdev",
                "Trades",
                "Turnover",
                "Best Year",
                "Worst Year",
                "Sharpe Ratio",
                "US Mkt Correlation",
                "Ulcer Index",
                "Real End Balance",
                "Real CAGR",
            ]
            assert all(
                row[_BATCH_SUMMARY_COLS.index(col_name)] is None
                for col_name in blank_cols
            )
            wb.close()


# ===========================================================================
# TestRiskFreeTickerTabGating — conditional risk-free ticker hub tab
#
# The risk-free ticker's tab appears only when (1) the signal/decision
# pipeline actually ran AND (2) possession_mode is ABSOLUTE (Gate 1 compares
# candidate scores against the risk-free score; BREADTH does not use it).
# metrics.asset_metrics always keeps the risk-free entry — only the tab is
# gated. Keep-guard: rf that is also a traded/universe member or the
# benchmark keeps its tab regardless.
# ===========================================================================


class TestRiskFreeTickerTabGating:
    def _render_sheets(self, model, result, metrics):
        """Render to a temp dir and return the workbook's sheet names."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")
        import shutil

        with tempfile.TemporaryDirectory() as tmpdir:
            ExcelPresenter().render(
                result, metrics, model=model, output_dir=Path(tmpdir)
            )
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            names = list(wb.sheetnames)
            wb.close()
            return names

    def _metrics_with_rf(self, n: int = 24) -> MetricsResult:
        m = _make_metrics(n=n)
        m.asset_metrics = {
            "DTB3": _make_metrics(model_name="DTB3", n=n, with_benchmark=False),
            "VFINX": _make_metrics(model_name="VFINX", n=n, with_benchmark=False),
        }
        return m

    def test_absolute_mode_pipeline_shows_rf_tab(self):
        """TDM-style: ABSOLUTE possession mode + live pipeline → rf tab."""
        model = _make_model()  # TaaConfig default possession_mode="ABSOLUTE"
        result = _make_backtest_result(n=24)
        metrics = self._metrics_with_rf()
        sheets = self._render_sheets(model, result, metrics)
        assert "DTB3" in sheets
        assert "DTB3" in metrics.asset_metrics  # metrics untouched

    def test_breadth_mode_hides_rf_tab(self):
        """BAA/VAA-style: BREADTH mode does not use the rf score → no tab."""
        import dataclasses

        model = dataclasses.replace(
            _make_model(),
            taa_config=TaaConfig(
                possession_mode="BREADTH",
                default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100]),
            ),
        )
        result = _make_backtest_result(n=24)
        metrics = self._metrics_with_rf()
        sheets = self._render_sheets(model, result, metrics)
        assert "DTB3" not in sheets
        assert "VFINX" in sheets  # other asset tabs unaffected
        assert "DTB3" in metrics.asset_metrics  # metrics entry retained

    def test_buy_and_hold_hides_rf_tab(self):
        """ASSET-style: no decision pipeline (empty IndicatorData) → no tab."""
        import dataclasses

        model = dataclasses.replace(
            _make_model(),
            strategy="ASSET",
            taa_config=None,
            offensive_tickers=[],
            defensive_tickers=[],
            tickers=[TickerConfig(ticker="GSG", source="YF")],
        )
        result = _make_backtest_result(n=24, tickers=["GSG", "VFINX", "CASH"])
        result.indicator_data = IndicatorData(by_universe={}, trading_frequency="ME")
        metrics = self._metrics_with_rf()
        sheets = self._render_sheets(model, result, metrics)
        assert "DTB3" not in sheets
        assert "DTB3" in metrics.asset_metrics  # Sharpe/Sortino input retained

    def test_rf_that_is_also_traded_keeps_tab_in_breadth_mode(self):
        """Keep-guard: rf doubling as a universe member is a traded asset —
        its tab must survive even when the two-part rule says suppress."""
        import dataclasses

        model = dataclasses.replace(
            _make_model(),
            taa_config=TaaConfig(
                possession_mode="BREADTH",
                default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100]),
            ),
            defensive_tickers=[TickerConfig(ticker="DTB3", source="FRED")],
        )
        result = _make_backtest_result(n=24)
        metrics = self._metrics_with_rf()
        sheets = self._render_sheets(model, result, metrics)
        assert "DTB3" in sheets


# ===========================================================================
# TestFormatEffectiveWindow / batch summary shortfall highlight
# (effective-window bugfix 2026-07-19)
# ===========================================================================


class TestFormatEffectiveWindow:
    def test_plain_config_dates_when_no_shortfall(self):
        model = _make_model()  # 1998-01-01 .. 2026-02-28
        result = _make_backtest_result(n=24)
        assert format_effective_window(model, result) == ("1998-01-01", "2026-02-28")

    def test_start_shortfall_decorates_effective_start(self):
        import dataclasses

        result = dataclasses.replace(
            _make_backtest_result(n=24),
            effective_start=date(2006, 8, 31),
            start_shortfall=True,
        )
        assert format_effective_window(_make_model(), result) == (
            "*2006-08-31",
            "2026-02-28",
        )

    def test_end_shortfall_decorates_effective_end(self):
        import dataclasses

        result = dataclasses.replace(
            _make_backtest_result(n=24),
            effective_end=date(2026, 4, 30),
            end_shortfall=True,
        )
        assert format_effective_window(_make_model(), result) == (
            "1998-01-01",
            "2026-04-30*",
        )

    def test_shortfall_without_effective_date_falls_back_to_config(self):
        import dataclasses

        result = dataclasses.replace(
            _make_backtest_result(n=24),
            start_shortfall=True,
            end_shortfall=True,
        )
        assert format_effective_window(_make_model(), result) == (
            "1998-01-01",
            "2026-02-28",
        )

    def test_future_open_run_reports_undecorated_effective_edge(self):
        model = replace(
            _make_model(),
            end_date=date(2026, 12, 31),
            open_run=True,
        )
        result = replace(
            _make_backtest_result(n=24),
            effective_end=date(2026, 8, 31),
        )

        assert format_effective_window(model, result) == (
            "1998-01-01",
            "2026-08-31",
        )

    def test_blank_open_run_caps_effective_label_at_requested_today(self):
        model = replace(
            _make_model(),
            end_date=date(2026, 8, 14),
            open_run=True,
        )
        result = replace(
            _make_backtest_result(n=24),
            effective_end=date(2026, 8, 31),
        )

        assert format_effective_window(model, result) == (
            "1998-01-01",
            "2026-08-14",
        )

    def test_genuine_open_run_clip_keeps_asterisk_precedence(self):
        model = replace(
            _make_model(),
            end_date=date(2026, 12, 31),
            open_run=True,
        )
        result = replace(
            _make_backtest_result(n=24),
            effective_end=date(2026, 7, 31),
            end_shortfall=True,
        )

        assert format_effective_window(model, result) == (
            "1998-01-01",
            "2026-07-31*",
        )

    def test_open_run_does_not_change_start_shortfall(self):
        model = replace(
            _make_model(),
            end_date=date(2026, 12, 31),
            open_run=True,
        )
        result = replace(
            _make_backtest_result(n=24),
            effective_start=date(2006, 8, 31),
            effective_end=date(2026, 8, 31),
            start_shortfall=True,
        )

        assert format_effective_window(model, result) == (
            "*2006-08-31",
            "2026-08-31",
        )


class TestBuildSummaryRowDateOverrides:
    def test_override_strings_used(self):
        row = build_summary_row(
            _make_metrics(), _make_model(), "*2006-08-31", "2026-04-30*"
        )
        assert row["Start Date"] == "*2006-08-31"
        assert row["End Date"] == "2026-04-30*"

    def test_defaults_to_model_dates(self):
        row = build_summary_row(_make_metrics(), _make_model())
        assert row["Start Date"] == "1998-01-01"
        assert row["End Date"] == "2026-02-28"


class TestNeutralPctFont:
    """Direction-neutral percent columns use the plain percent style, no
    green/red pos-neg font, on all three Excel surfaces (#218)."""

    _STYLES = {"percent": "PCT", "pct_pos": "POS", "pct_neg": "NEG"}

    def test_neutral_sets_are_subsets_of_their_pct_sets(self):
        assert _BATCH_NEUTRAL_PCT_COLS <= _BATCH_PCT_COLS
        assert _METRIC_NEUTRAL_PCT_METRICS <= _METRIC_PCT_METRICS
        assert _SUMMARY_NEUTRAL_PCT_COLS <= _SUMMARY_PCT_COLS

    def test_batch_neutral_set_matches_cf_uncolored_columns(self):
        # Neutral-font columns are exactly the pct columns the CF colour-scale
        # map also leaves uncolored - the two neutrality surfaces stay in sync.
        assert _BATCH_NEUTRAL_PCT_COLS == _BATCH_PCT_COLS - set(_BATCH_CF_DIRECTIONS)

    def test_metric_cell_neutral_positive_uses_plain_percent(self):
        from unittest.mock import MagicMock

        for metric in sorted(_METRIC_NEUTRAL_PCT_METRICS):
            ws = MagicMock()
            _write_metric_cell(ws, 1, 1, metric, 0.24, self._STYLES)
            ws.write_number.assert_called_once_with(1, 1, 0.24, "PCT")

    def test_metric_cell_directional_positive_keeps_green(self):
        from unittest.mock import MagicMock

        ws = MagicMock()
        _write_metric_cell(ws, 1, 1, "Annualized Return (CAGR)", 0.10, self._STYLES)
        ws.write_number.assert_called_once_with(1, 1, 0.10, "POS")

    def test_summary_cell_neutral_positive_uses_plain_percent(self):
        from unittest.mock import MagicMock

        for col_name in sorted(_SUMMARY_NEUTRAL_PCT_COLS):
            ws = MagicMock()
            _write_summary_cell(ws, 1, 1, col_name, 0.74, None, self._STYLES)
            ws.write_number.assert_called_once_with(1, 1, 0.74, "PCT")

    def test_summary_cell_directional_negative_keeps_red(self):
        from unittest.mock import MagicMock

        ws = MagicMock()
        _write_summary_cell(ws, 1, 1, "Max Drawdown", -0.21, None, self._STYLES)
        ws.write_number.assert_called_once_with(1, 1, -0.21, "NEG")


class TestBatchSummaryShortfallHighlight:
    """Start/End Date cells whose value carries the shortfall asterisk get
    the exception_date style (#FFC7CE background, #9C0006 font)."""

    _BATCH_RUN_ID = "batch_Results_20260719T080000"
    _COL_START = 6  # 1-based: Model, Strategy, Status, Score, Variant, Start Date
    _COL_END = 7

    def _write_and_load(self, records):
        import openpyxl

        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_batch_summary(records, self._BATCH_RUN_ID, Path(tmpdir))
            return openpyxl.load_workbook(path)["Summary"]

    def test_decorated_dates_highlighted(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        rec = _make_summary_record()
        rec.start_date = "*2006-08-31"
        rec.end_date = "2026-04-30*"
        ws = self._write_and_load([rec])
        for col in (self._COL_START, self._COL_END):
            cell = ws.cell(row=2, column=col)
            assert cell.fill.start_color.rgb == "FFFFC7CE"
            assert cell.font.color.rgb == "FF9C0006"

    def test_plain_dates_not_highlighted(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        ws = self._write_and_load([_make_summary_record()])
        for col in (self._COL_START, self._COL_END):
            cell = ws.cell(row=2, column=col)
            assert cell.fill.patternType is None

    def test_failed_row_error_text_not_highlighted(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        rec = _make_summary_record(failed=True)
        rec.error_msg = "boom * with asterisk"
        ws = self._write_and_load([rec])
        cell = ws.cell(row=2, column=self._COL_START)
        assert str(cell.value).startswith("ERROR:")
        assert cell.fill.patternType is None


# ===========================================================================
# TestExcelStyleVocabulary — Excel built-in style names/colours
# (colour-constants consolidation 2026-07-19)
# ===========================================================================


class TestExcelStyleVocabulary:
    """The winner highlight renders as selected gold (#FDF0CF fill) and the
    coverage-gap warning as Excel 'Neutral' (#FFEB9C fill, #9C6500 font)."""

    def _render_and_load(self, tmpdir, result=None):
        import shutil

        import openpyxl

        result = result or _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        metrics.universe_metrics = {
            COL_KEY_OFFENSIVE: metrics,
            COL_KEY_DEFENSIVE: metrics,
        }
        ExcelPresenter().render(
            result, metrics, model=_make_model(), output_dir=Path(tmpdir)
        )
        files = list(Path(tmpdir).glob("*.xlsx"))
        check_path = Path(tmpdir) / "check.xlsx"
        shutil.copy2(files[0], check_path)
        return openpyxl.load_workbook(check_path)

    def test_hub_winner_cf_is_selected_style(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            wb = self._render_and_load(tmpdir)
            ws = wb["Offensive"]
            selected_fill = False
            for cf in ws.conditional_formatting:
                for rule in cf.rules:
                    dxf = rule.dxf
                    if dxf is None:
                        continue
                    if dxf.fill is not None:
                        for color in (dxf.fill.fgColor, dxf.fill.bgColor):
                            if (
                                color is not None
                                and color.rgb
                                and str(color.rgb).endswith("FDF0CF")
                            ):
                                selected_fill = True
            assert selected_fill, "no CF rule with the selected gold fill found"
            wb.close()

    def test_warn_bg_is_excel_neutral_style(self):
        try:
            import openpyxl  # noqa: F401
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")
        result = _make_backtest_result(n=24)
        result.leading_asset_shortfalls = [
            AssetLeadingShortfall("VGTSX", "offensive", 12)
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            wb = self._render_and_load(tmpdir, result)
            # Model tab Performance Summary: row 3 = strategy row,
            # col 2 = Start Date (no model-level shortfall -> Neutral warn)
            cell = wb["Model"].cell(row=3, column=2)
            assert str(cell.fill.start_color.rgb).endswith("FFEB9C")
            assert str(cell.font.color.rgb).endswith("9C6500")
            wb.close()


class TestSummaryDateHighlightScope:
    """#317: the yellow per-asset date warning lands on the Model tab's
    strategy row only, and only for unexplained records. The red
    effective-window decoration still applies to every row."""

    _WARN = "FFEB9C"
    _EXC = "FFC7CE"
    _ROW_STRATEGY, _ROW_BENCHMARK = 3, 4
    _COL_START, _COL_END = 2, 3

    @staticmethod
    def _gap(ticker: str, explained: bool) -> CoverageGap:
        return CoverageGap(
            ticker=ticker,
            gap_type="trailing",
            data_start=date(1998, 1, 31),
            data_end=date(1999, 6, 30),
            window_start=date(1998, 1, 31),
            window_end=date(1999, 12, 31),
            membership_explained=explained,
        )

    def _render(self, tmp_path, result):
        openpyxl = pytest.importorskip("openpyxl")
        metrics = _make_metrics(n=24)
        metrics.universe_metrics = {COL_KEY_OFFENSIVE: metrics}
        metrics.asset_metrics = {"VFINX": metrics}
        path = ExcelPresenter().render(
            result,
            metrics,
            model=_make_model(),
            output_dir=tmp_path,
            include_asset_tabs=True,
        )
        return openpyxl.load_workbook(path)

    @staticmethod
    def _fill(ws, row, col):
        cell = ws.cell(row=row, column=col)
        return str(cell.fill.start_color.rgb) if cell.fill.patternType else None

    def test_unexplained_records_warn_strategy_row_only_on_model_tab(self, tmp_path):
        result = _make_backtest_result(n=24)
        result.leading_asset_shortfalls = [
            AssetLeadingShortfall("VGTSX", "offensive", 12, membership_explained=True),
            AssetLeadingShortfall("VFINX", "offensive", 3, membership_explained=False),
        ]
        result.price_data.coverage_gaps = [
            self._gap("VGTSX", explained=True),
            self._gap("VFINX", explained=False),
        ]
        wb = self._render(tmp_path, result)

        model = wb["Model"]
        for col in (self._COL_START, self._COL_END):
            assert self._fill(model, self._ROW_STRATEGY, col).endswith(self._WARN)
            assert self._fill(model, self._ROW_BENCHMARK, col) is None
        # Spoke tabs: neither row is highlighted, whichever series it is.
        for name in ("Offensive", "VFINX", "VBMFX"):
            if name not in wb.sheetnames:
                continue
            for row in (self._ROW_STRATEGY, self._ROW_BENCHMARK):
                for col in (self._COL_START, self._COL_END):
                    assert self._fill(wb[name], row, col) is None, (name, row, col)
        wb.close()

    def test_explained_only_records_do_not_warn(self, tmp_path):
        result = _make_backtest_result(n=24)
        result.leading_asset_shortfalls = [
            AssetLeadingShortfall("VGTSX", "offensive", 12, membership_explained=True)
        ]
        result.price_data.coverage_gaps = [self._gap("VGTSX", explained=True)]
        wb = self._render(tmp_path, result)
        model = wb["Model"]
        for row in (self._ROW_STRATEGY, self._ROW_BENCHMARK):
            for col in (self._COL_START, self._COL_END):
                assert self._fill(model, row, col) is None
        wb.close()

    def test_effective_window_decoration_still_shared_by_both_rows(self, tmp_path):
        result = _make_backtest_result(n=24)
        result.start_shortfall = True
        result.effective_start = result.period_returns.index[0].date()
        result.end_shortfall = True
        result.effective_end = result.period_returns.index[-1].date()
        # An explained-only record must not downgrade the red decoration.
        result.leading_asset_shortfalls = [
            AssetLeadingShortfall("VGTSX", "offensive", 12, membership_explained=True)
        ]
        wb = self._render(tmp_path, result)
        model = wb["Model"]
        for row in (self._ROW_STRATEGY, self._ROW_BENCHMARK):
            for col in (self._COL_START, self._COL_END):
                assert self._fill(model, row, col).endswith(self._EXC), (row, col)
        wb.close()


def test_period_loss_parameter_is_an_optional_integer():
    plain = _make_model()
    assert "Period Loss Threshold" not in [
        k for k, _, _ in build_parameters_table(plain)
    ]
    rows = build_parameters_table(replace(plain, period_loss_threshold=5))
    position = next(i for i, row in enumerate(rows) if row[0] == "Num Defensive Assets")
    assert rows[position + 1] == ("Period Loss Threshold", 5, False)
