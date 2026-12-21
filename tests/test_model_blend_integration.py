"""Offline end-to-end coverage for MODEL constituents in PORTFOLIO."""

from __future__ import annotations

from configparser import ConfigParser
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import Model, RunSpec, SiteRequest, TickerConfig
from tassall.orchestrator import Orchestrator, _build_synthetic_series
from tests.fixtures import MODEL_BLEND_TEST
from tests.presentation.test_web import read_page

_CONFIG_DIR = Path("configs/test")
_CONSTITUENTS = ("Cash-Sleeve-Test", "Savings-Sleeve-Test")


def _orchestrator(tmp_path: Path) -> Orchestrator:
    return Orchestrator(
        cache_dir=tmp_path / "cache",
        config_dir=Path("configs"),
        data_dir=Path("data"),
        today=date(2022, 12, 31),
    )


def _csv_return(ticker: str, period: str) -> float:
    frame = pd.read_csv(Path("data/CSV") / f"{ticker}.csv")
    row = frame.loc[frame["date"] == period, "return"]
    return float(row.iloc[0])


class TestModelBlendIntegration:
    @pytest.mark.parametrize(
        "dates, values",
        [
            (["2020-01-31"], [11_000.0]),
            (["2020-01-10", "2020-01-31"], [10_500.0, 11_000.0]),
            (["2020-01-02", "2020-01-31"], [10_100.0, 11_000.0]),
        ],
    )
    def test_composite_boundary_anchor_preserves_first_month_return(
        self,
        dates: list[str],
        values: list[float],
    ) -> None:
        result = SimpleNamespace(
            portfolio_value=pd.Series(values, index=pd.DatetimeIndex(dates))
        )
        constituent = Model(
            name="SLEEVE",
            description="sleeve",
            strategy="ASSET",
            start_balance=10_000.0,
        )

        series, live_index = _build_synthetic_series(
            result,  # type: ignore[arg-type]
            constituent,
            "ME",
        )

        monthly_return = series.resample("ME").last().pct_change().dropna().iloc[0]
        assert np.isclose(monthly_return, 0.1)
        assert series.index[0] == pd.Timestamp("2019-12-31")
        assert series.iloc[0] == 1.0
        assert series.index[0] not in live_index

    def test_first_period_and_unified_columns(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)

        prices, result = orchestrator._run_loaded_model(
            MODEL_BLEND_TEST,
            "CSV-Blend-Test",
            _CONFIG_DIR,
        )

        expected = 0.5 * _csv_return("CASH", "2020-01-31") + 0.5 * _csv_return(
            "SAVINGS", "2020-01-31"
        )
        assert np.isclose(result.period_returns.iloc[0], expected)
        assert set(_CONSTITUENTS).issubset(result.period_returns_df.columns)
        assert set(_CONSTITUENTS).issubset(result.portfolio_values_df.columns)
        assert prices.prices.index.max().date() <= MODEL_BLEND_TEST.end_date

    def test_model_benchmark_runs_on_non_portfolio_host(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)
        base = orchestrator.model_store.load("Cash-Parallel-Test", _CONFIG_DIR)
        host = replace(
            base,
            name="Cash-With-Model-Benchmark",
            benchmark_ticker=TickerConfig("Savings-Sleeve-Test", source="MODEL"),
        )

        with patch.object(
            Orchestrator,
            "validate_frequency_compatibility",
            wraps=Orchestrator.validate_frequency_compatibility,
        ) as validate:
            prices, result = orchestrator._run_loaded_model(
                host, host.name, _CONFIG_DIR
            )

        constituent, constituent_result = orchestrator._constituent_result(
            "Savings-Sleeve-Test",
            host,
            host.name,
            _CONFIG_DIR,
        )
        expected, _ = _build_synthetic_series(
            constituent_result,
            constituent,
            host.trading_frequency,
        )
        actual = prices.prices["Savings-Sleeve-Test"].reindex(expected.index)
        pd.testing.assert_series_equal(actual, expected, check_names=False)
        assert "Savings-Sleeve-Test" in result.period_returns_df.columns
        assert validate.call_count == 2

        metrics = orchestrator.analytics_layer.compute(result, host)
        assert metrics.benchmark_metrics is not None
        assert metrics.benchmark_metrics.model_name == "MODEL:Savings-Sleeve-Test"

    def test_coincident_benchmark_reuses_constituent_column(
        self, tmp_path: Path
    ) -> None:
        orchestrator = _orchestrator(tmp_path)
        host = replace(
            MODEL_BLEND_TEST,
            benchmark_ticker=TickerConfig("Cash-Sleeve-Test", source="MODEL"),
        )

        with patch.object(
            orchestrator,
            "_constituent_result",
            wraps=orchestrator._constituent_result,
        ) as constituent_result:
            prices, result = orchestrator._run_loaded_model(
                host,
                host.name,
                _CONFIG_DIR,
            )

        cash_calls = [
            item
            for item in constituent_result.call_args_list
            if item.args[0] == "Cash-Sleeve-Test"
        ]
        assert len(cash_calls) == 1
        assert list(prices.prices.columns).count("Cash-Sleeve-Test") == 1
        assert list(result.period_returns_df.columns).count("Cash-Sleeve-Test") == 1

        metrics = orchestrator.analytics_layer.compute(result, host)
        assert metrics.benchmark_metrics is not None
        assert metrics.asset_metrics is not None
        assert (
            metrics.benchmark_metrics.total_return
            == metrics.asset_metrics["Cash-Sleeve-Test"].total_return
        )

    def test_late_model_benchmark_uses_legacy_zero_fill(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)
        base = orchestrator.model_store.load("Cash-Parallel-Test", _CONFIG_DIR)
        host = replace(
            base,
            name="Cash-With-Late-Benchmark",
            benchmark_ticker=TickerConfig("Savings-Sleeve-Test", source="MODEL"),
        )
        constituent, complete_result = orchestrator._constituent_result(
            "Savings-Sleeve-Test",
            host,
            host.name,
            _CONFIG_DIR,
        )
        late_result = replace(
            complete_result,
            portfolio_value=complete_result.portfolio_value.iloc[3:],
        )

        with patch.object(
            orchestrator,
            "_constituent_result",
            return_value=(constituent, late_result),
        ):
            _, result = orchestrator._run_loaded_model(host, host.name, _CONFIG_DIR)

        assert result.period_returns_df is not None
        benchmark_returns = result.period_returns_df["Savings-Sleeve-Test"]
        leading = benchmark_returns.loc[
            benchmark_returns.index < late_result.portfolio_value.index[0]
        ]
        assert not leading.empty
        assert (leading == 0.0).all()

    def test_weight_sweep_reuses_each_constituent_once(self, tmp_path: Path) -> None:
        orchestrator = _orchestrator(tmp_path)
        specs = [
            RunSpec(
                model_name="CSV-Blend-Test",
                overrides={"portfolio_weights": weights},
                variant=str(weights),
            )
            for weights in ([50, 50], [60, 40])
        ]

        with patch.object(
            orchestrator,
            "_run_model_with_sleeves",
            wraps=orchestrator._run_model_with_sleeves,
        ) as run_model:
            records = orchestrator.run_batch(
                specs,
                config_dir=_CONFIG_DIR,
                output_dir=tmp_path / "output",
                workers=1,
            )

        names = [call.args[0].name for call in run_model.call_args_list]
        assert all(not record.failed for record in records)
        assert names.count("Cash-Sleeve-Test") == 1
        assert names.count("Savings-Sleeve-Test") == 1
        assert names.count("CSV-Blend-Test") == 2

    def test_workbook_uses_constituent_names_as_asset_tabs(
        self, tmp_path: Path
    ) -> None:
        openpyxl = pytest.importorskip("openpyxl")
        output_dir = tmp_path / "output"
        records = _orchestrator(tmp_path).run_batch(
            [RunSpec(model_name="CSV-Blend-Test")],
            config_dir=_CONFIG_DIR,
            excel_results=True,
            excel_assets=True,
            output_dir=output_dir,
        )

        assert not records[0].failed
        workbook_path = next(output_dir.glob("*.xlsx"))
        workbook = openpyxl.load_workbook(workbook_path, read_only=True)
        try:
            assert set(_CONSTITUENTS).issubset(workbook.sheetnames)
        finally:
            workbook.close()

    def test_parallel_sweep_matches_serial(self, tmp_path: Path) -> None:
        specs = [
            RunSpec(
                model_name="CSV-Blend-Test",
                overrides={"portfolio_weights": weights},
                variant=str(weights),
            )
            for weights in ([50, 50], [60, 40])
        ]
        serial = _orchestrator(tmp_path / "serial").run_batch(
            specs,
            config_dir=_CONFIG_DIR,
            output_dir=tmp_path / "serial-output",
            workers=1,
        )
        parallel = _orchestrator(tmp_path / "parallel").run_batch(
            specs,
            config_dir=_CONFIG_DIR,
            output_dir=tmp_path / "parallel-output",
            workers=2,
        )

        assert [record.failed for record in serial] == [False, False]
        assert [record.failed for record in parallel] == [False, False]
        assert np.allclose(
            [record.end_balance for record in serial],
            [record.end_balance for record in parallel],
        )


