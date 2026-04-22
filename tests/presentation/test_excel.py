"""
test_excel.py — Presentation layer Excel test suite.

## Test classes

  TestBuildAnnualHubTable     — hub table columns, index type, value constraints
  TestBuildSummaryRow         — row fields sourced from tab_metrics and model
  TestBuildParametersTable    — section headers, model identity, universe, tickers
  TestBuildMetricsTable       — all fields present, section markers, N/A for benchmark
  TestBuildMonthlyReturnsGrid — grid shape, Total column, partial years, NaN handling
  TestOutputPath              — filename derived from run_id, fallback without run_id
  TestHubSheetIntegration     — sheet names, tab order verified via openpyxl
  TestExcelFileOutput         — file created, correct name, opens without error
  TestEdgeCases               — no benchmark, single period, render edge cases

## Conventions

  - Build minimal synthetic BacktestResult / MetricsResult in helpers.
  - No round-trip reads of rendered cell values — assert on data being written.
  - np.isclose() for float comparisons.
  - One class per logical group.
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
    COL_KEY_DEFENSIVE,
    COL_KEY_MODEL,
    COL_KEY_OFFENSIVE,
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
    build_annual_hub_table,
    build_metrics_table,
    build_monthly_returns_grid,
    build_parameters_table,
    build_summary_row,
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


def _make_minimal_metrics(name: str, is_bm: bool = False) -> MetricsResult:
    """Build a MetricsResult with no nested universe_metrics/asset_metrics."""
    return MetricsResult(
        model_name=name,
        run_context=_make_run_context(),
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
        num_periods=12,
        positive_periods=8,
        negative_periods=4,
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


def _make_metrics(
    model_name: str = "Test Model",
    n: int = 12,
    with_benchmark: bool = True,
    run_id: str = "Test_Model_Results_20260319T120000",
) -> MetricsResult:
    """Build a full MetricsResult including universe_metrics and asset_metrics."""
    m = _make_minimal_metrics(model_name)
    m.run_context = _make_run_context(run_id=run_id)
    m.num_periods = n
    m.positive_periods = int(n * 0.66)
    m.negative_periods = int(n * 0.34)

    if with_benchmark:
        m.benchmark_metrics = _make_minimal_metrics("Vanguard 500 Index Investor",
                                                     is_bm=True)

    m.universe_metrics = {
        COL_KEY_OFFENSIVE: _make_minimal_metrics("Offensive"),
        COL_KEY_DEFENSIVE: _make_minimal_metrics("Defensive"),
    }
    m.asset_metrics = {
        "VFINX": _make_minimal_metrics("VFINX"),
        "VGTSX": _make_minimal_metrics("VGTSX"),
        "VBMFX": _make_minimal_metrics("VBMFX"),
        "CASH":  _make_minimal_metrics("CASH"),
    }
    return m


def _make_backtest_result(
    n: int = 24,
    tickers: list[str] = None,
    start: str = "1998-01-31",
) -> BacktestResult:
    """Build a minimal BacktestResult with all optional fields populated."""
    tickers   = tickers or ["VFINX", "VGTSX", "VBMFX", "CASH"]
    bm_ticker = "VFINX"
    idx       = _monthly_index(n, start=start)

    pv      = _make_portfolio_value(n, start=start)
    rets    = _make_period_returns(n, start=start)
    alloc   = _make_allocation(["VFINX"], n, start=start)
    prices  = _make_price_data(tickers, n_daily=500)
    sigs    = _make_signal_data(n, start=start)
    decs    = _make_decision_data(n, start=start)

    ret_data = {
        COL_KEY_MODEL:     rets.values,
        COL_KEY_OFFENSIVE: np.array([0.010] * n),
        COL_KEY_DEFENSIVE: np.array([0.005] * n),
    }
    for t in tickers:
        ret_data[t] = np.array([0.007] * n)
    period_returns_df = pd.DataFrame(ret_data, index=idx)

    portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

    def _dd(s: pd.Series) -> pd.Series:
        running_max = s.cummax()
        return (s - running_max) / running_max

    drawdown_df = portfolio_values_df.apply(_dd)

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
# TestBuildAnnualHubTable
# ===========================================================================

class TestBuildAnnualHubTable:

    def test_has_required_columns(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is not None
        assert list(df.columns) == ["Return", "Cumulative Return",
                                     "Portfolio Value", "Drawdown"]

    def test_year_index_is_integer(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is not None
        for yr in df.index:
            assert isinstance(yr, (int, np.integer))

    def test_return_column_matches_annual_returns_df(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is not None
        expected = result.annual_returns_df[COL_KEY_MODEL]
        assert np.allclose(df["Return"].values, expected.reindex(df.index).values,
                           equal_nan=True)

    def test_portfolio_value_positive(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is not None
        assert (df["Portfolio Value"].dropna() > 0).all()

    def test_drawdown_non_positive(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert df is not None
        assert (df["Drawdown"].dropna() <= 1e-10).all()

    def test_returns_none_for_missing_col_key(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table("NONEXISTENT", result, _make_model())
        assert df is None

    def test_asset_key_works(self):
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table("VFINX", result, _make_model())
        assert df is not None
        assert len(df) > 0


# ===========================================================================
# TestBuildSummaryRow
# ===========================================================================

class TestBuildSummaryRow:

    def test_strategy_row_uses_tab_metrics(self):
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        assert row["Name"] == metrics.model_name
        assert np.isclose(row["CAGR"], metrics.cagr)

    def test_benchmark_row_uses_benchmark_metrics(self):
        metrics = _make_metrics(with_benchmark=True)
        bm = metrics.benchmark_metrics
        row = build_summary_row(bm, _make_model())
        assert row["Name"] == bm.model_name
        assert np.isclose(row["CAGR"], bm.cagr)

    def test_dates_from_model(self):
        model = _make_model()
        metrics = _make_metrics()
        row = build_summary_row(metrics, model)
        assert row["Start Date"] == str(model.start_date)
        assert row["End Date"]   == str(model.end_date)

    def test_balance_from_model(self):
        model = _make_model()
        metrics = _make_metrics()
        row = build_summary_row(metrics, model)
        assert np.isclose(row["Initial Balance"], model.start_balance)

    def test_final_balance_derived(self):
        model = _make_model()
        metrics = _make_metrics()
        row = build_summary_row(metrics, model)
        expected = model.start_balance * (1 + metrics.total_return)
        assert np.isclose(row["Final Balance"], expected)

    def test_expected_keys(self):
        row = build_summary_row(_make_metrics(), _make_model())
        expected_keys = [
            "Name", "Start Date", "End Date", "Initial Balance", "Final Balance",
            "CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown",
            "Sharpe", "Sortino", "Market Correlation",
        ]
        assert list(row.keys()) == expected_keys


# ===========================================================================
# TestBuildParametersTable
# ===========================================================================

class TestBuildParametersTable:

    def test_has_model_identity_section(self):
        rows = build_parameters_table(_make_model())
        section_keys = [k for k, v, is_sec in rows if is_sec]
        assert "Model Identity" in section_keys

    def test_has_simulation_section(self):
        rows = build_parameters_table(_make_model())
        section_keys = [k for k, v, is_sec in rows if is_sec]
        assert "Simulation" in section_keys

    def test_has_universe_section(self):
        rows = build_parameters_table(_make_model())
        section_keys = [k for k, v, is_sec in rows if is_sec]
        assert "Universe Compositions" in section_keys

    def test_ticker_format_source_prefix(self):
        """Ticker values use SOURCE|TICKER format."""
        rows = build_parameters_table(_make_model())
        data_rows = {k: v for k, v, is_sec in rows if not is_sec}
        bm_val = data_rows.get("Benchmark Ticker", "")
        assert "|" in bm_val, f"Expected 'SOURCE|TICKER' format, got: {bm_val!r}"

    def test_model_name_present(self):
        rows = build_parameters_table(_make_model())
        data_rows = {k: v for k, v, is_sec in rows if not is_sec}
        assert data_rows.get("Name") == "Test Model"

    def test_is_list_of_tuples(self):
        rows = build_parameters_table(_make_model())
        assert isinstance(rows, list)
        for item in rows:
            assert len(item) == 3
            assert isinstance(item[2], bool)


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
        numeric_rows = df[~df["Metric"].str.startswith("--") & (df["Metric"] != "")]
        na_rows = numeric_rows[numeric_rows["Benchmark"] == "N/A"]
        assert len(na_rows) > 0

    def test_max_drawdown_is_negative(self):
        metrics = _make_metrics()
        df = build_metrics_table(metrics, _make_model())
        row = df[df["Metric"] == "Maximum Drawdown"].iloc[0]
        assert float(row["Strategy"]) < 0


# ===========================================================================
# TestBuildMonthlyReturnsGrid
# ===========================================================================

class TestBuildMonthlyReturnsGrid:

    def test_grid_shape(self):
        """24 months of returns -> 2 years, 13 columns (Jan-Dec + Total)."""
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
        """3-month series -> only Jan/Feb/Mar populated; Apr-Dec are NaN."""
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
# TestHubSheetIntegration
# ===========================================================================

class TestHubSheetIntegration:
    """Verify tab structure using openpyxl for round-trip sheet-name checks."""

    @pytest.fixture
    def rendered_wb(self):
        """Render a workbook and return the path + openpyxl wb."""
        openpyxl = pytest.importorskip("openpyxl")
        import shutil
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            yield wb
            wb.close()

    def test_model_tab_written(self, rendered_wb):
        assert "Model" in rendered_wb.sheetnames

    def test_offensive_tab_written(self, rendered_wb):
        assert "Offensive" in rendered_wb.sheetnames

    def test_defensive_tab_written(self, rendered_wb):
        assert "Defensive" in rendered_wb.sheetnames

    def test_parameters_tab_written(self, rendered_wb):
        assert "Parameters" in rendered_wb.sheetnames

    def test_metrics_tab_written(self, rendered_wb):
        assert "Metrics" in rendered_wb.sheetnames

    def test_possession_tab_written(self, rendered_wb):
        assert "Possession" in rendered_wb.sheetnames

    def test_asset_tabs_written_for_each_ticker(self, rendered_wb):
        """Each key in asset_metrics gets its own tab."""
        expected_tickers = {"VFINX", "VGTSX", "VBMFX", "CASH"}
        assert expected_tickers.issubset(set(rendered_wb.sheetnames))

    def test_tab_order_correct(self, rendered_wb):
        """Model is first; Parameters, Metrics, Possession follow."""
        names = rendered_wb.sheetnames
        assert names[0] == "Model"
        assert names[1] == "Parameters"
        assert names[2] == "Metrics"
        assert names[3] == "Possession"


# ===========================================================================
# TestExcelFileOutput
# ===========================================================================

class TestExcelFileOutput:

    def test_file_is_created(self):
        """render() produces a file at the expected path."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1, f"Expected 1 xlsx file, found: {files}"

    def test_filename_matches_run_id(self):
        run_id = "TestModel_Results_20260319T120000"
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24, run_id=run_id)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert any(run_id in f.name for f in files)

    def test_file_is_valid_xlsx(self):
        """File produced by xlsxwriter can be opened by openpyxl."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for round-trip validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

            import shutil
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert "Model"      in wb.sheetnames
            assert "Parameters" in wb.sheetnames
            assert "Metrics"    in wb.sheetnames
            assert "Possession" in wb.sheetnames
            assert "Offensive"  in wb.sheetnames
            assert "Defensive"  in wb.sheetnames
            wb.close()

    def test_output_dir_created_if_missing(self):
        """render() creates output_dir if it does not exist."""
        with tempfile.TemporaryDirectory() as tmpdir:
            new_dir = Path(tmpdir) / "new_subdir" / "deep"
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=new_dir)
            assert new_dir.exists()
            assert len(list(new_dir.glob("*.xlsx"))) == 1


# ===========================================================================
# TestEdgeCases
# ===========================================================================

class TestEdgeCases:

    def test_single_period_monthly_grid(self):
        """One period -> one year, Jan column populated, others NaN."""
        rets = pd.Series([0.05],
                          index=pd.DatetimeIndex(["1998-01-31"]),
                          name="period_return")
        grid = build_monthly_returns_grid(rets, "single")
        assert len(grid) == 1
        assert not pd.isna(grid.loc[1998, "Jan"])
        assert pd.isna(grid.loc[1998, "Feb"])

    def test_annual_hub_table_none_for_empty_df(self):
        """Returns None when col_key is absent from all DataFrames."""
        result = _make_backtest_result(n=12)
        df = build_annual_hub_table("NONEXISTENT_KEY", result, _make_model())
        assert df is None

    def test_render_without_benchmark(self):
        """render() completes without error when benchmark columns are absent."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result    = _make_backtest_result(n=24)
            bm_ticker = _make_model().benchmark_ticker.ticker
            result.period_returns_df   = result.period_returns_df.drop(columns=[bm_ticker])
            result.portfolio_values_df = result.portfolio_values_df.drop(columns=[bm_ticker])
            result.drawdown_df         = result.drawdown_df.drop(columns=[bm_ticker])
            result.annual_returns_df   = result.annual_returns_df.drop(columns=[bm_ticker])
            metrics = _make_metrics(n=24, with_benchmark=False)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_with_many_tickers(self):
        """render() handles wide BacktestResult (many ticker columns)."""
        tickers = ["VFINX", "VGTSX", "VBMFX", "CASH", "IEF", "GLD"]
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24, tickers=tickers)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_no_universe_metrics(self):
        """render() handles missing universe_metrics gracefully (stub tabs)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            metrics.universe_metrics = None
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_no_asset_metrics(self):
        """render() handles missing asset_metrics gracefully (no asset tabs)."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            metrics.asset_metrics = None
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1
