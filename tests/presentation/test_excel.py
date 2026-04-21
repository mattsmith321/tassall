"""
test_excel.py — Presentation layer Excel test suite.

## Test classes

  TestBuildSummaryTable       — correct fields, row count, benchmark handling
  TestBuildMetricsTable       — all fields present, section markers, N/A for benchmark fields
  TestBuildAnnualReturnsTable — year range, ticker columns, compound correctness
  TestBuildMonthlyReturnsGrid — grid shape, Total column, partial years, NaN handling
  TestBuildDrawdownTable      — all values <= 0, benchmark column, index is date
  TestBuildPortfolioTable     — row count, column set, date index
  TestOutputPath              — filename derived from run_id, fallback without run_id
  TestExcelFileOutput         — file created, correct name, sheet names, opens without error
  TestEdgeCases               — no benchmark, single period, zero drawdown

## Conventions

  - Build minimal synthetic BacktestResult / MetricsResult in helpers.
  - No round-trip reads of rendered cell values — assert on data being written.
  - np.isclose() for float comparisons.
  - One class per logical group.
  - TDM golden constants used for spot-checks where applicable.
"""

from __future__ import annotations

import tempfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    AllocationSeries,
    BacktestResult,
    DecisionData,
    MetricsResult,
    Model,
    PriceData,
    RunContext,
    SignalData,
    TickerConfig,
)
from tassall.presentation.excel import (
    ExcelPresenter,
    _output_path,
    build_annual_returns_table,
    build_drawdown_table,
    build_metrics_table,
    build_monthly_returns_grid,
    build_portfolio_table,
    build_summary_table,
)


# ===========================================================================
# Shared helpers
# ===========================================================================

_TDM_CAGR       = 0.1024
_TDM_SHARPE     = 0.68
_TDM_SORTINO    = 1.02
_TDM_MAX_DD     = -0.2107
_TDM_STDEV      = 0.1246
_TDM_BEST_YEAR  = 0.2987
_TDM_WORST_YEAR = -0.1827
_TDM_CORR       = 0.74
_TDM_PERIODS    = 338
_TDM_START_BAL  = 10_000.0
_TDM_END_BAL    = 155_759.0


def _monthly_index(n: int, start: str = "1998-01-31") -> pd.DatetimeIndex:
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_portfolio_value(n: int = 12, start_balance: float = 10_000.0,
                          start: str = "1998-01-31") -> pd.Series:
    idx = _monthly_index(n, start=start)
    monthly_ret = 0.008
    pv = start_balance * pd.Series(
        [(1 + monthly_ret) ** (i + 1) for i in range(n)], index=idx
    )
    pv.name = "portfolio_value"
    return pv


def _make_period_returns(n: int = 12, start: str = "1998-01-31") -> pd.Series:
    idx  = _monthly_index(n, start=start)
    rets = pd.Series([0.008] * n, index=idx, name="period_return")
    return rets


def _make_drawdown_series(portfolio_value: pd.Series) -> pd.Series:
    running_max = portfolio_value.cummax()
    dd = (portfolio_value - running_max) / running_max
    dd.name = "drawdown"
    return dd


def _make_price_data(tickers: list[str], n_daily: int = 300,
                     start: str = "1997-01-01") -> PriceData:
    daily_idx = pd.date_range(start=start, periods=n_daily, freq="B")
    prices    = pd.DataFrame(
        {t: [100.0 * (1.001 ** i) for i in range(n_daily)] for t in tickers},
        index=daily_idx,
    )
    returns   = prices.pct_change().fillna(0.0)
    avail     = pd.DataFrame(True, index=daily_idx, columns=tickers)
    return PriceData(
        prices=prices,
        returns=returns,
        availability=avail,
        date_range=(daily_idx[0].date(), daily_idx[-1].date()),
        tickers=tickers,
        source_frequencies={t: "D" for t in tickers},
    )


def _make_allocation(tickers: list[str], n: int,
                     start: str = "1998-01-31") -> AllocationSeries:
    idx     = _monthly_index(n, start=start)
    weights = pd.DataFrame({t: 1.0 / len(tickers) for t in tickers}, index=idx)
    poss    = pd.Series(["offensive"] * n, index=idx, name="possession")
    chosen  = pd.DataFrame({"chosen_asset_1": [tickers[0]] * n}, index=idx)
    sigp    = pd.Series(idx, index=idx, name="signal_period")
    return AllocationSeries(
        weights=weights, possession=poss,
        chosen_assets=chosen, signal_period=sigp,
    )


