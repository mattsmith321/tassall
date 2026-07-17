"""
tests/test_orchestrator.py

Unit tests for tassall.orchestrator.Orchestrator.

Specifically covers frequency compatibility validation —
the cross-layer check that runs post-fetch before indicators.

All market data I/O is mocked. These tests do not touch disk or network.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tassall.contracts import LbpConfig, Model, PriceData, RunSpec, TaaConfig, TickerConfig
from tassall.orchestrator import Orchestrator, FrequencyCompatibilityError, _build_summary_record
from tests.conftest import make_daily_prices


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_price_data(source_frequencies: dict[str, str]) -> PriceData:
    """Build a minimal PriceData with controlled source_frequencies."""
    tickers = list(source_frequencies.keys())
    n = 24
    idx = pd.date_range("2022-01-31", periods=n, freq="ME")
    prices = pd.DataFrame(
        {t: [100.0 + i for i in range(n)] for t in tickers},
        index=idx,
    )
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(date(2022, 1, 31), date(2023, 12, 31)),
        tickers=tickers,
        source_frequencies=source_frequencies,
    )


def make_model(
    trading_frequency: str = "ME",
    lbp_units: list[str] | None = None,
) -> Model:
    units = lbp_units or ["M"]
    return Model(
        name="compat_test",
        description="",
        strategy="XDM",
        trading_frequency=trading_frequency,
        taa_config=TaaConfig(default_lbp=LbpConfig(lengths=[12], units=units, weights=[100])),
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="CASH", source="PV")],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
    )


# ---------------------------------------------------------------------------
# All-daily sources: no restrictions apply
# ---------------------------------------------------------------------------

class TestAllDailyCompatibility:

    def test_daily_sources_monthly_trading_passes(self):
        """All-daily sources with monthly trading — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D", "BIL": "D"})
        model = make_model(trading_frequency="ME")
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_daily_sources_weekly_trading_passes(self):
        """All-daily sources with weekly trading — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D"})
        model = make_model(trading_frequency="W-FRI")
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_daily_sources_daily_lbp_unit_passes(self):
        """All-daily sources with a daily lookback unit — valid."""
        prices = make_price_data({"SPY": "D", "IEF": "D"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_empty_source_frequencies_passes(self):
        """No tickers at all — trivially compatible."""
        prices = make_price_data({})
        model = make_model()
        Orchestrator.validate_frequency_compatibility(prices, model)


# ---------------------------------------------------------------------------
# Monthly source present: restricted mode
# ---------------------------------------------------------------------------

class TestMonthlySourceRestrictions:

    def test_monthly_source_monthly_trading_passes(self):
        """Monthly source with monthly trading frequency and monthly LBP — valid."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["M"])
        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_weekly_trading_raises(self):
        """Monthly source with weekly trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_daily_trading_raises(self):
        """Monthly source with daily trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="D")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_business_daily_trading_raises(self):
        """Monthly source with business-daily trading frequency — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="B")
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_daily_lbp_unit_raises(self):
        """Monthly source with a daily LBP lookback unit — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_monthly_source_weekly_lbp_unit_raises(self):
        """Monthly source with a weekly LBP lookback unit — must raise."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["W"])
        with pytest.raises(FrequencyCompatibilityError, match="monthly"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_error_names_offending_tickers(self):
        """The error message must identify which tickers are monthly-sourced."""
        prices = make_price_data({"SPY": "D", "CASH": "ME", "TBILLS": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        msg = str(exc_info.value)
        assert "CASH" in msg
        assert "TBILLS" in msg

    def test_error_names_offending_trading_frequency(self):
        """The error message must identify the incompatible trading frequency."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="W-FRI")
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        assert "W-FRI" in str(exc_info.value)

    def test_error_names_offending_lbp_units(self):
        """The error message must identify the incompatible LBP unit(s)."""
        prices = make_price_data({"SPY": "D", "CASH": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["D"])
        with pytest.raises(FrequencyCompatibilityError) as exc_info:
            Orchestrator.validate_frequency_compatibility(prices, model)
        assert "D" in str(exc_info.value)

    def test_all_monthly_sources_pass_with_monthly_config(self):
        """All tickers monthly-sourced with a monthly model — should pass."""
        prices = make_price_data({"SPY": "ME", "CASH": "ME", "BONDS": "ME"})
        model = make_model(trading_frequency="ME", lbp_units=["M"])
        Orchestrator.validate_frequency_compatibility(prices, model)


# ---------------------------------------------------------------------------
# validate_frequency_compatibility is called by Orchestrator.run()
# ---------------------------------------------------------------------------

class TestOrchestratorCallsValidation:

    def test_validation_called_after_fetch(self):
        """
        Orchestrator.run() must call validate_frequency_compatibility
        after market_data.fetch() and before any downstream layer.
        """
        with patch.object(Orchestrator, "validate_frequency_compatibility") as mock_validate, \
             patch("tassall.orchestrator.MarketData") as mock_md_class, \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):

            mock_store = mock_store_class.return_value
            mock_model = make_model()
            mock_store.load.return_value = mock_model

            mock_md = mock_md_class.return_value
            mock_prices = make_price_data({"SPY": "D"})
            mock_md.fetch.return_value = mock_prices

            orch = Orchestrator()
            orch.run(["TEST"])

            mock_validate.assert_called_once_with(mock_prices, mock_model)

    def test_validation_error_isolates_model(self):
        """
        A FrequencyCompatibilityError must be caught per-model and must not
        abort the batch run. The second model must still be attempted.
        """
        with patch.object(
                Orchestrator,
                "validate_frequency_compatibility",
                side_effect=FrequencyCompatibilityError("test error")
             ), \
             patch("tassall.orchestrator.MarketData") as mock_md_class, \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):

            mock_store = mock_store_class.return_value
            mock_store.load.side_effect = [make_model(), make_model()]

            mock_md = mock_md_class.return_value
            mock_md.fetch.return_value = make_price_data({"SPY": "D"})

            orch = Orchestrator()
            orch.run(["MODEL_A", "MODEL_B"])

            # Both models must have been attempted despite the first failing validation
            assert mock_store.load.call_count == 2