@pytest.fixture
def signal_catalog(tmp_path):
    catalog = tmp_path / "configs"
    catalog.mkdir()
    common = """source: CSV
start_date: 2020-01-01
end_date: 2022-12-31
risk_free_ticker: CSV|CASH
benchmark_ticker: CSV|CASH
inflation_ticker: CSV|CASH
trading_frequency: ME
trade_execution: signal_close
"""
    (catalog / "choice.ini").write_text(
        "[Choice]\n"
        + common
        + """strategy: XDM
description: Monthly CSV selection
indicators: LBP
possession_tickers: SAVINGS
offensive_tickers: SAVINGS
defensive_tickers: CASH
lbp_lengths: 1
lbp_units: M
lbp_weights: 100
lbp_weighting: PERF
"""
    )
    (catalog / "host.ini").write_text(
        "[Blend]\n"
        + common
        + """strategy: PORTFOLIO
description: Tactical sleeve plus cash
tickers: MODEL|choice.ini CSV|CASH
portfolio_weights: 50 50
rebalance_frequency: ME
"""
    )
    return catalog


def _sweep_specs():
    return [
        RunSpec(
            model_name="Blend",
            display_name=f"Blend-{weight}",
            overrides={"portfolio_weights": [weight, 100 - weight]},
        )
        for weight in (50, 70)
    ]