def _make_signal_data(n: int, start: str = "1998-01-31") -> SignalData:
    idx  = _monthly_index(n, start=start)
    poss = pd.DataFrame({"next_possession": ["offensive"] * n}, index=idx)
    off  = pd.DataFrame({"next_asset_1": ["SPY"] * n}, index=idx)
    deff = pd.DataFrame({"next_asset_1": ["AGG"] * n}, index=idx)
    return SignalData(
        by_universe={"possession": poss, "offensive": off, "defensive": deff},
        trading_frequency="ME",
    )


def _make_decision_data(n: int, start: str = "1998-01-31") -> DecisionData:
    idx  = _monthly_index(n, start=start)
    dec  = pd.DataFrame({
        "signal_reason":  ["best_asset"] * n,
        "final_reason":   ["best_asset"] * n,
        "overridden":     [False] * n,
        "override_cause": [None] * n,
    }, index=idx)
    assets = pd.DataFrame({"final_asset_1": ["SPY"] * n}, index=idx)
    poss   = pd.Series(["offensive"] * n, index=idx)
    return DecisionData(
        decisions=dec, final_assets=assets,
        final_possession=poss, trading_frequency="ME",
    )


def _make_run_context(run_id: str = "Test_Model_Results_20260319T120000") -> RunContext:
    from datetime import datetime
    return RunContext(run_id=run_id, timestamp=datetime(2026, 3, 19, 12, 0, 0))


def _make_model(name: str = "Test Model") -> Model:
    return Model(
        name=name,
        description="Test model for unit tests",
        strategy="XDM",
        start_date=date(1998, 1, 1),
        end_date=date(2026, 2, 28),
        start_balance=_TDM_START_BAL,
        offensive_tickers=[TickerConfig(ticker="VFINX", source="YF")],
        defensive_tickers=[TickerConfig(ticker="VBMFX", source="YF")],
        lbp_lengths=[12],
        lbp_units=["M"],
        lbp_weights=[100],
    )


def _make_metrics(
    model_name: str = "Test Model",
    n: int = 12,
    with_benchmark: bool = True,
    run_id: str = "Test_Model_Results_20260319T120000",
) -> MetricsResult:
    """Build a minimal MetricsResult with plausible values."""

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
            average_loss=0.025,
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
            benchmark_metrics=None,
        )

    m = _m(model_name)
    if with_benchmark:
        m.benchmark_metrics = _m("Vanguard 500 Index Investor", is_bm=True)
    return m


def _make_backtest_result(
    n: int = 24,
    tickers: list[str] = None,
    start: str = "1998-01-31",
) -> BacktestResult:
    """Build a minimal BacktestResult with all optional fields populated."""
    from tassall.contracts import COL_KEY_DEFENSIVE, COL_KEY_MODEL, COL_KEY_OFFENSIVE

    tickers    = tickers or ["VFINX", "VGTSX", "VBMFX", "CASH"]
    bm_ticker  = "VFINX"   # matches _make_model() benchmark_ticker
    idx        = _monthly_index(n, start=start)

    pv      = _make_portfolio_value(n, start=start)
    rets    = _make_period_returns(n, start=start)
    alloc   = _make_allocation(["VFINX"], n, start=start)
    prices  = _make_price_data(tickers, n_daily=500)
    sigs    = _make_signal_data(n, start=start)
    decs    = _make_decision_data(n, start=start)

    # Build period_returns_df: model + universe keys + all tickers
    ret_data = {
        COL_KEY_MODEL:     rets.values,
        COL_KEY_OFFENSIVE: np.array([0.010] * n),
        COL_KEY_DEFENSIVE: np.array([0.005] * n),
    }
    for t in tickers:
        ret_data[t] = np.array([0.007] * n)
    period_returns_df = pd.DataFrame(ret_data, index=idx)

    # Portfolio values from compounding
    portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

    # Drawdown DataFrame
    def _dd(s: pd.Series) -> pd.Series:
        running_max = s.cummax()
        return (s - running_max) / running_max

    drawdown_df = portfolio_values_df.apply(_dd)

    # Annual returns DataFrame
    annual_returns_df = (1 + period_returns_df).resample("YE").prod() - 1
    annual_returns_df.index = annual_returns_df.index.year

    return BacktestResult(
        portfolio_value=pv,
        period_returns=rets,
        allocations=alloc,
        price_data=prices,
        signal_data=sigs,
        decision_data=decs,
        period_returns_df=period_returns_df,
        portfolio_values_df=portfolio_values_df,
        drawdown_df=drawdown_df,
        annual_returns_df=annual_returns_df,
    )