# ---------------------------------------------------------------------------
# RunSummaryRecord — strategy / data_source / display_name / batch summary
# ---------------------------------------------------------------------------

def _make_mock_metrics() -> MagicMock:
    """MagicMock MetricsResult with numeric values for every summary field."""
    m = MagicMock()
    m.cagr = 0.10
    m.annualised_volatility = 0.12
    m.best_year_return = 0.30
    m.worst_year_return = -0.18
    m.max_drawdown = -0.21
    m.sharpe = 0.68
    m.sortino = 1.02
    m.market_correlation = 0.74
    m.ulcer_index = 0.05
    m.ulcer_performance_index = 2.0
    return m


def _make_mock_result() -> MagicMock:
    result = MagicMock()
    result.portfolio_value.iloc.__getitem__ = MagicMock(return_value=15_000.0)
    return result


class TestSummaryRecordFields:

    def test_strategy_and_data_source_populated_from_model(self):
        model = make_model()   # strategy="XDM"; Model default source="YF"
        record = _build_summary_record(
            model, _make_mock_result(), _make_mock_metrics(),
            coverage_gaps=[], variant="",
        )
        assert record.strategy == "XDM"
        assert record.data_source == model.source
        assert record.model_name == model.name

    def test_display_name_overrides_model_name(self):
        model = make_model()
        record = _build_summary_record(
            model, _make_mock_result(), _make_mock_metrics(),
            coverage_gaps=[], variant="",
            display_name="compat_test (assets.ini)",
        )
        assert record.model_name == "compat_test (assets.ini)"

    def test_empty_display_name_falls_back_to_model_name(self):
        model = make_model()
        record = _build_summary_record(
            model, _make_mock_result(), _make_mock_metrics(),
            coverage_gaps=[], variant="", display_name="",
        )
        assert record.model_name == model.name

    def _run_failing_batch(self, tmp_path, **run_batch_kwargs):
        """Run a batch whose single model fails to load; return the records."""
        with patch("tassall.orchestrator.MarketData"), \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):
            mock_store_class.return_value.load.side_effect = ValueError("boom")
            orch = Orchestrator()
            return orch.run_batch(
                runs=[RunSpec(model_name="NOPE")],
                output_dir=tmp_path,
                **run_batch_kwargs,
            )

    def test_failed_run_has_empty_strategy_and_data_source(self, tmp_path):
        records = self._run_failing_batch(tmp_path)
        assert len(records) == 1
        assert records[0].failed is True
        assert records[0].strategy == ""
        assert records[0].data_source == ""

    def test_failed_run_uses_display_name_when_set(self, tmp_path):
        with patch("tassall.orchestrator.MarketData"), \
             patch("tassall.orchestrator.ModelStore") as mock_store_class, \
             patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()):
            mock_store_class.return_value.load.side_effect = ValueError("boom")
            orch = Orchestrator()
            records = orch.run_batch(
                runs=[RunSpec(model_name="NOPE", display_name="NOPE (a.ini)")],
                output_dir=tmp_path,
            )
        assert records[0].model_name == "NOPE (a.ini)"

    def test_summary_excel_writes_one_workbook_after_batch(self, tmp_path):
        self._run_failing_batch(tmp_path, summary_excel=True)
        summaries = list(tmp_path.glob("*_Summary.xlsx"))
        assert len(summaries) == 1
        assert summaries[0].name.startswith("batch_Results_")
        # No per-model detailed workbooks — generate_excel was not requested.
        assert list(tmp_path.glob("*.xlsx")) == summaries

    def test_no_summary_excel_by_default(self, tmp_path):
        self._run_failing_batch(tmp_path)
        assert list(tmp_path.glob("*.xlsx")) == []