@pytest.mark.parametrize("workers", [1, 2])
def test_published_sweep_signals(signal_catalog, tmp_path, workers):
    site = SiteRequest(tmp_path, "test", (), (("Models", "index.html"),), "index.html")
    (tmp_path / "models").mkdir()
    records = _orchestrator(tmp_path).run_batch(
        _sweep_specs(),
        config_dir=signal_catalog,
        output_dir=tmp_path,
        workers=workers,
        site=site,
    )
    assert not any(r.failed for r in records), [r.error_msg for r in records]
    for weight, record in zip((50, 70), records, strict=True):
        payload = read_page(tmp_path / record.report_file)
        rows = payload["blend_signals"]["final"]["rows"]
        assert [(r["title"], r["weight"]) for r in rows] == [
            ("Choice", weight),
            ("CASH", 100 - weight),
        ]
        assert payload["results"]["signals"] is None


def test_serial_sweep_work_counts(signal_catalog, tmp_path, caplog):
    orch = _orchestrator(tmp_path)
    fetch = orch.market_data._fetcher.fetch

    def lagged_history(config):
        frame = fetch(config)
        return frame.loc[:"2022-11-30"] if config.ticker == "SAVINGS" else frame

    with (
        patch.object(
            orch.model_store,
            "resolve_reference",
            wraps=orch.model_store.resolve_reference,
        ) as resolve,
        patch.object(
            orch, "_run_model_with_sleeves", wraps=orch._run_model_with_sleeves
        ) as run,
        patch.object(
            Orchestrator,
            "validate_frequency_compatibility",
            wraps=Orchestrator.validate_frequency_compatibility,
        ) as validate,
        patch.object(orch.market_data._fetcher, "fetch", side_effect=lagged_history),
    ):
        records = orch.run_batch(
            _sweep_specs(), config_dir=signal_catalog, output_dir=tmp_path
        )
    assert not any(r.failed for r in records), [r.error_msg for r in records]
    assert [c.args[0].name for c in run.call_args_list] == ["Blend", "Choice", "Blend"]
    assert validate.call_count == 3
    assert sum(c.args[0] == "choice.ini" for c in resolve.call_args_list) == 6
    # Includes one genuine memo hit for the second variant.
    warnings = [
        record.message
        for record in caplog.records
        if "/ choice.ini]" in record.message
        and "DATA GAP (trailing): SAVINGS" in record.message
    ]
    assert len(warnings) == 2


def _capture_signals(orch, catalog, as_of, tmp_path):
    metrics = {}
    compute = orch.analytics_layer.compute

    def capture(result, model, context, **kwargs):
        value = compute(result, model, context, **kwargs)
        metrics[model.name] = value
        return value

    with (
        patch.object(orch.analytics_layer, "compute", side_effect=capture),
        patch("tassall.orchestrator.datetime", wraps=datetime) as clock,
    ):
        clock.now.return_value = as_of
        records = orch.run_batch(
            [RunSpec(model_name=name) for name in ("Blend", "Choice")],
            config_dir=catalog,
            output_dir=tmp_path,
        )
    assert not any(r.failed for r in records), [r.error_msg for r in records]
    allocation = metrics["Blend"].blend_signals.allocation
    embedded = metrics["Blend"].blend_signals.sleeves[0]
    standalone = metrics["Choice"].trades_report.signals
    return embedded, standalone, allocation