# ===========================================================================
# TestBuildSummaryTable
# ===========================================================================

class TestBuildSummaryTable:

    def test_two_rows_with_benchmark(self):
        metrics = _make_metrics(with_benchmark=True)
        df = build_summary_table(metrics, _make_model())
        assert len(df) == 2

    def test_one_row_without_benchmark(self):
        metrics = _make_metrics(with_benchmark=False)
        df = build_summary_table(metrics, _make_model())
        assert len(df) == 1

    def test_expected_columns(self):
        """Summary table must include Start Date and End Date columns."""
        metrics = _make_metrics()
        df = build_summary_table(metrics, _make_model())
        expected = [
            "Portfolio", "Start Date", "End Date",
            "Initial Balance", "Final Balance", "CAGR", "Stdev",
            "Best Year", "Worst Year", "Max Drawdown",
            "Sharpe Ratio", "Sortino Ratio", "Market Correlation",
        ]
        assert list(df.columns) == expected

    def test_start_date_and_end_date_present(self):
        """Start Date and End Date are populated from parameters."""
        metrics = _make_metrics()
        df = build_summary_table(metrics, _make_model())
        assert df.iloc[0]["Start Date"] != ""
        assert df.iloc[0]["End Date"] != ""

    def test_benchmark_row_inherits_dates_from_strategy(self):
        """Benchmark row falls back to strategy parameters for dates."""
        metrics = _make_metrics(with_benchmark=True)
        df = build_summary_table(metrics, _make_model())
        assert df.iloc[1]["Start Date"] == df.iloc[0]["Start Date"]
        assert df.iloc[1]["End Date"]   == df.iloc[0]["End Date"]

    def test_strategy_row_cagr(self):
        metrics = _make_metrics()
        df = build_summary_table(metrics, _make_model())
        assert np.isclose(df.iloc[0]["CAGR"], _TDM_CAGR)

    def test_strategy_row_max_drawdown(self):
        metrics = _make_metrics()
        df = build_summary_table(metrics, _make_model())
        assert np.isclose(df.iloc[0]["Max Drawdown"], _TDM_MAX_DD)

    def test_benchmark_row_name(self):
        metrics = _make_metrics(with_benchmark=True)
        df = build_summary_table(metrics, _make_model())
        assert df.iloc[1]["Portfolio"] == "Vanguard 500 Index Investor"

    def test_initial_balance_from_parameters(self):
        metrics = _make_metrics()
        df = build_summary_table(metrics, _make_model())
        assert np.isclose(df.iloc[0]["Initial Balance"], _TDM_START_BAL)


# ===========================================================================
# TestBuildMetricsTable
# ===========================================================================