# ---------------------------------------------------------------------------
# run_id / label construction — the resolved "file.ini:SECTION" lookup token
# must never leak into filenames, run_ids, or log labels (bugfix 2026-07-16)
# ---------------------------------------------------------------------------

_RUN_ID_RE = r"_Results_\d{8}T\d{6}$"


def _make_fake_result():
    """Minimal BacktestResult stand-in with real pandas objects, shaped for
    the B&H (no-signal) logging path in run_batch."""
    from types import SimpleNamespace
    idx = pd.date_range("2020-01-31", periods=3, freq="ME")
    pv = pd.Series([10_000.0, 10_100.0, 10_200.0], index=idx)
    allocations = SimpleNamespace(
        weights=pd.DataFrame({"VFINX": [1.0, 1.0, 1.0]}, index=idx),
        possession=pd.Series(["offensive"] * 3, index=idx),
        chosen_assets=pd.DataFrame(index=idx),
        signal_period=pd.Series(idx, index=idx),
    )
    return SimpleNamespace(
        indicator_data=SimpleNamespace(by_universe={}),
        signal_data=SimpleNamespace(by_universe={}),
        decision_data=SimpleNamespace(),
        allocations=allocations,
        portfolio_value=pv,
        period_returns=pv.pct_change().fillna(0.0),
    )


def _make_fake_prices():
    from types import SimpleNamespace
    idx = pd.date_range("2020-01-01", periods=60, freq="B")
    return SimpleNamespace(
        tickers=["VFINX"],
        date_range=(date(2020, 1, 1), date(2020, 3, 31)),
        prices=pd.DataFrame({"VFINX": range(60)}, index=idx),
        coverage_gaps=[],
    )


