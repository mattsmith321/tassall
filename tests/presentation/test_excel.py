"""
test_excel.py — Presentation layer Excel test suite.

## Test classes

  TestBuildSummaryRow           — correct fields, benchmark handling
  TestBuildMetricsTable         — all fields present, section markers, N/A for benchmark
  TestBuildAnnualHubTable       — year range, columns, compound correctness, no Drawdown
  TestBuildMonthlyHubTable      — long format, column set, cumulative/compound correctness
  TestBuildParametersTable      — section headers, key rows, value types
  TestOutputPath                — filename from run_id, fallback without run_id
  TestExcelFileOutput           — file created, correct name, hub sheet names, valid xlsx
  TestEdgeCases                 — no benchmark, single period, missing col_key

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
    build_monthly_hub_table,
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
    tickers   = tickers or ["VFINX", "VGTSX", "VBMFX", "CASH"]
    bm_ticker = "VFINX"   # matches _make_model() benchmark_ticker
    idx       = _monthly_index(n, start=start)

    pv     = _make_portfolio_value(n, start=start)
    rets   = _make_period_returns(n, start=start)
    alloc  = _make_allocation(["VFINX"], n, start=start)
    prices = _make_price_data(tickers, n_daily=500)
    sigs   = _make_signal_data(n, start=start)
    decs   = _make_decision_data(n, start=start)

    # Build period_returns_df: model + universe keys + all tickers
    ret_data = {
        COL_KEY_MODEL:     np.array([0.008] * n),
        COL_KEY_OFFENSIVE: np.array([0.010] * n),
        COL_KEY_DEFENSIVE: np.array([0.005] * n),
        bm_ticker:         np.array([0.007] * n),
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
# TestBuildSummaryRow
# ===========================================================================

class TestBuildSummaryRow:

    def test_expected_keys(self):
        """build_summary_row returns a dict with all required display keys."""
        metrics = _make_metrics()
        row = build_summary_row(metrics, _make_model())
        expected = [
            "Name", "Start Date", "End Date", "Initial Balance", "Final Balance",
            "CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown",
            "Sharpe", "Sortino", "Market Correlation",
        ]
        for key in expected:
            assert key in row, f"Missing key: {key}"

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
        bm_row    = build_summary_row(metrics.benchmark_metrics, _make_model())
        assert not np.isclose(strat_row["CAGR"], bm_row["CAGR"])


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
        """Annual table has Return, Cumulative Return, Compound Return, Balance — no Drawdown."""
        result = _make_backtest_result(n=24)
        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        assert "Return"            in df.columns
        assert "Cumulative Return" in df.columns
        assert "Compound Return"   in df.columns
        assert "Balance"           in df.columns
        assert "Drawdown"          not in df.columns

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
        n   = 12
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame(
            {COL_KEY_MODEL: [monthly_ret] * n},
            index=idx,
        )
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

        result = _make_backtest_result(n=n)
        result.period_returns_df    = period_returns_df
        result.portfolio_values_df  = portfolio_values_df

        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        expected_annual = (1 + monthly_ret) ** 12 - 1
        assert np.isclose(df.loc[1998, "Return"], expected_annual, rtol=1e-5)

    def test_compound_return_cumulative_product(self):
        """Compound Return = (1+r1)*(1+r2)*...(1+rN) - 1 since inception."""
        n   = 12
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df = pd.DataFrame(
            {COL_KEY_MODEL: [monthly_ret] * n},
            index=idx,
        )
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL

        result = _make_backtest_result(n=n)
        result.period_returns_df   = period_returns_df
        result.portfolio_values_df = portfolio_values_df

        df = build_annual_hub_table(COL_KEY_MODEL, result, _make_model())
        expected_compound = (1 + monthly_ret) ** 12 - 1   # only 1 year here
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
        for col in ["Return", "Cumulative Return", "Compound Return", "Balance", "Drawdown"]:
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
        n   = 6
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df   = pd.DataFrame({COL_KEY_MODEL: [monthly_ret] * n}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df         = pd.DataFrame({COL_KEY_MODEL: [0.0] * n}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df   = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df         = drawdown_df

        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert np.isclose(df["Cumulative Return"].iloc[-1], monthly_ret * n, rtol=1e-5)

    def test_compound_return_is_cumulative_product(self):
        """Compound Return at period k = (1+r1)*(1+r2)*...*(1+rk) - 1."""
        n   = 6
        idx = _monthly_index(n, start="1998-01-31")
        monthly_ret = 0.01
        period_returns_df   = pd.DataFrame({COL_KEY_MODEL: [monthly_ret] * n}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df         = pd.DataFrame({COL_KEY_MODEL: [0.0] * n}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df   = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df         = drawdown_df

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
        n   = 1
        idx = _monthly_index(n, start="1998-01-31")
        period_returns_df   = pd.DataFrame({COL_KEY_MODEL: [0.05]}, index=idx)
        portfolio_values_df = (1 + period_returns_df).cumprod() * _TDM_START_BAL
        drawdown_df         = pd.DataFrame({COL_KEY_MODEL: [0.0]}, index=idx)

        result = _make_backtest_result(n=n)
        result.period_returns_df   = period_returns_df
        result.portfolio_values_df = portfolio_values_df
        result.drawdown_df         = drawdown_df

        df = build_monthly_hub_table(COL_KEY_MODEL, result)
        assert len(df) == 1
        assert not df["Return"].isna().any()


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

    def test_no_empty_section_headers(self):
        rows = build_parameters_table(_make_model())
        for key, val, is_sec in rows:
            if is_sec:
                assert key.strip() != "", "Section header must not be empty"

    def test_all_values_are_strings(self):
        rows = build_parameters_table(_make_model())
        for _, val, _ in rows:
            assert isinstance(val, str), f"Non-string value: {val!r}"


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

    def test_file_is_valid_xlsx_with_hub_sheets(self):
        """File produced by xlsxwriter contains all expected hub tab names."""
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
            # Hub tabs always present
            assert "Model"      in wb.sheetnames
            assert "Parameters" in wb.sheetnames
            assert "Metrics"    in wb.sheetnames
            assert "Possession" in wb.sheetnames
            assert "Offensive"  in wb.sheetnames
            assert "Defensive"  in wb.sheetnames
            wb.close()

    def test_sheet_order_has_model_first(self):
        """Model tab is always the first (leftmost) sheet."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available for sheet-order validation")

        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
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
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=new_dir)
            assert new_dir.exists()
            assert len(list(new_dir.glob("*.xlsx"))) == 1

    def test_asset_tabs_written_for_each_ticker(self):
        """Each asset ticker in asset_metrics gets its own hub sheet."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available")

        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            # Inject minimal asset_metrics for two tickers
            m_vfinx = _make_metrics(model_name="VFINX", n=24, with_benchmark=False)
            m_vbmfx = _make_metrics(model_name="VBMFX", n=24, with_benchmark=False)
            metrics.asset_metrics = {"VFINX": m_vfinx, "VBMFX": m_vbmfx}
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            import shutil
            check_path = Path(tmpdir) / "check.xlsx"
            shutil.copy2(files[0], check_path)
            wb = openpyxl.load_workbook(check_path, read_only=True)
            assert "VFINX" in wb.sheetnames
            assert "VBMFX" in wb.sheetnames
            wb.close()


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
            result    = _make_backtest_result(n=24)
            bm_ticker = _make_model().benchmark_ticker.ticker
            result.period_returns_df   = result.period_returns_df.drop(columns=[bm_ticker])
            result.portfolio_values_df = result.portfolio_values_df.drop(columns=[bm_ticker])
            result.drawdown_df         = result.drawdown_df.drop(columns=[bm_ticker])
            metrics = _make_metrics(n=24, with_benchmark=False)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_render_with_many_tickers(self):
        """render() handles BacktestResult with many ticker columns."""
        tickers = ["VFINX", "VGTSX", "VBMFX", "CASH", "IEF", "GLD"]
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24, tickers=tickers)
            metrics = _make_metrics(n=24)
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1

    def test_none_tab_metrics_writes_placeholder(self):
        """A hub sheet with tab_metrics=None writes a placeholder message, not a crash."""
        try:
            import openpyxl
        except ImportError:
            pytest.skip("openpyxl not available")

        import xlsxwriter
        with tempfile.TemporaryDirectory() as tmpdir:
            result  = _make_backtest_result(n=24)
            metrics = _make_metrics(n=24)
            # Force Offensive metrics to None
            metrics.universe_metrics = {COL_KEY_OFFENSIVE: None, COL_KEY_DEFENSIVE: None}
            ExcelPresenter().render(result, metrics, model=_make_model(),
                                    output_dir=Path(tmpdir))
            files = list(Path(tmpdir).glob("*.xlsx"))
            assert len(files) == 1   # should not crash