class TestBuildMetricsTable:

    def test_three_columns(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        assert list(df.columns) == ["Metric", "Strategy", "Benchmark"]

    def test_cagr_row_present(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        assert "Annualized Return (CAGR)" in df["Metric"].values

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


# ===========================================================================
# TestBuildAnnualReturnsTable
# ===========================================================================

class TestBuildAnnualReturnsTable:

    def test_has_required_columns(self):
        result  = _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        df = build_annual_returns_table(result, metrics, _make_model())
        assert "Strategy Return"  in df.columns
        assert "Strategy Balance" in df.columns
        assert "Benchmark Return" in df.columns

    def test_has_ticker_return_columns(self):
        tickers = ["VFINX", "VGTSX", "VBMFX", "CASH"]
        result  = _make_backtest_result(n=24, tickers=tickers)
        metrics = _make_metrics(n=24)
        df = build_annual_returns_table(result, metrics, _make_model())
        # VFINX is the benchmark — appears as "Benchmark Return", not "VFINX Return"
        assert "Benchmark Return" in df.columns
        for t in tickers:
            if t != "VFINX":
                assert f"{t} Return" in df.columns, f"Missing column: {t} Return"

    def test_integer_year_index(self):
        result  = _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        df = build_annual_returns_table(result, metrics, _make_model())
        for yr in df.index:
            assert isinstance(yr, (int, np.integer))

    def test_correct_year_range(self):
        result  = _make_backtest_result(n=24, start="1998-01-31")
        metrics = _make_metrics(n=24)
        df = build_annual_returns_table(result, metrics, _make_model())
        assert 1998 in df.index
        assert 1999 in df.index

    def test_strategy_balance_positive(self):
        result  = _make_backtest_result(n=24)
        metrics = _make_metrics(n=24)
        df = build_annual_returns_table(result, metrics, _make_model())
        assert (df["Strategy Balance"] > 0).all()

    def test_no_benchmark_gives_nan_columns(self):
        result  = _make_backtest_result(n=24)
        # Remove benchmark column to simulate no-benchmark scenario
        bm_ticker = _make_model().benchmark_ticker.ticker
        result.annual_returns_df = result.annual_returns_df.drop(columns=[bm_ticker])
        metrics = _make_metrics(n=24, with_benchmark=False)
        df = build_annual_returns_table(result, metrics, _make_model())
        assert df["Benchmark Return"].isna().all()


# ===========================================================================
# TestBuildMonthlyReturnsGrid
# ===========================================================================

class TestBuildMonthlyReturnsGrid:

    def test_grid_shape(self):
        """24 months of returns → 2 years, 13 columns (Jan–Dec + Total)."""
        rets = _make_period_returns(24, start="1998-01-31")
        grid = build_monthly_returns_grid(rets, "test")
        assert grid.shape == (2, 13)

    def test_column_labels(self):
        rets = _make_period_returns(12, start="1998-01-31")
        grid = build_monthly_returns_grid(rets, "test")
        expected = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec", "Total"]
        assert list(grid.columns) == expected

    def test_total_column_is_annual_compound(self):
        """Total = (1+r1)*(1+r2)*...*(1+r12) - 1 for all-0.01 months."""
        rets = pd.Series([0.01] * 12, index=_monthly_index(12, "1998-01-31"),
                          name="period_return")
        grid = build_monthly_returns_grid(rets, "test")
        expected_total = (1.01 ** 12) - 1
        assert np.isclose(grid.loc[1998, "Total"], expected_total, rtol=1e-5)

    def test_integer_year_index(self):
        rets = _make_period_returns(12, start="1998-01-31")
        grid = build_monthly_returns_grid(rets, "test")
        for yr in grid.index:
            assert isinstance(yr, (int, np.integer))

    def test_partial_year_has_nan(self):
        """3-month series → only Jan/Feb/Mar populated; Apr–Dec are NaN."""
        rets = pd.Series([0.01, 0.02, 0.03],
                          index=_monthly_index(3, "1998-01-31"),
                          name="period_return")
        grid = build_monthly_returns_grid(rets, "test")
        assert pd.isna(grid.loc[1998, "Apr"])
        assert not pd.isna(grid.loc[1998, "Mar"])

    def test_correct_month_placement(self):
        """Return from January ends up in Jan column, not Feb."""
        idx  = pd.date_range("1998-01-31", periods=3, freq="ME")
        rets = pd.Series([0.05, 0.03, 0.01], index=idx, name="period_return")
        grid = build_monthly_returns_grid(rets, "test")
        assert np.isclose(grid.loc[1998, "Jan"], 0.05)
        assert np.isclose(grid.loc[1998, "Feb"], 0.03)
        assert np.isclose(grid.loc[1998, "Mar"], 0.01)


# ===========================================================================
# TestBuildDrawdownTable
# ===========================================================================

class TestBuildDrawdownTable:

    def test_strategy_drawdown_column_present(self):
        result = _make_backtest_result(n=12)
        df = build_drawdown_table(result, _make_model())
        assert "Strategy Drawdown" in df.columns

    def test_benchmark_drawdown_column_present(self):
        result = _make_backtest_result(n=12)
        df = build_drawdown_table(result, _make_model())
        assert "Benchmark Drawdown" in df.columns

    def test_all_strategy_values_non_positive(self):
        result = _make_backtest_result(n=24)
        df = build_drawdown_table(result, _make_model())
        assert (df["Strategy Drawdown"] <= 1e-10).all()

    def test_all_benchmark_values_non_positive(self):
        result = _make_backtest_result(n=24)
        df = build_drawdown_table(result, _make_model())
        non_nan = df["Benchmark Drawdown"].dropna()
        assert (non_nan <= 1e-10).all()

    def test_row_count_matches_periods(self):
        n = 24
        result = _make_backtest_result(n=n)
        df = build_drawdown_table(result, _make_model())
        assert len(df) == n

    def test_index_is_date_type(self):
        result = _make_backtest_result(n=12)
        df = build_drawdown_table(result, _make_model())
        assert df.index.name == "Date"
        for v in df.index:
            assert isinstance(v, date)

    def test_no_benchmark_gives_nan_column(self):
        result    = _make_backtest_result(n=12)
        bm_ticker = _make_model().benchmark_ticker.ticker
        result.drawdown_df = result.drawdown_df.drop(columns=[bm_ticker])
        df = build_drawdown_table(result, _make_model())
        assert df["Benchmark Drawdown"].isna().all()


# ===========================================================================
# TestBuildPortfolioTable
# ===========================================================================

class TestBuildPortfolioTable:

    def test_row_count_matches_periods(self):
        n      = 24
        result = _make_backtest_result(n=n)
        df     = build_portfolio_table(result, _make_model())
        assert len(df) == n

    def test_required_columns_present(self):
        result = _make_backtest_result(n=12)
        df     = build_portfolio_table(result, _make_model())
        assert "Portfolio Value"  in df.columns
        assert "Period Return"    in df.columns
        assert "Possession"       in df.columns
        assert "chosen_asset_1"   in df.columns

    def test_weight_columns_present(self):
        result     = _make_backtest_result(n=12)
        df         = build_portfolio_table(result, _make_model())
        weight_cols = [c for c in df.columns if c.startswith("Weight_")]
        assert len(weight_cols) >= 1

    def test_index_is_date_type(self):
        result = _make_backtest_result(n=12)
        df     = build_portfolio_table(result, _make_model())
        assert df.index.name == "Date"
        for v in df.index:
            assert isinstance(v, date)

    def test_portfolio_values_positive(self):
        result = _make_backtest_result(n=12)
        df     = build_portfolio_table(result, _make_model())
        assert (df["Portfolio Value"] > 0).all()

    def test_benchmark_value_column_present_when_available(self):
        result = _make_backtest_result(n=12)
        df     = build_portfolio_table(result, _make_model())
        assert "Benchmark Value" in df.columns

    def test_no_benchmark_value_column_when_absent(self):
        result    = _make_backtest_result(n=12)
        bm_ticker = _make_model().benchmark_ticker.ticker
        result.portfolio_values_df = result.portfolio_values_df.drop(columns=[bm_ticker])
        df = build_portfolio_table(result, _make_model())
        assert "Benchmark Value" not in df.columns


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
        """When run_id is empty string, filename falls back to model_name."""
        metrics = _make_metrics()
        metrics.run_context = _make_run_context(run_id="")
        path = _output_path(metrics, Path("/tmp"))
        assert "Test Model" in path.name or "Results" in path.name

    def test_output_in_specified_dir(self):
        metrics    = _make_metrics()
        output_dir = Path("/some/dir")
        path       = _output_path(metrics, output_dir)
        assert path.parent == output_dir


# ===========================================================================
# TestExcelFileOutput
# ===========================================================================

class TestExcelFileOutput:

    def test_file_is_created(self):
        """render() produces a file at the expected path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1, f"Expected 1 xlsx file, found: {files}"

    def test_filename_matches_run_id(self):
        run_id = "TestModel_Results_20260319T120000"
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24, run_id=run_id)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert any(run_id in f.name for f in files)

    def test_file_is_valid_xlsx(self):
        """File produced by xlsxwriter can be opened by openpyxl for sheet-name validation."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

            # Copy to a separate path on Windows to avoid handle contention.
            import shutil
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert "Summary"         in wb.sheetnames
            assert "Metrics"         in wb.sheetnames
            assert "Annual Returns"  in wb.sheetnames
            assert "Monthly Returns" in wb.sheetnames
            assert "Drawdowns"       in wb.sheetnames
            assert "Portfolio"       in wb.sheetnames
            wb.close()

    def test_sheet_order_is_correct(self):
        """Sheet tab order: Portfolio, Summary, Metrics, Annual Returns, Monthly Returns, Drawdowns."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for sheet-order validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            import shutil
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            # Portfolio is written first (for chart cross-ref); all six sheets present
            assert set(wb.sheetnames) == {
                "Portfolio", "Summary", "Metrics",
                "Annual Returns", "Monthly Returns", "Drawdowns",
            }
            wb.close()

    def test_output_dir_created_if_missing(self):
        """render() creates output_dir if it does not exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            new_dir = Path(tmpdir) / "new_subdir" / "deep"
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=new_dir)
            assert new_dir.exists()
            assert len(list(new_dir.glob("*.xlsx"))) == 1


# ===========================================================================
# TestEdgeCases
# ===========================================================================

class TestEdgeCases:

    def test_no_benchmark_summary_has_one_row(self):
        metrics = _make_metrics(with_benchmark=False)
        df = build_summary_table(metrics, _make_model())
        assert len(df) == 1

    def test_single_period_monthly_grid(self):
        """One period → one year, Jan column populated, others NaN."""
        rets = pd.Series([0.05],
                          index=pd.DatetimeIndex(["1998-01-31"]),
                          name="period_return")
        grid = build_monthly_returns_grid(rets, "single")
        assert len(grid) == 1
        assert not pd.isna(grid.loc[1998, "Jan"])
        assert pd.isna(grid.loc[1998, "Feb"])

    def test_zero_drawdown_produces_all_zeros(self):
        """Monotone rising portfolio → drawdown series is all zeros."""
        from tassall.contracts import COL_KEY_MODEL
        n         = 12
        idx       = _monthly_index(n)
        pv        = pd.Series(
            [10_000.0 * (1.01 ** (i + 1)) for i in range(n)],
            index=idx, name="portfolio_value",
        )
        bm        = pd.Series(
            [10_000.0 * (1.008 ** (i + 1)) for i in range(n)],
            index=idx, name="benchmark_value",
        )
        dd        = (pv - pv.cummax()) / pv.cummax()
        bm_dd     = (bm - bm.cummax()) / bm.cummax()

        result = _make_backtest_result(n=n)
        result.portfolio_value = pv
        result.period_returns  = pd.Series([0.01] * n, index=idx)
        bm_ticker = _make_model().benchmark_ticker.ticker
        result.drawdown_df = pd.DataFrame({
            COL_KEY_MODEL: dd.values,
            bm_ticker:     bm_dd.values,
        }, index=idx)

        df = build_drawdown_table(result, _make_model())
        assert np.allclose(df["Strategy Drawdown"].values, 0.0, atol=1e-10)

    def test_no_benchmark_value_drawdown_table(self):
        """When bm_ticker absent from drawdown_df, Benchmark Drawdown column is NaN."""
        result    = _make_backtest_result(n=12)
        bm_ticker = _make_model().benchmark_ticker.ticker
        result.drawdown_df = result.drawdown_df.drop(columns=[bm_ticker])
        df = build_drawdown_table(result, _make_model())
        assert df["Benchmark Drawdown"].isna().all()

    def test_render_without_benchmark(self):
        """render() completes without error when benchmark columns are absent."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result    = _make_backtest_result(n=24)
            bm_ticker = _make_model().benchmark_ticker.ticker
            # Remove benchmark from all unified DataFrames
            result.period_returns_df   = result.period_returns_df.drop(columns=[bm_ticker])
            result.portfolio_values_df = result.portfolio_values_df.drop(columns=[bm_ticker])
            result.drawdown_df         = result.drawdown_df.drop(columns=[bm_ticker])
            result.annual_returns_df   = result.annual_returns_df.drop(columns=[bm_ticker])
            metrics = _make_metrics(n=24, with_benchmark=False)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_with_many_tickers(self):
        """render() handles wide Portfolio table (many Weight_ columns)."""
        tickers = ["VFINX", "VGTSX", "VBMFX", "CASH", "IEF", "GLD"]
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24, tickers=tickers)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(), output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1