@pytest.mark.parametrize("day", [15, 31])
def test_same_window_blend_signals(signal_catalog, tmp_path, day):
    row, signals, allocation = _capture_signals(
        _orchestrator(tmp_path), signal_catalog, datetime(2022, 12, day), tmp_path
    )
    assert allocation.blocked_reason is None and allocation.rebalance_due
    assert allocation.target_end == (
        date(2023, 1, 31) if day == 31 else date(2022, 12, 31)
    )
    assert allocation.funds[-1].fund == "CASH"
    assert np.isclose(sum(row.target_weight for row in allocation.funds), 1)
    for fund in allocation.funds:
        assert np.isclose(sum(share for _, share in fund.moves), 1)
    assert row.final == signals.final and row.final.is_started
    if day == 15:
        assert row.current == signals.current and row.current.is_started
        assert row.current.period_end == date(2022, 12, 31)
    else:
        assert not signals.current.is_started and row.current is None


def _update_section(path, section, **settings):
    config = ConfigParser()
    config.read(path)
    config[section].update(settings)
    with path.open("w") as out:
        config.write(out)


def test_blend_preserves_imposed_window_pick(signal_catalog, tmp_path):
    common = dict(
        source="YF",
        end_date="2020-03-31",
        risk_free_ticker="YF|RF>",
        benchmark_ticker="YF|RF>",
        inflation_ticker="YF|RF>",
    )
    _update_section(
        signal_catalog / "choice.ini",
        "Choice",
        **common,
        start_date="2017-01-01",
        possession_tickers="G>",
        offensive_tickers="A>",
        defensive_tickers="DEF>",
        offensive_lbp_lengths="100",
        offensive_lbp_units="D",
        offensive_lbp_weights="100",
        offensive_lbp_weighting="PERF",
    )
    _update_section(
        signal_catalog / "host.ini",
        "Blend",
        **common,
        start_date="2020-02-01",
        tickers="MODEL|choice.ini YF|RF>",
    )
    dates = pd.date_range("2015-01-02", "2020-03-27", freq="W-FRI")

    def fetch(config):
        values = np.full(len(dates), 100.0)
        if config.ticker == "A":
            values += np.arange(len(dates))
        elif config.ticker == "G":
            # Stay defensive until March so both live windows hold a priced asset.
            values[dates >= "2020-03-01"] = 110.0
        return pd.DataFrame({"adj_close": values}, index=dates)

    orch = _orchestrator(tmp_path)
    with patch.object(orch.market_data._fetcher, "fetch", side_effect=fetch):
        row, signals, allocation = _capture_signals(
            orch, signal_catalog, datetime(2020, 3, 31), tmp_path
        )
    assert row.final.period_end == signals.final.period_end == date(2020, 3, 31)
    assert row.final.prices_through == signals.final.prices_through == date(2020, 3, 27)
    assert row.final.stance == signals.final.stance == "offensive"
    assert allocation.blocked_reason == "no_holding"
    assert row.final.holdings == () and signals.final.holdings == (("A", 1.0),)


def test_benchmark_only_model_has_no_sleeve_row(signal_catalog, tmp_path):
    _update_section(
        signal_catalog / "host.ini", "Blend", benchmark_ticker="MODEL|Cash-Sleeve-Test"
    )
    fixed = ConfigParser()
    fixed.read(_CONFIG_DIR / "model-blend-test.ini")
    fixed.remove_section("Savings-Sleeve-Test")
    fixed.remove_section("CSV-Blend-Test")
    with (signal_catalog / "fixed.ini").open("w") as out:
        fixed.write(out)
    orch = _orchestrator(tmp_path)
    site = SiteRequest(tmp_path, "test", (), (("Models", "index.html"),), "index.html")
    (tmp_path / "models").mkdir()
    (record,) = orch.run_batch(
        [RunSpec(model_name="Blend")],
        config_dir=signal_catalog,
        output_dir=tmp_path,
        site=site,
    )
    assert not record.failed, record.error_msg
    rows = read_page(tmp_path / record.report_file)["blend_signals"]["final"]["rows"]
    assert [row["title"] for row in rows] == ["Choice", "CASH"]