class TestRunIdFromHydratedModelName:
    """
    tassall vfinx --generate-excel regression: spec.model_name carries the
    resolved "configs/reference/assets.ini:VFINX" ModelStore lookup token —
    run_id and output filenames must come from the hydrated config.name.
    """

    _INI_BODY = (
        "[VFINX]\n"
        "strategy: ASSET\n"
        "description: test asset\n"
        "tickers: VFINX\n"
    )

    def _run_specs(self, tmp_path, specs):
        """Run specs through run_batch with a real ModelStore and a fully
        faked downstream pipeline. Returns (records, run_contexts)."""
        with patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()), \
             patch.object(Orchestrator, "validate_frequency_compatibility"):
            orch = Orchestrator()

            orch.market_data = MagicMock()
            orch.market_data.fetch.return_value = _make_fake_prices()

            fake_strategy = MagicMock()
            fake_strategy.run.side_effect = lambda **kw: _make_fake_result()
            orch._build_strategy = MagicMock(return_value=fake_strategy)

            orch.analytics_layer = MagicMock()
            orch.analytics_layer.compute.return_value = _make_mock_metrics()

            records = orch.run_batch(runs=specs, output_dir=tmp_path)
            run_contexts = [
                call.args[2] for call in orch.analytics_layer.compute.call_args_list
            ]
            return records, run_contexts

    def test_encoded_file_section_token_produces_clean_run_id(self, tmp_path):
        """The cli-encoded unambiguous form — the exact reproduction case."""
        import re
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        spec = RunSpec(model_name=f"{ini.as_posix()}:VFINX")

        records, run_contexts = self._run_specs(tmp_path, [spec])

        assert len(run_contexts) == 1
        run_id = run_contexts[0].run_id
        assert re.fullmatch(f"VFINX{_RUN_ID_RE}", run_id), run_id
        assert "/" not in run_id and "\\" not in run_id and ":" not in run_id
        assert records[0].model_name == "VFINX"

    def test_plain_name_produces_clean_run_id(self, tmp_path):
        import re
        (tmp_path / "assets.ini").write_text(self._INI_BODY)
        spec = RunSpec(model_name="VFINX")

        with patch("tassall.orchestrator.build_registry", return_value={}), \
             patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()), \
             patch.object(Orchestrator, "validate_frequency_compatibility"):
            orch = Orchestrator()
            orch.market_data = MagicMock()
            orch.market_data.fetch.return_value = _make_fake_prices()
            fake_strategy = MagicMock()
            fake_strategy.run.side_effect = lambda **kw: _make_fake_result()
            orch._build_strategy = MagicMock(return_value=fake_strategy)
            orch.analytics_layer = MagicMock()
            orch.analytics_layer.compute.return_value = _make_mock_metrics()
            records = orch.run_batch(runs=[spec], config_dir=tmp_path,
                                     output_dir=tmp_path)
            run_id = orch.analytics_layer.compute.call_args.args[2].run_id

        assert re.fullmatch(f"VFINX{_RUN_ID_RE}", run_id), run_id
        assert records[0].model_name == "VFINX"

    def test_ambiguous_matches_get_safe_run_ids_and_folded_model_column(self, tmp_path):
        """Two files, same section name — both runs must produce
        filesystem-safe run_ids, and the summary Model column must show
        the folded "NAME (file.ini)" form for both."""
        import re
        ini_a = tmp_path / "file_a.ini"
        ini_b = tmp_path / "file_b.ini"
        ini_a.write_text(self._INI_BODY)
        ini_b.write_text(self._INI_BODY)

        specs = [
            RunSpec(model_name=f"{ini_a.as_posix()}:VFINX",
                    display_name="VFINX (file_a.ini)"),
            RunSpec(model_name=f"{ini_b.as_posix()}:VFINX",
                    display_name="VFINX (file_b.ini)"),
        ]
        records, run_contexts = self._run_specs(tmp_path, specs)

        for rc in run_contexts:
            assert re.fullmatch(f"VFINX{_RUN_ID_RE}", rc.run_id), rc.run_id
        assert [r.model_name for r in records] == [
            "VFINX (file_a.ini)", "VFINX (file_b.ini)",
        ]