"""
tests/test_orchestrator.py

Unit tests for tassall.orchestrator.Orchestrator.

Specifically covers frequency compatibility validation —
the cross-layer check that runs post-fetch before indicators.

Most market data I/O is mocked. Spawn integration tests use only committed
CSV data and temporary caches; no test requires network access.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import pickle
import re
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import fields, replace
from datetime import date
from pathlib import Path
from unittest.mock import ANY, MagicMock, call, patch

import pandas as pd
import pytest

from tassall.contracts import (
    AssetLeadingShortfall,
    CoverageGap,
    LbpConfig,
    Model,
    OrchestratorConfig,
    PortfolioConfig,
    PriceData,
    RunSpec,
    RunSummaryRecord,
    TaaConfig,
    TickerConfig,
    VerifyBaseline,
)
from tassall.market_data import BatchInfrastructureError
from tassall.market_data.cache import CacheUtil
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData
from tassall.model_store.model_store import ModelError
from tassall.orchestrator import (
    BIG_SWEEP_THRESHOLD,
    FrequencyCompatibilityError,
    Orchestrator,
    _apply_overrides,
    _BatchProgress,
    _build_failure_record,
    _build_summary_record,
    _collect_debug_sheets,
    _dump_debug_excel,
    _init_worker,
    _open_file,
    _print_summary_block,
    _print_verify_block,
    _render_progress,
    _resolve_chunksize,
    _run_spec_in_worker,
    compare_baseline,
    parse_verify_baseline,
)
from tests.conftest import make_daily_prices
from tests.fixtures import PARALLEL_TEST, TDM_TEST

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TEST_BARRIER = None
_TEST_PID_SET = None


class _CountingSourceSpy:
    """Worker-local source wrapper with Manager-backed call recording."""

    def __init__(self, delegate, call_log) -> None:
        self._delegate = delegate
        self._call_log = call_log
        self.source_frequency = delegate.source_frequency

    def fetch(self, ticker):
        self._call_log.append((ticker, os.getpid()))
        return self._delegate.fetch(ticker)

    def frequency_for(self, ticker):
        return self._delegate.frequency_for(ticker)


def _test_init_worker(
    worker_config,
    log_level,
    write_lock,
    refreshed_keys,
    barrier,
    call_log,
    pid_set,
):
    """Spawn-importable seam around the product worker initializer."""
    global _TEST_BARRIER, _TEST_PID_SET
    _init_worker(worker_config, log_level, write_lock, refreshed_keys)
    import tassall.orchestrator as orchestrator_module

    assert orchestrator_module._WORKER_ORCHESTRATOR is not None
    registry = orchestrator_module._WORKER_ORCHESTRATOR._registry
    registry["CSV"] = _CountingSourceSpy(registry["CSV"], call_log)
    _TEST_BARRIER = barrier
    _TEST_PID_SET = pid_set


def _test_run_spec_in_worker(task):
    """Force two worker tasks to meet before entering the contended fetch."""
    assert _TEST_BARRIER is not None
    assert _TEST_PID_SET is not None
    _TEST_PID_SET[os.getpid()] = True
    _TEST_BARRIER.wait(timeout=30)
    return _run_spec_in_worker(task)


def _kill_worker(task):
    """Spawn-importable worker-death hook for BrokenProcessPool translation."""
    os._exit(7)


def _raise_batch_infrastructure(task):
    """Spawn-importable infrastructure-failure hook for parent translation."""
    raise BatchInfrastructureError("synthetic manager failure")


def _records_equal(left: RunSummaryRecord, right: RunSummaryRecord) -> bool:
    """Return field-wise equality while treating paired NaNs as equal."""
    for record_field in fields(RunSummaryRecord):
        left_value = getattr(left, record_field.name)
        right_value = getattr(right, record_field.name)
        if isinstance(left_value, float) and isinstance(right_value, float):
            if pd.isna(left_value) and pd.isna(right_value):
                continue
        if left_value != right_value:
            return False
    return True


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
        key="compat_test",
        description="",
        strategy="XDM",
        trading_frequency=trading_frequency,
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[12], units=units, weights=[100])
        ),
        offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
        defensive_tickers=[TickerConfig(ticker="CASH", source="PV")],
        risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
    )


def make_execution_gate_prices(
    model: Model,
    observations: dict[str, list[str]],
    terminal: dict[str, str | None],
) -> PriceData:
    """Build native-provenance surfaces for execution-cadence tests."""
    signal_dates = sorted(
        {
            pd.Timestamp(value)
            for values in observations.values()
            for value in values
            if pd.Timestamp(value) <= pd.Timestamp(model.end_date)
        }
    )
    signal_index = pd.DatetimeIndex(signal_dates)
    tickers = sorted(observations)
    prices = pd.DataFrame(100.0, index=signal_index, columns=tickers)
    native = {
        ticker: pd.Series(
            100.0,
            index=pd.DatetimeIndex([pd.Timestamp(value) for value in values]),
        )
        for ticker, values in observations.items()
    }
    return PriceData(
        prices=prices,
        returns=prices.pct_change(),
        availability=prices.notna(),
        date_range=(signal_index.min().date(), signal_index.max().date()),
        tickers=tickers,
        source_frequencies={ticker: "D" for ticker in tickers},
        execution_prices=pd.DataFrame(100.0, index=signal_index, columns=tickers),
        native_observations=native,
        terminal_observations={
            ticker: pd.Timestamp(value) if value is not None else None
            for ticker, value in terminal.items()
        },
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


class TestMonthlyInflationExclusion:
    @pytest.mark.parametrize("frequency", ["D", "W-FRI"])
    def test_monthly_inflation_does_not_restrict_submonthly_model(self, frequency):
        prices = make_price_data({"SPY": "D", "CPIAUCSL": "ME"})
        model = make_model(trading_frequency=frequency, lbp_units=["D"])
        Orchestrator.validate_frequency_compatibility(prices, model)


class TestExecutionCadenceCompatibility:
    @staticmethod
    def _model(
        *, start_date: date = date(2024, 1, 1), end_date: date = date(2024, 1, 31)
    ) -> Model:
        return replace(
            make_model(),
            start_date=start_date,
            end_date=end_date,
            trade_execution="next_close",
        )

    @staticmethod
    def _prices(
        model: Model,
        *,
        spy_pre: list[str] | None = None,
        spy_tail: str | None = "2024-02-01",
    ) -> PriceData:
        spy_pre = spy_pre or ["2024-01-29", "2024-01-30", "2024-01-31"]
        cash_pre = ["2024-01-29", "2024-01-30", "2024-01-31"]
        observations = {
            "SPY": [*spy_pre, *([spy_tail] if spy_tail is not None else [])],
            "CASH": [*cash_pre, "2024-02-01"],
        }
        return make_execution_gate_prices(
            model,
            observations=observations,
            terminal={"SPY": spy_tail, "CASH": "2024-02-01"},
        )

    def test_daily_tail_passes(self):
        model = self._model()
        Orchestrator.validate_frequency_compatibility(self._prices(model), model)

    @pytest.mark.parametrize(
        ("tail_date", "should_raise"),
        [("2024-02-10", False), ("2024-02-11", True)],
    )
    def test_max_gap_boundary_is_strictly_greater_than_ten(
        self, tail_date, should_raise
    ):
        model = self._model()
        prices = self._prices(model, spy_tail=tail_date)

        if should_raise:
            with pytest.raises(
                FrequencyCompatibilityError,
                match="11 days after its last pre-end close",
            ):
                Orchestrator.validate_frequency_compatibility(prices, model)
        else:
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_beyond_horizon_first_observation_fails_from_full_history_proof(self):
        model = self._model()
        prices = self._prices(model, spy_tail="2024-02-11")
        assert prices.execution_prices is not None
        prices.execution_prices = prices.execution_prices.loc[:"2024-02-10"]

        with pytest.raises(
            FrequencyCompatibilityError, match="post-end native observation"
        ):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_genuine_data_end_passes(self):
        model = self._model()
        prices = self._prices(model, spy_tail=None)

        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_genuine_data_end_does_not_waive_pre_end_minimum(self):
        model = self._model()
        prices = self._prices(model, spy_pre=["2024-01-31"], spy_tail=None)

        with pytest.raises(FrequencyCompatibilityError, match="at least 2"):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_pre_end_gap_over_ten_days_fails(self):
        model = self._model()
        prices = self._prices(
            model,
            spy_pre=["2023-12-31", "2024-01-31"],
        )

        with pytest.raises(
            FrequencyCompatibilityError,
            match="31-day gap in its native data from 2023-12-31 to 2024-01-31",
        ):
            Orchestrator.validate_frequency_compatibility(prices, model)

    def test_leading_inception_gap_is_exempt(self):
        model = self._model()
        prices = self._prices(model, spy_pre=["2024-01-30", "2024-01-31"])

        Orchestrator.validate_frequency_compatibility(prices, model)

    def test_spliced_monthly_era_fails_but_daily_era_passes(self):
        old_model = self._model(
            start_date=date(2023, 10, 1), end_date=date(2024, 2, 29)
        )
        monthly = ["2023-09-30", "2023-10-31", "2023-11-30", "2023-12-31"]
        daily = [
            str(value.date())
            for value in pd.date_range("2024-01-29", "2024-03-01", freq="B")
        ]
        observations = {"SPY": [*monthly, *daily], "CASH": [*monthly, *daily]}
        old_prices = make_execution_gate_prices(
            old_model,
            observations,
            terminal={"SPY": "2024-03-01", "CASH": "2024-03-01"},
        )

        with pytest.raises(FrequencyCompatibilityError, match="gap in its native data"):
            Orchestrator.validate_frequency_compatibility(old_prices, old_model)

        daily_model = self._model(
            start_date=date(2024, 2, 1), end_date=date(2024, 2, 29)
        )
        Orchestrator.validate_frequency_compatibility(old_prices, daily_model)

    def test_signal_close_never_triggers_execution_gate(self):
        model = replace(self._model(), trade_execution="signal_close")
        prices = self._prices(model, spy_pre=["2024-01-31"], spy_tail="2024-02-11")

        Orchestrator.validate_frequency_compatibility(prices, model)


class TestMonthlySourceRestrictions:
    def test_monthly_inflation_symbol_used_by_execution_still_raises(self):
        prices = make_price_data({"SPY": "D", "CPIAUCSL": "ME"})
        model = replace(
            make_model(trading_frequency="D"),
            tickers=[TickerConfig(ticker="CPIAUCSL", source="FRED")],
        )
        with pytest.raises(FrequencyCompatibilityError, match="CPIAUCSL"):
            Orchestrator.validate_frequency_compatibility(prices, model)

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

    def test_monthly_source_bh_model_without_taa_config_passes(self):
        """Buy-and-hold models have taa_config=None — the LBP-units check
        must be skipped, not crash, for monthly sources at ME trading."""
        import dataclasses

        prices = make_price_data({"CASH": "ME"})
        model = dataclasses.replace(
            make_model(trading_frequency="ME"),
            strategy="ASSET",
            taa_config=None,
        )
        Orchestrator.validate_frequency_compatibility(prices, model)


# ---------------------------------------------------------------------------
# validate_frequency_compatibility is called by Orchestrator.run()
# ---------------------------------------------------------------------------


class TestOrchestratorCallsValidation:
    def test_data_root_is_forwarded_to_registry(self, tmp_path):
        data_dir = tmp_path / "custom"
        with (
            patch("tassall.orchestrator.ModelStore"),
            patch("tassall.orchestrator.build_registry", return_value={}) as build,
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            Orchestrator(data_dir=data_dir)

        build.assert_called_once_with(data_dir=data_dir)

    def test_configured_model_root_is_forwarded_to_store(self, tmp_path):
        config_dir = tmp_path / "models"
        with (
            patch("tassall.orchestrator.ModelStore") as store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            Orchestrator(config_dir=config_dir)

        store_class.assert_called_once_with(
            config_dir=config_dir,
            today=ANY,
        )

    def test_cache_max_age_is_forwarded_to_fetcher(self, tmp_path):
        with (
            patch("tassall.orchestrator.ModelStore"),
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch(
                "tassall.orchestrator.build_fetcher", return_value=MagicMock()
            ) as build,
        ):
            Orchestrator(cache_dir=tmp_path, max_cache_age_hours=37)

        build.assert_called_once_with(
            registry={},
            cache_dir=tmp_path,
            force_refresh=False,
            max_cache_age_hours=37,
        )

    def test_validation_called_after_fetch(self):
        """
        Orchestrator.run() must call validate_frequency_compatibility
        after market_data.fetch() and before any downstream layer.
        """
        with (
            patch.object(
                Orchestrator, "validate_frequency_compatibility"
            ) as mock_validate,
            patch("tassall.orchestrator.MarketData") as mock_md_class,
            patch("tassall.orchestrator.ModelStore") as mock_store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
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
        with (
            patch.object(
                Orchestrator,
                "validate_frequency_compatibility",
                side_effect=FrequencyCompatibilityError("test error"),
            ),
            patch("tassall.orchestrator.MarketData") as mock_md_class,
            patch("tassall.orchestrator.ModelStore") as mock_store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            mock_store = mock_store_class.return_value
            mock_store.load.side_effect = [make_model(), make_model()]

            mock_md = mock_md_class.return_value
            mock_md.fetch.return_value = make_price_data({"SPY": "D"})

            orch = Orchestrator()
            orch.run(["MODEL_A", "MODEL_B"])

            # Both models must have been attempted despite the first failing validation
            assert mock_store.load.call_count == 2


# ---------------------------------------------------------------------------
# _apply_overrides — the --set / --sweep application path
# ---------------------------------------------------------------------------


class TestApplyOverrides:
    def _store(
        self,
        registry_tails: dict[str, str] | None = None,
        *,
        today: date | None = None,
    ):
        """Real ModelStore with a deterministic (mocked) backfill registry."""
        from tassall.model_store.model_store import ModelStore

        tails = registry_tails or {}
        store = ModelStore(today=today)
        store._backfill_registry.lookup = MagicMock(
            side_effect=lambda t: tails.get(t.upper())
        )
        return store

    def test_unknown_field_raises(self):
        model = make_model()
        with pytest.raises(ValueError, match="Unknown Model field"):
            _apply_overrides(model, {"bogus_field": 1}, self._store())

    def test_open_run_override_is_rejected_as_derived(self):
        with pytest.raises(ValueError, match="open_run.*cannot be overridden"):
            _apply_overrides(
                make_model(),
                {"open_run": True},
                self._store(today=date(2026, 8, 20)),
            )

    def test_title_override_is_unknown(self):
        with pytest.raises(
            ValueError,
            match=r"Unknown Model field\(s\) in sweep overrides: \['title'\]",
        ):
            _apply_overrides(make_model(), {"title": "different"}, self._store())

    def test_family_override_is_rejected_as_annotation(self):
        with pytest.raises(ValueError, match="display annotation"):
            _apply_overrides(make_model(), {"family": "Other"}, self._store())

    @pytest.mark.parametrize(
        ("field", "reason"),
        [("key", "the model's identity"), ("name", "display annotation")],
    )
    def test_identity_and_label_overrides_are_rejected(self, field, reason):
        with pytest.raises(
            ValueError,
            match=f"Model field '{field}' is {reason}",
        ):
            _apply_overrides(make_model(), {field: "=GEM"}, self._store())

    @pytest.mark.parametrize(
        "overrides",
        [
            {"end_date": date(2026, 12, 31)},
            {
                "end_date": date(2026, 12, 31),
                "possession_mode": "ABSOLUTE",
            },
            {
                "end_date": date(2026, 12, 31),
                "lbp_weights": "EQ",
            },
        ],
    )
    def test_every_override_path_finalizes_open_run(self, overrides):
        result = _apply_overrides(
            make_model(),
            overrides,
            self._store(today=date(2026, 8, 20)),
        )

        assert result.end_date == date(2026, 12, 31)
        assert result.open_run is True

    def test_past_end_override_clears_loaded_open_run(self):
        model = replace(
            make_model(),
            end_date=date(2026, 8, 20),
            open_run=True,
        )

        result = _apply_overrides(
            model,
            {"end_date": date(2026, 7, 31)},
            self._store(today=date(2026, 8, 20)),
        )

        assert result.open_run is False

    def test_non_ticker_fields_pass_through(self):
        model = make_model()
        result = _apply_overrides(
            model,
            {
                "start_date": date(2000, 1, 1),
                "end_date": date(2020, 12, 31),
                "start_balance": 50_000.0,
                "num_assets": 2,
            },
            self._store(),
        )
        assert result.start_date == date(2000, 1, 1)
        assert result.end_date == date(2020, 12, 31)
        assert result.start_balance == 50_000.0
        assert result.num_assets == 2
        assert model.start_balance != 50_000.0  # original untouched

    def test_defensive_cardinality_override_lands_on_final_model(self):
        result = _apply_overrides(
            make_model(),
            {"num_defensive_assets": 2},
            self._store(),
        )

        assert result.num_defensive_assets == 2

    @pytest.mark.parametrize("field_name", ["num_assets", "num_defensive_assets"])
    def test_non_positive_cardinality_override_is_rejected(self, field_name):
        with pytest.raises(ModelError, match=field_name):
            _apply_overrides(make_model(), {field_name: 0}, self._store())

    def test_trade_execution_override_accepts_enum(self):
        result = _apply_overrides(
            make_model(), {"trade_execution": "next_close"}, self._store()
        )

        assert result.trade_execution == "next_close"

    def test_trade_execution_override_rejects_illegal_value(self):
        with pytest.raises(ModelError, match="trade_execution"):
            _apply_overrides(
                make_model(), {"trade_execution": "someday"}, self._store()
            )

    def test_trade_execution_override_rejects_non_string_value(self):
        with pytest.raises(ModelError, match="must be a string"):
            _apply_overrides(
                make_model(), {"trade_execution": ["next_close"]}, self._store()
            )

    def test_portfolio_next_close_override_is_rejected(self):
        model = replace(
            make_model(),
            strategy="PORTFOLIO",
            portfolio_config=PortfolioConfig(weights=[100]),
        )

        with pytest.raises(ModelError, match="PORTFOLIO"):
            _apply_overrides(model, {"trade_execution": "next_close"}, self._store())

    def test_status_override_applied(self):
        model = make_model()
        result = _apply_overrides(model, {"status": "benchmark"}, self._store())
        assert result.status == "benchmark"

    def test_invalid_status_override_uses_model_store_validation(self):
        from tassall.model_store.model_store import ModelError

        model = make_model()
        with pytest.raises(ModelError) as exc_info:
            _apply_overrides(model, {"status": "garbage"}, self._store())
        message = str(exc_info.value)
        assert "status" in message
        assert "benchmark" in message
        assert "excluded" in message

    def test_ticker_list_override_resolved_with_model_source(self):
        model = make_model()  # Model default source "YF"
        result = _apply_overrides(
            model, {"offensive_tickers": ["EFA", "EEM"]}, self._store()
        )
        assert [tc.ticker for tc in result.offensive_tickers] == ["EFA", "EEM"]
        assert all(tc.source == model.source for tc in result.offensive_tickers)

    def test_offensive_ticker_override_uses_preloaded_source_override(self):
        model = replace(make_model(), source="PV")
        result = _apply_overrides(
            model,
            {"offensive_tickers": ["SPY", "EFA"]},
            self._store(),
        )

        assert [tc.ticker for tc in result.offensive_tickers] == ["SPY", "EFA"]
        assert all(tc.source == "PV" for tc in result.offensive_tickers)

    def test_traded_ticker_list_override_resolved_with_model_source(self):
        model = replace(make_model(), source="PV")
        result = _apply_overrides(
            model,
            {"tickers": ["SPY", "EFA"]},
            self._store(),
        )

        assert [tc.ticker for tc in result.tickers] == ["SPY", "EFA"]
        assert all(tc.source == "PV" for tc in result.tickers)

    def test_single_ticker_override_resolved(self):
        model = make_model()
        result = _apply_overrides(model, {"benchmark_ticker": "AGG"}, self._store())
        assert result.benchmark_ticker.ticker == "AGG"
        assert result.benchmark_ticker.source == model.source

    def test_inflation_ticker_override_resolved(self):
        from tassall.presentation.cli import _parse_set_arg

        model = make_model()
        key, value = _parse_set_arg("inflation_ticker=CSV|CPI")
        result = _apply_overrides(
            model,
            {key: value},
            self._store(),
        )
        assert result.inflation_ticker == TickerConfig(ticker="CPI", source="CSV")

    def test_ticker_override_consults_backfill_registry(self):
        """Documented behavior: overrides resolve via ModelStore's full token
        grammar, so a registered backfill chain attaches to the override."""
        model = make_model()
        store = self._store(registry_tails={"SPY": "VFINX"})
        result = _apply_overrides(model, {"benchmark_ticker": "SPY"}, store)
        assert result.benchmark_ticker.ticker == "SPY"
        assert result.benchmark_ticker.backfill is not None
        assert result.benchmark_ticker.backfill.ticker == "VFINX"

    def test_risk_free_override_resolves_source_conditionally(self):
        model = make_model()

        result = _apply_overrides(
            model,
            {"risk_free_ticker": "RISKFREE"},
            self._store(registry_tails={"BIL": "FRED|DTB3>LZP|BIL"}),
        )

        # The committed YF mapping is bare BIL (#268 lifted the #70-era
        # suppression): the per-source map resolves, and the registry-supplied
        # chain attaches like any other bare ticker's.
        assert result.risk_free_ticker.source == "YF"
        assert result.risk_free_ticker.ticker == "BIL"
        backfill = result.risk_free_ticker.backfill
        assert backfill is not None
        assert (backfill.source, backfill.ticker) == ("FRED", "DTB3")
        assert backfill.backfill is not None
        assert (backfill.backfill.source, backfill.backfill.ticker) == ("LZP", "BIL")

    def test_single_length_lbp_override(self):
        model = replace(make_model(), warmup_days=403)
        result = _apply_overrides(
            model,
            {"lbp_lengths": [6]},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [6]
        assert result.taa_config.default_lbp.units == ["M"]
        assert result.taa_config.default_lbp.weights == [100]
        assert result.warmup_days == 217
        assert model.taa_config is not None
        assert model.taa_config.default_lbp is not None
        assert model.taa_config.default_lbp.lengths == [12]

    def test_lbp_count_mismatch_raises(self):
        from tassall.model_store.model_store import ModelError

        with pytest.raises(ModelError, match="same number of entries"):
            _apply_overrides(
                make_model(),
                {"lbp_lengths": [3, 6, 12]},
                self._store(),
            )

    def test_lbp_weight_sum_raises(self):
        from tassall.model_store.model_store import ModelError

        with pytest.raises(ModelError, match="sum to 100"):
            _apply_overrides(
                make_model(),
                {"lbp_weights": [50]},
                self._store(),
            )

    def test_matching_lbp_trio_applies(self):
        result = _apply_overrides(
            make_model(),
            {
                "lbp_lengths": [3, 6, 12],
                "lbp_units": ["M", "M", "M"],
                "lbp_weights": [50, 30, 20],
            },
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [3, 6, 12]
        assert result.taa_config.default_lbp.units == ["M", "M", "M"]
        assert result.taa_config.default_lbp.weights == [50, 30, 20]

    def test_default_lbp_equal_symbol_resolves_at_apply_time(self):
        baseline = LbpConfig(
            lengths=[1, 3, 6, 12],
            units=["M", "M", "M", "M"],
            weights=[40, 30, 20, 10],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(model, {"lbp_weights": "EQ"}, self._store())

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weights == [25, 25, 25, 25]

    def test_default_lbp_kw_symbol_resolves_at_apply_time(self):
        baseline = LbpConfig(
            lengths=[1, 3, 6, 12],
            units=["M", "M", "M", "M"],
            weights=[40, 30, 20, 10],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(model, {"lbp_weights": "KW"}, self._store())

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weights == [63, 21, 11, 5]

    @pytest.mark.parametrize(
        ("symbol", "expected"),
        [
            ("FL", [36, 48, 16]),
            ("UC", [40, 20, 40]),
        ],
    )
    def test_bell_symbol_resolves_at_apply_time(self, symbol, expected):
        baseline = LbpConfig(
            lengths=[1, 3, 6],
            units=["M", "M", "M"],
            weights=[50, 30, 20],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(
            model,
            {"lbp_weights": symbol},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weights == expected

    @pytest.mark.parametrize(
        ("symbol", "expected"),
        [
            ("-EX", [14, 29, 57]),
            ("-KW", [11, 22, 67]),
            ("-FL", [16, 48, 36]),
        ],
    )
    def test_reversed_default_lbp_symbol_resolves_at_apply_time(self, symbol, expected):
        baseline = LbpConfig(
            lengths=[1, 3, 6],
            units=["M", "M", "M"],
            weights=[50, 30, 20],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(
            model,
            {"lbp_weights": symbol},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weights == expected

    def test_weight_symbol_uses_effective_overridden_lengths(self):
        baseline = LbpConfig(
            lengths=[2, 4, 8],
            units=["M", "M", "M"],
            weights=[50, 30, 20],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(
            model,
            {"lbp_lengths": [1, 3, 6], "lbp_weights": "EQ"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [1, 3, 6]
        assert result.taa_config.default_lbp.weights == [33, 33, 34]

    def test_per_universe_weight_symbol_uses_fallback_lengths(self):
        baseline = LbpConfig(
            lengths=[1, 3, 6, 12],
            units=["M", "M", "M", "M"],
            weights=[40, 30, 20, 10],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(
            model,
            {"possession_lbp_weights": "KW"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weights == [63, 21, 11, 5]

    def test_possession_bc_symbol_uses_possession_lengths(self):
        baseline = LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
        )
        possession = LbpConfig(
            lengths=[1, 3, 6],
            units=["M", "M", "M"],
            weights=[50, 30, 20],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=baseline,
                possession_lbp=possession,
            ),
        )

        result = _apply_overrides(
            model,
            {"possession_lbp_weights": "BC"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weights == [25, 50, 25]

    def test_reversed_per_universe_symbol_uses_possession_lengths(self):
        baseline = LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
        )
        possession = LbpConfig(
            lengths=[1, 3, 6],
            units=["M", "M", "M"],
            weights=[50, 30, 20],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=baseline,
                possession_lbp=possession,
            ),
        )

        result = _apply_overrides(
            model,
            {"possession_lbp_weights": "-EX"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weights == [14, 29, 57]

    def test_reversed_weight_symbol_error_names_flat_alias(self):
        invalid = LbpConfig(lengths=[0], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=invalid),
        )

        with pytest.raises(ModelError) as exc_info:
            _apply_overrides(model, {"lbp_weights": "-KW"}, self._store())

        assert "'lbp_weights' symbol '-KW'" in str(exc_info.value)
        assert exc_info.value.__cause__ is not None

    def test_zero_weight_corner_passes_override_validation(self):
        baseline = LbpConfig(
            lengths=[3, 6],
            units=["M", "M"],
            weights=[50, 50],
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=baseline),
        )

        result = _apply_overrides(
            model,
            {"lbp_weights": [0, 100]},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weights == [0, 100]

    @pytest.mark.parametrize(
        ("key", "target_attr", "field_name", "value"),
        [
            ("lbp_lengths", "default_lbp", "lengths", [6, 18]),
            ("lbp_units", "default_lbp", "units", ["D", "D"]),
            ("lbp_weights", "default_lbp", "weights", [70, 30]),
            (
                "possession_lbp_lengths",
                "possession_lbp",
                "lengths",
                [6, 18],
            ),
            ("possession_lbp_units", "possession_lbp", "units", ["D", "D"]),
            (
                "possession_lbp_weights",
                "possession_lbp",
                "weights",
                [70, 30],
            ),
            (
                "offensive_lbp_lengths",
                "offensive_lbp",
                "lengths",
                [6, 18],
            ),
            ("offensive_lbp_units", "offensive_lbp", "units", ["D", "D"]),
            (
                "offensive_lbp_weights",
                "offensive_lbp",
                "weights",
                [70, 30],
            ),
            (
                "defensive_lbp_lengths",
                "defensive_lbp",
                "lengths",
                [6, 18],
            ),
            ("defensive_lbp_units", "defensive_lbp", "units", ["D", "D"]),
            (
                "defensive_lbp_weights",
                "defensive_lbp",
                "weights",
                [70, 30],
            ),
        ],
    )
    def test_all_lbp_aliases_land_on_nested_field(
        self,
        key,
        target_attr,
        field_name,
        value,
    ):
        baseline = LbpConfig(
            lengths=[12, 24],
            units=["M", "M"],
            weights=[50, 50],
            weighting="RANK",
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=baseline,
                possession_lbp=baseline,
                offensive_lbp=baseline,
                defensive_lbp=baseline,
            ),
            warmup_days=775,
        )

        result = _apply_overrides(model, {key: value}, self._store())

        assert result.taa_config is not None
        target = getattr(result.taa_config, target_attr)
        assert target is not None
        assert getattr(target, field_name) == value

    @pytest.mark.parametrize(
        ("key", "target_attr"),
        [
            ("lbp_weighting", "default_lbp"),
            ("possession_lbp_weighting", "possession_lbp"),
            ("offensive_lbp_weighting", "offensive_lbp"),
            ("defensive_lbp_weighting", "defensive_lbp"),
        ],
    )
    def test_all_weighting_aliases_land_on_only_the_target(self, key, target_attr):
        perf = LbpConfig(lengths=[12], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=perf,
                possession_lbp=perf,
                offensive_lbp=perf,
                defensive_lbp=perf,
            ),
        )

        result = _apply_overrides(model, {key: "RANK"}, self._store())

        assert result.taa_config is not None
        for attr in (
            "default_lbp",
            "possession_lbp",
            "offensive_lbp",
            "defensive_lbp",
        ):
            target = getattr(result.taa_config, attr)
            assert target is not None
            assert target.weighting == ("RANK" if attr == target_attr else "PERF")

    @pytest.mark.parametrize("weighting", ["rank", " rank "])
    def test_lbp_weighting_override_is_normalized(self, weighting):
        result = _apply_overrides(
            make_model(),
            {"lbp_weighting": weighting},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weighting == "RANK"

    def test_invalid_lbp_weighting_lists_target_aliases(self):
        with pytest.raises(ModelError) as exc_info:
            _apply_overrides(
                make_model(),
                {"lbp_weighting": "FOO"},
                self._store(),
            )

        message = str(exc_info.value)
        assert "must be PERF or RANK" in message
        assert "lbp_weighting" in message
        assert "Override flags for this target" in message

    def test_invalid_per_universe_weighting_names_actual_alias(self):
        # The inner "must be PERF or RANK" clause must name the specific
        # per-universe alias, not the default 'lbp_weighting' (which would
        # contradict the appended per-universe flag list).
        with pytest.raises(ModelError) as exc_info:
            _apply_overrides(
                make_model(),
                {"possession_lbp_weighting": "FOO"},
                self._store(),
            )

        message = str(exc_info.value)
        assert "'possession_lbp_weighting' must be PERF or RANK" in message

    def test_unset_possession_weighting_seeds_from_default(self):
        result = _apply_overrides(
            make_model(),
            {"possession_lbp_weighting": "RANK"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weighting == "RANK"

    @pytest.mark.parametrize(
        "override",
        [
            {"lbp_weighting": "RANK"},
            {"possession_lbp_weighting": "RANK"},
        ],
    )
    def test_breadth_rejects_rank_possession_weighting_aliases(self, override):
        model = replace(
            make_model(),
            taa_config=replace(make_model().taa_config, possession_mode="BREADTH"),
        )

        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            _apply_overrides(model, override, self._store())

    def test_breadth_accepts_rank_offensive_weighting(self):
        model = replace(
            make_model(),
            taa_config=replace(make_model().taa_config, possession_mode="BREADTH"),
        )

        result = _apply_overrides(
            model,
            {"offensive_lbp_weighting": "RANK"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.offensive_lbp is not None
        assert result.taa_config.offensive_lbp.weighting == "RANK"

    def test_composed_breadth_and_rank_is_rejected(self):
        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            _apply_overrides(
                make_model(),
                {"lbp_weighting": "RANK", "possession_mode": "BREADTH"},
                self._store(),
            )

    def test_composed_absolute_and_rank_is_accepted(self):
        model = replace(
            make_model(),
            taa_config=replace(make_model().taa_config, possession_mode="BREADTH"),
        )

        result = _apply_overrides(
            model,
            {
                "possession_lbp_weighting": "RANK",
                "possession_mode": "ABSOLUTE",
            },
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_mode == "ABSOLUTE"
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weighting == "RANK"

    def test_breadth_explicit_perf_possession_ignores_rank_default(self):
        perf = LbpConfig(lengths=[12], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                possession_mode="BREADTH",
                default_lbp=perf,
                possession_lbp=perf,
            ),
        )

        result = _apply_overrides(
            model,
            {"lbp_weighting": "RANK"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.weighting == "RANK"
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.weighting == "PERF"

    def test_weighting_only_override_preserves_warmup(self):
        model = replace(make_model(), warmup_days=403)

        result = _apply_overrides(
            model,
            {"lbp_weighting": "RANK"},
            self._store(),
        )

        assert result.warmup_days == model.warmup_days

    @pytest.mark.parametrize(
        ("key", "target_attr"),
        [
            ("possession_lbp_lengths", "possession_lbp"),
            ("offensive_lbp_lengths", "offensive_lbp"),
            ("defensive_lbp_lengths", "defensive_lbp"),
        ],
    )
    def test_unset_universe_lbp_seeds_from_default(self, key, target_attr):
        default = LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
            weighting="RANK",
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=default),
            warmup_days=403,
        )

        result = _apply_overrides(model, {key: [6]}, self._store())

        assert result.taa_config is not None
        target = getattr(result.taa_config, target_attr)
        assert target is not None
        assert target.lengths == [6]
        assert target.units == ["M"]
        assert target.weights == [100]
        assert target.weighting == "RANK"
        other_attrs = {
            "possession_lbp",
            "offensive_lbp",
            "defensive_lbp",
        } - {target_attr}
        assert all(getattr(result.taa_config, attr) is None for attr in other_attrs)

    def test_unset_universe_seeds_from_effective_new_default(self):
        result = _apply_overrides(
            replace(make_model(), warmup_days=403),
            {
                "lbp_lengths": [6],
                "possession_lbp_weights": [100],
            },
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.lengths == [6]

    def test_prefixed_lbp_error_lists_target_aliases(self):
        from tassall.model_store.model_store import ModelError

        with pytest.raises(ModelError) as exc_info:
            _apply_overrides(
                make_model(),
                {"possession_lbp_lengths": [3, 6]},
                self._store(),
            )

        message = str(exc_info.value)
        assert "possession_lbp_lengths" in message
        assert "possession_lbp_units" in message
        assert "possession_lbp_weights" in message

    def test_unset_universe_without_default_raises(self):
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=None),
        )
        with pytest.raises(ValueError, match="no default LBP fallback"):
            _apply_overrides(
                model,
                {"possession_lbp_lengths": [6]},
                self._store(),
            )

    def test_non_taa_lbp_override_raises(self):
        model = replace(make_model(), strategy="ASSET", taa_config=None)
        with pytest.raises(ValueError, match="no TAA/LBP config"):
            _apply_overrides(model, {"lbp_lengths": [6]}, self._store())

    def test_missing_default_lbp_override_raises(self):
        universe_config = LbpConfig(lengths=[12], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=None,
                possession_lbp=universe_config,
                offensive_lbp=universe_config,
                defensive_lbp=universe_config,
            ),
        )
        with pytest.raises(ValueError, match="no default LBP config"):
            _apply_overrides(model, {"lbp_lengths": [6]}, self._store())

    @pytest.mark.parametrize(
        ("overrides", "expected_warmup"),
        [
            ({"lbp_lengths": [24]}, 775),
            ({"lbp_lengths": [6]}, 217),
        ],
    )
    def test_lbp_override_recomputes_warmup(self, overrides, expected_warmup):
        model = replace(make_model(), warmup_days=403)
        result = _apply_overrides(model, overrides, self._store())
        assert result.warmup_days == expected_warmup

    def test_per_universe_max_wins_warmup_recompute(self):
        long_config = LbpConfig(lengths=[24], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                default_lbp=LbpConfig(
                    lengths=[12],
                    units=["M"],
                    weights=[100],
                ),
                offensive_lbp=long_config,
            ),
            warmup_days=775,
        )

        result = _apply_overrides(
            model,
            {"lbp_lengths": [6]},
            self._store(),
        )

        assert result.warmup_days == 775

    @pytest.mark.parametrize(
        "overrides", [{"warmup_days": 20}, {"lbp_lengths": [6], "warmup_days": 20}]
    )
    def test_explicit_warmup_days_override_rejected(self, overrides):
        with pytest.raises(
            ValueError,
            match="Derived Model field 'warmup_days' cannot be overridden",
        ):
            _apply_overrides(make_model(), overrides, self._store())

    def test_unknown_lbp_unit_override_fails_during_recompute(self):
        with pytest.raises(ModelError, match=r"lbp_units must be one of.*'Q'"):
            _apply_overrides(
                make_model(),
                {"lbp_units": ["Q"]},
                self._store(),
            )

    def test_weekly_unit_model_rejects_monthly_frequency_override(self):
        with pytest.raises(ModelError, match=r"default LBP units.*require a weekly"):
            _apply_overrides(
                make_model(trading_frequency="W-FRI", lbp_units=["W"]),
                {"trading_frequency": "ME"},
                self._store(),
            )

    def test_monthly_model_rejects_weekly_unit_override(self):
        with pytest.raises(ModelError, match=r"default LBP units.*require a weekly"):
            _apply_overrides(
                make_model(),
                {"lbp_units": ["W"]},
                self._store(),
            )

    def test_weekly_model_accepts_weekly_unit_and_rederives_warmup(self):
        result = _apply_overrides(
            make_model(trading_frequency="W-THU"),
            {"lbp_units": ["W"]},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.units == ["W"]
        assert result.warmup_days == 104

    def test_combined_weekly_frequency_and_unit_override_is_accepted(self):
        result = _apply_overrides(
            make_model(),
            {"trading_frequency": "W-THU", "lbp_units": ["W"]},
            self._store(),
        )

        assert result.trading_frequency == "W-THU"
        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.units == ["W"]

    def test_scalar_taa_override_path_rechecks_weekly_frequency(self):
        with pytest.raises(ModelError, match=r"default LBP units.*require a weekly"):
            _apply_overrides(
                make_model(trading_frequency="W-FRI", lbp_units=["W"]),
                {"trading_frequency": "ME", "possession_mode": "BREADTH"},
                self._store(),
            )

    def test_bare_weekly_frequency_override_normalizes_to_friday(self):
        result = _apply_overrides(
            make_model(),
            {"trading_frequency": "W"},
            self._store(),
        )

        assert result.trading_frequency == "W-FRI"

    def test_empty_lbp_list_rejected_defensively(self):
        with pytest.raises(ValueError, match="empty list"):
            _apply_overrides(
                make_model(),
                {"lbp_lengths": []},
                self._store(),
            )

    def test_mixed_lbp_and_flat_override(self):
        result = _apply_overrides(
            make_model(),
            {"lbp_lengths": [6], "start_balance": 50_000.0},
            self._store(),
        )
        assert result.start_balance == 50_000.0
        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [6]

    def test_taa_threshold_scalar_applies_without_other_changes(self):
        model = make_model()
        result = _apply_overrides(
            model,
            {"possession_breadth_threshold": 2},
            self._store(),
        )

        assert result.taa_config is not None
        assert model.taa_config is not None
        assert result.taa_config.possession_breadth_threshold == 2
        assert result.taa_config.possession_mode == model.taa_config.possession_mode
        assert result.taa_config.default_lbp == model.taa_config.default_lbp

    def test_taa_threshold_stray_list_is_rejected(self):
        with pytest.raises(ValueError, match="scalar int"):
            _apply_overrides(
                make_model(),
                {"possession_breadth_threshold": [2]},
                self._store(),
            )

    def test_taa_threshold_floor_is_reused(self):
        with pytest.raises(ModelError, match="possession_breadth_threshold"):
            _apply_overrides(
                make_model(),
                {"possession_breadth_threshold": 0},
                self._store(),
            )

    @pytest.mark.parametrize("mode", ["breadth", " breadth "])
    def test_taa_mode_is_normalized(self, mode):
        result = _apply_overrides(
            make_model(),
            {"possession_mode": mode},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_mode == "BREADTH"

    def test_invalid_taa_mode_is_rejected(self):
        with pytest.raises(ModelError, match="possession_mode"):
            _apply_overrides(
                make_model(),
                {"possession_mode": "GARBAGE"},
                self._store(),
            )

    def test_breadth_rank_check_sees_materialized_possession_lbp(self):
        rank_default = LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
            weighting="RANK",
        )
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                possession_mode="ABSOLUTE",
                default_lbp=rank_default,
            ),
        )

        with pytest.raises(ModelError, match="BREADTH.*RANK"):
            _apply_overrides(
                model,
                {
                    "possession_mode": "BREADTH",
                    "possession_lbp_weights": "EQ",
                },
                self._store(),
            )

    def test_explicit_perf_possession_lbp_wins_over_rank_default(self):
        rank_default = LbpConfig(
            lengths=[12],
            units=["M"],
            weights=[100],
            weighting="RANK",
        )
        perf_possession = replace(rank_default, weighting="PERF")
        model = replace(
            make_model(),
            taa_config=TaaConfig(
                possession_mode="ABSOLUTE",
                default_lbp=rank_default,
                possession_lbp=perf_possession,
            ),
        )

        result = _apply_overrides(
            model,
            {"possession_mode": "BREADTH"},
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_mode == "BREADTH"
        assert result.taa_config.possession_lbp == perf_possession

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            ("possession_mode", "BREADTH"),
            ("possession_breadth_threshold", 2),
        ],
    )
    def test_non_taa_scalar_override_raises(self, key, value):
        model = replace(make_model(), strategy="ASSET", taa_config=None)
        with pytest.raises(ValueError, match="no TAA/LBP config"):
            _apply_overrides(model, {key: value}, self._store())

    def test_taa_scalar_and_lbp_override_compose(self):
        short_default = LbpConfig(lengths=[3], units=["M"], weights=[100])
        model = replace(
            make_model(),
            taa_config=TaaConfig(default_lbp=short_default),
            warmup_days=124,
        )
        result = _apply_overrides(
            model,
            {
                "possession_breadth_threshold": 2,
                "possession_lbp_lengths": [6],
            },
            self._store(),
        )

        assert result.taa_config is not None
        assert result.taa_config.possession_lbp is not None
        assert result.taa_config.possession_lbp.lengths == [6]
        assert result.taa_config.possession_breadth_threshold == 2
        assert result.warmup_days == 217

    def test_taa_scalar_only_preserves_warmup(self):
        model = replace(make_model(), warmup_days=37)
        result = _apply_overrides(
            model,
            {"possession_breadth_threshold": 2},
            self._store(),
        )

        assert result.warmup_days == 37

    @pytest.mark.parametrize(
        "nested_override",
        [
            {"possession_mode": "BREADTH"},
            {"lbp_lengths": [6]},
        ],
    )
    def test_direct_taa_config_conflicts_with_projection(self, nested_override):
        overrides = {"taa_config": make_model().taa_config, **nested_override}
        with pytest.raises(ValueError, match="direct taa_config override"):
            _apply_overrides(make_model(), overrides, self._store())

    def test_parse_set_to_apply_join(self):
        from tassall.presentation.cli import _parse_set_arg

        key, value = _parse_set_arg("lbp_lengths=6")
        result = _apply_overrides(
            make_model(),
            {key: value},
            self._store(),
        )
        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [6]

    def test_parse_taa_set_to_apply_join(self):
        from tassall.presentation.cli import _parse_set_arg

        key, value = _parse_set_arg("possession_breadth_threshold=2")
        result = _apply_overrides(
            make_model(),
            {key: value},
            self._store(),
        )
        assert result.taa_config is not None
        assert result.taa_config.possession_breadth_threshold == 2

    def test_expand_sweep_to_apply_join(self):
        from tassall.presentation.cli import _expand_sweeps

        spec = _expand_sweeps("TDM", ["lbp_lengths=[6-6]"])[0]
        result = _apply_overrides(
            make_model(),
            spec.overrides,
            self._store(),
        )
        assert result.taa_config is not None
        assert result.taa_config.default_lbp is not None
        assert result.taa_config.default_lbp.lengths == [6]

    def test_expand_taa_threshold_sweep_to_apply_join(self):
        from tassall.presentation.cli import _expand_sweeps

        specs = _expand_sweeps(
            "TDM",
            ["possession_breadth_threshold={1,2}"],
        )
        results = [
            _apply_overrides(make_model(), spec.overrides, self._store())
            for spec in specs
        ]

        assert [
            result.taa_config.possession_breadth_threshold
            for result in results
            if result.taa_config is not None
        ] == [1, 2]

    def test_expand_taa_mode_sweep_to_apply_join(self):
        from tassall.presentation.cli import _expand_sweeps

        specs = _expand_sweeps(
            "TDM",
            ["possession_mode={ABSOLUTE,BREADTH}"],
        )
        results = [
            _apply_overrides(make_model(), spec.overrides, self._store())
            for spec in specs
        ]

        assert [
            result.taa_config.possession_mode
            for result in results
            if result.taa_config is not None
        ] == ["ABSOLUTE", "BREADTH"]

    @pytest.mark.parametrize(
        ("pool", "successful_count"),
        [("{SPY VEU,SPY SPY VEU}", 1), ("EV(SPY YF|SPY)", 2)],
    )
    def test_repeated_ticker_fails_only_its_sweep_variant(
        self, tmp_path, pool, successful_count
    ):
        from tassall.presentation.cli import _expand_sweeps

        config_dir = Path("configs/test")
        assert TDM_TEST.period_loss_threshold is None
        specs = _expand_sweeps(TDM_TEST.key, [f"offensive_tickers={pool}"])
        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            orch = Orchestrator()
            successful = _make_summary_records()[0]
            orch._execute_loaded_run = MagicMock(
                side_effect=lambda spec, config, _label, variant, *_args: replace(
                    successful, model_name=config.key, variant=variant
                )
            )
            records = orch.run_batch(specs, config_dir=config_dir, output_dir=tmp_path)

        assert [record.failed for record in records] == [False] * successful_count + [
            True
        ]
        assert records[-1].error_msg == (
            "Model 'TDM-Test': a ticker may appear only once in a list - "
            "'offensive_tickers' repeats SPY"
        )
        assert orch._execute_loaded_run.call_count == successful_count

    def test_weighting_sweep_rank_failure_isolated_by_run_batch(self, tmp_path):
        from tassall.presentation.cli import _expand_sweeps

        ini = tmp_path / "breadth.ini"
        ini.write_text(
            "[BREADTH]\n"
            "description: breadth weighting sweep\n"
            "strategy: XDM\n"
            "indicators: LBP\n"
            "possession_mode: BREADTH\n"
            "offensive_tickers: SPY\n"
            "defensive_tickers: AGG\n"
            "lbp_lengths: 12\n"
            "lbp_units: M\n"
            "lbp_weights: 100\n",
            encoding="utf-8",
        )
        specs = _expand_sweeps(
            "BREADTH",
            ["lbp_weighting={PERF,RANK}"],
        )

        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            orch = Orchestrator()
            successful = _make_summary_records()[0]
            orch._execute_loaded_run = MagicMock(
                side_effect=lambda spec, config, _label, variant, *_args: replace(
                    successful,
                    model_name=config.key,
                    variant=variant,
                )
            )
            records = orch.run_batch(
                specs,
                config_dir=tmp_path,
                output_dir=tmp_path,
            )

        assert len(records) == 2
        assert records[0].failed is False
        assert records[0].variant == "lbp_weighting=PERF"
        assert records[1].failed is True
        assert records[1].variant == "lbp_weighting=RANK"
        assert "BREADTH" in records[1].error_msg
        assert "RANK" in records[1].error_msg
        assert orch._execute_loaded_run.call_count == 1


# ---------------------------------------------------------------------------
# _print_summary_block — end-of-batch console CSV
# ---------------------------------------------------------------------------


def _make_summary_records() -> list[RunSummaryRecord]:
    ok = RunSummaryRecord(
        model_name="TDM",
        variant="",
        start_date="1998-01-01",
        end_date="2026-02-28",
        start_balance=10_000.0,
        end_balance=155_759.0,
        cagr=0.1024,
        stdev=0.1246,
        best_year=0.2987,
        worst_year=-0.1827,
        max_drawdown=-0.2107,
        sharpe=0.68,
        sortino=1.02,
        market_corr=0.74,
        ulcer_index=0.0801,
        upi=1.2776,
        real_end_balance=75_000.0,
        real_cagr=0.0712,
        strategy="XDM",
        status="benchmark",
        data_source="YF",
        notes="Excel-only note",
    )
    bad = RunSummaryRecord(
        model_name="BROKEN",
        variant="",
        start_date="",
        end_date="",
        start_balance=0.0,
        end_balance=0.0,
        cagr=0.0,
        stdev=0.0,
        best_year=0.0,
        worst_year=0.0,
        max_drawdown=0.0,
        sharpe=0.0,
        sortino=0.0,
        market_corr=0.0,
        ulcer_index=0.0,
        upi=0.0,
        strategy="",
        status="excluded",
        data_source="",
        notes="failure note",
        failed=True,
        error_msg="boom",
    )
    return [ok, bad]


class TestPrintSummaryBlock:
    @pytest.mark.parametrize("level", [logging.WARNING, logging.INFO, logging.DEBUG])
    def test_printed_at_every_log_tier(self, level, caplog, capsys):
        with caplog.at_level(level):
            _print_summary_block(_make_summary_records())
        assert "=== Run Summary ===" in capsys.readouterr().out

    def test_header_and_rows(self, capsys):
        _print_summary_block(_make_summary_records())
        out = capsys.readouterr().out
        assert "=== Run Summary ===" in out
        assert out.count("\n") >= 4  # blank + banner + header + 2 rows

    def test_successful_row_format(self, capsys):
        _print_summary_block(_make_summary_records())
        out = capsys.readouterr().out
        assert (
            "TDM,XDM,benchmark,,1998-01-01,2026-02-28,10000,155759,"
            "0.1024,-0.2107,1.0200,1.2776,YF,0.1246,0.2987,-0.1827,"
            "0.6800,0.7400,0.0801,75000,0.0712" in out
        )

    def test_failed_row_shows_error_and_stops(self, capsys):
        _print_summary_block(_make_summary_records())
        out = capsys.readouterr().out
        assert "BROKEN,,excluded,,ERROR: boom" in out

    def test_status_is_between_strategy_and_variant_and_notes_are_omitted(self, capsys):
        _print_summary_block(_make_summary_records())
        out = capsys.readouterr().out
        assert "Model,Strategy,Status,Variant" in out
        assert "Ulcer Index,Real End Balance,Real CAGR" in out
        assert "Notes" not in out
        assert "Excel-only note" not in out
        assert "failure note" not in out

    def test_nonfinite_real_values_print_na(self, capsys):
        record = replace(
            _make_summary_records()[0],
            real_end_balance=float("nan"),
            real_cagr=float("nan"),
        )
        _print_summary_block([record])
        assert ",n/a,n/a" in capsys.readouterr().out

    def test_suppressed_at_big_sweep_threshold(self, capsys):
        ok = _make_summary_records()[0]
        records = [replace(ok, variant=str(i)) for i in range(BIG_SWEEP_THRESHOLD)]
        _print_summary_block(records)
        assert capsys.readouterr().out == ""

    def test_printed_just_below_big_sweep_threshold(self, capsys):
        ok = _make_summary_records()[0]
        records = [replace(ok, variant=str(i)) for i in range(BIG_SWEEP_THRESHOLD - 1)]
        _print_summary_block(records)
        assert "=== Run Summary ===" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# _BatchProgress — big-sweep rolling progress/ETA indicator (#189)
# ---------------------------------------------------------------------------


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class TestBatchProgress:
    def test_interactive_updates_in_place_without_newline(self, capsys):
        progress = _BatchProgress(100, interactive=True, clock=_FakeClock())
        ok = _make_summary_records()[0]
        progress.update(ok)
        progress.update(ok)
        out = capsys.readouterr().out
        assert "\n" not in out
        assert "\r[1/100] 1% - ~-- left" in out
        assert out.endswith("\r[2/100] 2% - ~-- left")

    def test_interactive_pads_shorter_line_to_overwrite_previous(self, capsys):
        clock = _FakeClock()
        progress = _BatchProgress(20, interactive=True, clock=clock)
        ok = _make_summary_records()[0]
        # 1 run per 5 sec: at 18 done the ETA is "~10 sec left"; at 19 done it
        # shrinks to "~5 sec left", one character shorter than the prior line.
        for i in range(1, 19):
            clock.now = i * 5.0
            progress.update(ok)
        capsys.readouterr()
        clock.now = 95.0
        progress.update(ok)
        assert capsys.readouterr().out == "\r[19/20] 95% - ~5 sec left "

    def test_error_breaks_line_and_counter_resumes(self, capsys):
        progress = _BatchProgress(100, interactive=True, clock=_FakeClock())
        ok, bad = _make_summary_records()
        progress.update(ok)
        progress.update(bad)
        out = capsys.readouterr().out
        assert "\nERROR [BROKEN]: boom\n" in out
        assert out.endswith("\r[2/100] 2% - ~-- left")

    def test_finish_terminates_active_line_once(self, capsys):
        progress = _BatchProgress(100, interactive=True, clock=_FakeClock())
        progress.update(_make_summary_records()[0])
        progress.finish()
        progress.finish()
        assert capsys.readouterr().out.count("\n") == 1

    def test_noninteractive_emits_periodic_lines_by_fraction(self, capsys):
        clock = _FakeClock()
        progress = _BatchProgress(1000, interactive=False, clock=clock)
        ok = _make_summary_records()[0]
        # 2 runs/sec (under the 30-sec throttle): the 5% mark (run 50) emits
        # the only line, ETA from the overall rate (950 left = ~8 min).
        for i in range(1, 51):
            clock.now = i * 0.5
            progress.update(ok)
        lines = [line for line in capsys.readouterr().out.splitlines() if line]
        assert lines == ["[50/1,000] 5% - ~8 min left"]

    def test_noninteractive_time_throttle_fires_between_fractions(self, capsys):
        clock = _FakeClock()
        progress = _BatchProgress(1000, interactive=False, clock=clock)
        ok = _make_summary_records()[0]
        clock.now = 1.0
        progress.update(ok)
        clock.now = 31.0
        progress.update(ok)
        lines = [line for line in capsys.readouterr().out.splitlines() if line]
        assert lines == ["[2/1,000] 0% - ~-- left"]

    def test_noninteractive_error_prints_immediately(self, capsys):
        progress = _BatchProgress(1000, interactive=False, clock=_FakeClock())
        progress.update(_make_summary_records()[1])
        out = capsys.readouterr().out
        assert out == "ERROR [BROKEN]: boom\n"

    def test_eta_warmup_then_seconds_then_done(self, capsys):
        clock = _FakeClock()
        progress = _BatchProgress(60, interactive=False, clock=clock)
        ok = _make_summary_records()[0]
        for i in range(1, 61):
            clock.now = float(i)
            progress.update(ok)
        lines = [line for line in capsys.readouterr().out.splitlines() if line]
        assert lines[0] == "[3/60] 5% - ~-- left"
        assert "[57/60] 95% - ~3 sec left" in lines
        assert lines[-1] == "[60/60] 100% - done"

    def test_eta_hours_format(self, capsys):
        clock = _FakeClock()
        progress = _BatchProgress(10_000, interactive=False, clock=clock)
        ok = _make_summary_records()[0]
        # 10 sec/run: the throttle emits at run 12 (elapsed 120 sec), where
        # 9,988 runs left at 10 sec/run is ~27.7 hr.
        for i in range(1, 13):
            clock.now = i * 10.0
            progress.update(ok)
        lines = [line for line in capsys.readouterr().out.splitlines() if line]
        assert lines[-1] == "[12/10,000] 0% - ~27.7 hr left"

    def test_default_interactive_follows_stdout_isatty(self, capsys):
        # capsys replaces stdout with a non-tty stream.
        assert _BatchProgress(100)._interactive is False


class TestRenderProgress:
    def test_without_progress_prints_per_run_line(self, capsys):
        _render_progress(None, 1, 100, _make_summary_records()[0])
        assert capsys.readouterr().out == "[  1/100] TDM\n"

    def test_with_progress_uses_rolling_indicator(self, capsys):
        progress = _BatchProgress(100, interactive=True, clock=_FakeClock())
        _render_progress(progress, 1, 100, _make_summary_records()[0])
        out = capsys.readouterr().out
        assert out.startswith("\r[1/100]")
        assert "TDM\n" not in out


class TestBigSweepBatch:
    """run_batch flips to big-sweep mode at BIG_SWEEP_THRESHOLD runs (#189)."""

    def _run(self, tmp_path, n_runs):
        orch = _make_batch_cache_test_orchestrator()
        orch.market_data = MagicMock()
        record = _make_summary_records()[0]

        def fake_run_one_spec(spec, *args, **kwargs):
            return replace(record, variant=spec.variant), []

        orch._run_one_spec = fake_run_one_spec
        runs = [RunSpec(model_name="TDM", variant=str(i)) for i in range(n_runs)]
        return orch.run_batch(runs, output_dir=tmp_path)

    def test_big_sweep_suppresses_per_run_lines_and_writes_summary(
        self, tmp_path, capsys
    ):
        records = self._run(tmp_path, BIG_SWEEP_THRESHOLD)
        out = capsys.readouterr().out
        assert len(records) == BIG_SWEEP_THRESHOLD
        assert "] TDM [" not in out  # no per-run completion lines
        assert f"[{BIG_SWEEP_THRESHOLD}/{BIG_SWEEP_THRESHOLD}] 100% - done" in out
        assert "inline summary suppressed; see" in out
        assert list(tmp_path.glob("*_Summary.xlsx"))  # auto-enabled workbook

    def test_small_batch_keeps_per_run_lines_and_no_workbook(self, tmp_path, capsys):
        self._run(tmp_path, 3)
        out = capsys.readouterr().out
        assert "[1/3] TDM [0]" in out
        assert "inline summary suppressed" not in out
        assert not list(tmp_path.glob("*_Summary.xlsx"))


class TestVerifyBaseline:
    _BASELINE = "1998-01-01,2026-02-28,10000,155759,0.1024,-0.2107,1.0200,1.2776,YF"

    def test_parses_typed_values_and_whitespace(self):
        baseline = parse_verify_baseline(self._BASELINE.replace(",", ", "))

        assert baseline == VerifyBaseline(
            start_date=date(1998, 1, 1),
            end_date=date(2026, 2, 28),
            start_balance=10_000.0,
            end_balance=155_759.0,
            cagr=0.1024,
            max_drawdown=-0.2107,
            sortino=1.02,
            upi=1.2776,
            data_source="YF",
        )

    @pytest.mark.parametrize(
        "raw",
        [
            "1998-01-01,2026-02-28,10000,155759,0.1024,-0.2107,1.0200,YF",
            (
                "1998-01-01,2026-02-28,10000,155759,0.1024,-0.2107,"
                "1.0200,1.2776,YF,extra"
            ),
            (
                "TDM,XDM,benchmark,,1998-01-01,2026-02-28,10000,155759,"
                "0.1024,-0.2107,1.0200,1.2776,YF,0.1246,0.2987,-0.1827,"
                "0.6800,0.7400,0.0801,75000,0.0712"
            ),
        ],
    )
    def test_wrong_field_count_names_canonical_order(self, raw):
        with pytest.raises(ValueError) as exc_info:
            parse_verify_baseline(raw)

        assert "start, end, initial, final, CAGR, MaxDD, Sortino, UPI, source" in str(
            exc_info.value
        )

    @pytest.mark.parametrize("bad_date", ["1998/01/01", "*1998-01-01", "19980101"])
    def test_rejects_non_plain_iso_dates(self, bad_date):
        with pytest.raises(ValueError, match="plain ISO date"):
            parse_verify_baseline(self._BASELINE.replace("1998-01-01", bad_date))

    @pytest.mark.parametrize(
        ("index", "field"),
        [
            (2, "initial"),
            (3, "final"),
            (4, "CAGR"),
            (5, "MaxDD"),
            (6, "Sortino"),
            (7, "UPI"),
        ],
    )
    def test_rejects_non_numeric_fields(self, index, field):
        fields = self._BASELINE.split(",")
        fields[index] = "not-a-number"
        with pytest.raises(ValueError, match=field):
            parse_verify_baseline(",".join(fields))

    def test_noncanonical_numbers_normalize_to_matching_display(self):
        baseline = parse_verify_baseline(
            "1998-01-01,2026-02-28,1e4,155759.1,"
            "0.1024001,-0.2107001,1.0200001,1.2776001,YF"
        )

        assert compare_baseline(_make_summary_records()[0], baseline).passed

    def test_actual_emitted_slice_round_trips(self, capsys):
        record = _make_summary_records()[0]
        _print_summary_block([record])
        row = next(
            line
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("TDM,")
        )

        baseline = parse_verify_baseline(",".join(row.split(",")[4:13]))

        assert compare_baseline(record, baseline).passed


class TestCompareBaseline:
    def _baseline(self) -> VerifyBaseline:
        return parse_verify_baseline(TestVerifyBaseline._BASELINE)

    def test_one_dollar_final_difference_fails(self):
        baseline = replace(self._baseline(), end_balance=155_760.0)

        result = compare_baseline(_make_summary_records()[0], baseline)

        assert result.passed is False
        assert result.diffs == ["final: 155760 -> 155759"]

    def test_fourth_decimal_ratio_difference_fails(self):
        baseline = replace(self._baseline(), cagr=0.1025)

        result = compare_baseline(_make_summary_records()[0], baseline)

        assert result.diffs == ["CAGR: 0.1025 -> 0.1024"]

    def test_source_mismatch_is_a_diff(self):
        baseline = replace(self._baseline(), data_source="PV")

        result = compare_baseline(_make_summary_records()[0], baseline)

        assert result.diffs == ["source: PV -> YF"]

    @pytest.mark.parametrize(
        ("replacement", "expected"),
        [
            ({"start_date": "*1998-02-28"}, "start: 1998-01-01 -> *1998-02-28"),
            ({"end_date": "2026-01-31*"}, "end: 2026-02-28 -> 2026-01-31*"),
        ],
    )
    def test_decorated_date_fails_against_clean_pin(self, replacement, expected):
        record = replace(_make_summary_records()[0], **replacement)

        result = compare_baseline(record, self._baseline())

        assert result.diffs == [expected]

    def test_failed_record_surfaces_error_without_field_diffs(self):
        result = compare_baseline(_make_summary_records()[1], self._baseline())

        assert result.passed is False
        assert result.error_msg == "boom"
        assert result.diffs == []


class TestPrintVerifyBlock:
    def test_prints_results_diffs_errors_and_tally(self, capsys):
        baseline = parse_verify_baseline(TestVerifyBaseline._BASELINE)
        results = [
            compare_baseline(_make_summary_records()[0], baseline),
            compare_baseline(_make_summary_records()[1], baseline),
        ]

        _print_verify_block(results)

        out = capsys.readouterr().out
        assert "PASS,TDM" in out
        assert "FAIL,BROKEN - boom" in out
        assert "1 passed, 1 failed" in out

    def test_empty_results_prints_nothing_to_verify(self, capsys):
        _print_verify_block([])

        assert "nothing to verify" in capsys.readouterr().out


class TestRunVerify:
    def test_reuses_run_batch_and_compares_aligned_records(self, tmp_path):
        orchestrator = MagicMock()
        orchestrator.run_batch.return_value = [_make_summary_records()[0]]
        spec = RunSpec(
            model_name="TDM",
            overrides={
                "start_date": date(1998, 1, 1),
                "end_date": date(2026, 2, 28),
                "start_balance": 10_000.0,
            },
        )
        baseline = parse_verify_baseline(TestVerifyBaseline._BASELINE)

        results = Orchestrator.run_verify(
            orchestrator,
            [(spec, baseline)],
            config_dir=tmp_path,
            excel_results=True,
        )

        assert results[0].passed
        orchestrator.run_batch.assert_called_once_with(
            runs=[spec],
            config_dir=tmp_path,
            excel_dump=False,
            excel_results=True,
            excel_assets=False,
            excel_summary=False,
            output_dir=Path("output"),
            open_per_model=False,
            open_summary=False,
        )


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
    m.trade_count = 4
    m.annualized_turnover = 0.24
    m.real_end_balance = 12_500.0
    m.real_cagr = 0.075
    return m


def _make_mock_result(
    effective_start=None,
    effective_end=None,
    start_shortfall=False,
    end_shortfall=False,
) -> MagicMock:
    result = MagicMock()
    result.portfolio_value.iloc.__getitem__ = MagicMock(return_value=15_000.0)
    result.effective_start = effective_start
    result.effective_end = effective_end
    result.start_shortfall = start_shortfall
    result.end_shortfall = end_shortfall
    return result


class TestSummaryRecordFields:
    def test_activity_metrics_are_copied_from_analytics(self):
        record = _build_summary_record(
            make_model(),
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
        )
        assert record.trade_count == 4
        assert record.annualized_turnover == 0.24

    def test_strategy_and_data_source_populated_from_model(self):
        model = make_model()  # strategy="XDM"; Model default source="YF"
        record = _build_summary_record(
            model,
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
        )
        assert record.strategy == "XDM"
        assert record.data_source == model.source
        assert record.model_name == model.key

    def test_status_and_notes_populated_from_model(self):
        model = make_model()
        model.status = "excluded"
        model.notes = "Superseded by another model."
        record = _build_summary_record(
            model,
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
        )
        assert record.status == "excluded"
        assert record.notes == "Superseded by another model."

    def test_display_name_on_success_and_failure(self):
        model = make_model()
        summary_name = f"{model.key} (model.ini)"
        assert (
            _build_failure_record(None, summary_name, "", "error").name == summary_name
        )
        assert _build_failure_record(model, summary_name, "", "error").name == model.key
        model.name = "Label"
        assert _build_failure_record(model, summary_name, "", "error").name == "Label"
        record = _build_summary_record(
            model, _make_mock_result(), _make_mock_metrics(), variant=""
        )
        assert record.name == "Label"

    def test_display_family_on_success_and_failure(self):
        model = make_model()
        model.family = "Core"
        record = _build_summary_record(
            model, _make_mock_result(), _make_mock_metrics(), variant=""
        )
        assert record.family == "Core"
        assert _build_failure_record(model, model.key, "", "error").family == "Core"
        assert _build_failure_record(None, model.key, "", "error").family == ""

    def test_batch_display_family_override(self):
        (record,) = Orchestrator().run_batch(
            [RunSpec("SPY", overrides={"family": "Other"})]
        )
        assert record.failed
        assert record.error_msg == (
            "Model field 'family' is display annotation read from the INI "
            "'family' key and cannot be overridden; edit the INI instead."
        )

    def test_display_name_overrides_model_name(self):
        model = make_model()
        record = _build_summary_record(
            model,
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
            display_name="compat_test (assets.ini)",
        )
        assert record.model_name == "compat_test (assets.ini)"

    def test_empty_display_name_falls_back_to_model_name(self):
        model = make_model()
        record = _build_summary_record(
            model,
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
            display_name="",
        )
        assert record.model_name == model.key

    def test_no_shortfall_reports_config_dates_undecorated(self):
        model = make_model()
        record = _build_summary_record(
            model,
            _make_mock_result(),
            _make_mock_metrics(),
            variant="",
        )
        assert record.start_date == str(model.start_date)
        assert record.end_date == str(model.end_date)

    def test_start_shortfall_reports_decorated_effective_start(self):
        """Effective-window bugfix (2026-07-19): a start shortfall reports
        the EFFECTIVE date with a leading asterisk, not the config date."""
        model = make_model()
        result = _make_mock_result(
            effective_start=date(2006, 8, 31), start_shortfall=True
        )
        record = _build_summary_record(
            model,
            result,
            _make_mock_metrics(),
            variant="",
        )
        assert record.start_date == "*2006-08-31"
        assert record.end_date == str(model.end_date)

    def test_end_shortfall_reports_decorated_effective_end(self):
        model = make_model()
        result = _make_mock_result(effective_end=date(2026, 4, 30), end_shortfall=True)
        record = _build_summary_record(
            model,
            result,
            _make_mock_metrics(),
            variant="",
        )
        assert record.start_date == str(model.start_date)
        assert record.end_date == "2026-04-30*"

    def test_open_run_reports_undecorated_effective_end(self):
        model = replace(
            make_model(),
            end_date=date(2026, 12, 31),
            open_run=True,
        )
        result = _make_mock_result(effective_end=date(2026, 8, 31))

        record = _build_summary_record(
            model,
            result,
            _make_mock_metrics(),
            variant="",
        )

        assert record.end_date == "2026-08-31"

    def _run_failing_batch(
        self,
        tmp_path,
        timestamp_format="%Y%m%dT%H%M%S",
        **run_batch_kwargs,
    ):
        """Run a batch whose single model fails to load; return the records."""
        with (
            patch("tassall.orchestrator.MarketData"),
            patch("tassall.orchestrator.ModelStore") as mock_store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            mock_store_class.return_value.load.side_effect = ValueError("boom")
            orch = Orchestrator(timestamp_format=timestamp_format)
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

    def test_pre_hydration_failure_has_empty_status_and_notes(self, tmp_path):
        records = self._run_failing_batch(tmp_path)
        assert records[0].status == ""
        assert records[0].notes == ""

    def test_load_failure_has_unified_completion_heartbeat(self, tmp_path, capsys):
        self._run_failing_batch(tmp_path)
        out = capsys.readouterr().out
        assert "ERROR [NOPE]: boom" in out
        assert "[1/1] NOPE" in out
        assert out.index("[1/1] NOPE") < out.index("ERROR [NOPE]: boom")

    def test_quiet_failure_prints_one_liner_and_failed_summary_without_traceback(
        self,
        tmp_path,
        caplog,
        capsys,
    ):
        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            records = self._run_failing_batch(tmp_path)
        _print_summary_block(records)

        out = capsys.readouterr().out
        assert "ERROR [NOPE]: boom" in out
        assert "NOPE,,,,ERROR: boom" in out
        assert not any(record.exc_info for record in caplog.records)

    def test_failure_traceback_is_debug_only(self, tmp_path, caplog):
        with caplog.at_level(logging.DEBUG, logger="tassall.orchestrator"):
            self._run_failing_batch(tmp_path)

        failure = next(
            record
            for record in caplog.records
            if record.getMessage() == "[NOPE] failed"
        )
        assert failure.levelno == logging.DEBUG
        assert failure.exc_info is not None

    def test_post_hydration_failure_retains_status_and_notes(self, tmp_path):
        with (
            patch("tassall.orchestrator.MarketData"),
            patch("tassall.orchestrator.ModelStore") as mock_store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            model = make_model()
            model.status = "benchmark"
            model.notes = "Reference model"
            mock_store_class.return_value.load.return_value = model
            orch = Orchestrator()
            orch.market_data.fetch.side_effect = RuntimeError("fetch failed")
            records = orch.run_batch(
                runs=[RunSpec(model_name="MODEL")],
                output_dir=tmp_path,
            )

        assert records[0].failed is True
        assert records[0].status == "benchmark"
        assert records[0].notes == "Reference model"

    def test_failed_run_uses_display_name_when_set(self, tmp_path):
        with (
            patch("tassall.orchestrator.MarketData"),
            patch("tassall.orchestrator.ModelStore") as mock_store_class,
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
        ):
            mock_store_class.return_value.load.side_effect = ValueError("boom")
            orch = Orchestrator()
            records = orch.run_batch(
                runs=[RunSpec(model_name="NOPE", display_name="NOPE (a.ini)")],
                output_dir=tmp_path,
            )
        assert records[0].model_name == "NOPE (a.ini)"

    def test_excel_summary_writes_one_workbook_after_batch(self, tmp_path):
        self._run_failing_batch(tmp_path, excel_summary=True)
        summaries = list(tmp_path.glob("*_Summary.xlsx"))
        assert len(summaries) == 1
        assert summaries[0].name.startswith("batch_Results_")
        # No per-model detailed workbooks; excel_results was not requested.
        assert list(tmp_path.glob("*.xlsx")) == summaries

    def test_custom_timestamp_format_names_batch_summary(self, tmp_path):
        self._run_failing_batch(
            tmp_path,
            timestamp_format="%Y-%m-%d",
            excel_summary=True,
        )

        summaries = list(tmp_path.glob("*_Summary.xlsx"))
        assert len(summaries) == 1
        assert re.fullmatch(
            r"batch_Results_\d{4}-\d{2}-\d{2}_Summary\.xlsx",
            summaries[0].name,
        )

    def test_no_excel_summary_by_default(self, tmp_path):
        self._run_failing_batch(tmp_path)
        assert list(tmp_path.glob("*.xlsx")) == []

    @pytest.mark.parametrize("excel_summary", [False, True])
    def test_batch_scores_populated_before_finalize_and_return(
        self, tmp_path, excel_summary
    ):
        summary_path = tmp_path / "summary.xlsx"
        with (
            patch(
                "tassall.orchestrator.compute_batch_scores",
                return_value=[42.0],
            ) as compute_scores,
            patch(
                "tassall.orchestrator.write_batch_summary",
                return_value=summary_path,
            ) as write_summary,
        ):
            records = self._run_failing_batch(
                tmp_path,
                excel_summary=excel_summary,
            )

        compute_scores.assert_called_once()
        assert compute_scores.call_args.args[0] is records
        assert records[0].score == 42.0
        if excel_summary:
            assert write_summary.call_args.args[0] is records
            assert write_summary.call_args.args[0][0].score == 42.0
        else:
            write_summary.assert_not_called()


# ---------------------------------------------------------------------------
# run_id / label construction — the resolved "file.ini:SECTION" lookup token
# must never leak into filenames, run_ids, or log labels (bugfix 2026-07-16)
# ---------------------------------------------------------------------------

_RUN_ID_RE = r"_Results_\d{8}T\d{6}_\d+$"


def _make_fake_result(
    leading_asset_shortfalls: list[AssetLeadingShortfall] | None = None,
):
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
        effective_start=idx[0].date(),
        effective_end=idx[-1].date(),
        start_shortfall=False,
        end_shortfall=False,
        leading_asset_shortfalls=leading_asset_shortfalls or [],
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


class TestSourceOverrideRunBatch:
    @staticmethod
    def _fake_downstream(orch: Orchestrator) -> None:
        fake_strategy = MagicMock()
        fake_strategy.run.side_effect = lambda **kw: _make_fake_result()
        orch._build_strategy = MagicMock(return_value=fake_strategy)
        orch.analytics_layer = MagicMock()
        orch.analytics_layer.compute.return_value = _make_mock_metrics()

    def test_source_is_loaded_before_traded_ticker_override(self, tmp_path):
        ini = tmp_path / "asset.ini"
        ini.write_text(
            "[ASSET]\n"
            "strategy: ASSET\n"
            "description: source ordering\n"
            "source: TIINGO\n"
            "ticker: VFINX\n",
            encoding="utf-8",
        )
        captured_models: list[Model] = []

        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
            patch.object(Orchestrator, "validate_frequency_compatibility"),
        ):
            orch = Orchestrator()
            orch.market_data = MagicMock()

            def capture_model(model: Model):
                captured_models.append(model)
                return _make_fake_prices()

            orch.market_data.fetch.side_effect = capture_model
            self._fake_downstream(orch)
            records = orch.run_batch(
                runs=[
                    RunSpec(
                        model_name=f"{ini.as_posix()}:ASSET",
                        overrides={"source": " pv ", "tickers": ["SPY"]},
                    )
                ],
                output_dir=tmp_path,
            )

        assert len(captured_models) == 1
        model = captured_models[0]
        assert model.source == "PV"
        assert [tc.ticker for tc in model.tickers] == ["SPY"]
        assert all(tc.source == "PV" for tc in model.tickers)
        assert records[0].data_source == "PV"

    def test_source_variants_reach_distinct_source_adapters(self, tmp_path):
        ini = tmp_path / "asset.ini"
        ini.write_text(
            "[ASSET]\n"
            "strategy: ASSET\n"
            "description: source routing\n"
            "source: TIINGO\n"
            "ticker: SPY>\n"
            "risk_free_ticker: SPY>\n"
            "benchmark_ticker: SPY>\n"
            "inflation_ticker: CSV|MISSING_INFLATION\n"
            "start_date: 2020-01-01\n"
            "end_date: 2020-03-31\n",
            encoding="utf-8",
        )
        index = pd.date_range("2019-12-31", "2020-03-31", freq="B")
        frame = pd.DataFrame(
            {"adj_close": [100.0 + i for i in range(len(index))]},
            index=index,
        )
        yf_source = MagicMock()
        yf_source.fetch.return_value = frame
        yf_source.frequency_for.return_value = "D"
        pv_source = MagicMock()
        pv_source.fetch.return_value = frame
        pv_source.frequency_for.return_value = "D"
        csv_source = MagicMock()
        csv_source.fetch.side_effect = FileNotFoundError(
            "MISSING_INFLATION fixture omitted"
        )
        csv_source.frequency_for.return_value = "ME"

        with patch(
            "tassall.orchestrator.build_registry",
            return_value={"YF": yf_source, "PV": pv_source, "CSV": csv_source},
        ):
            orch = Orchestrator(cache_dir=tmp_path / "cache")
            self._fake_downstream(orch)
            records = orch.run_batch(
                runs=[
                    RunSpec(
                        model_name=f"{ini.as_posix()}:ASSET",
                        overrides={"source": "YF"},
                        variant="source=YF",
                    ),
                    RunSpec(
                        model_name=f"{ini.as_posix()}:ASSET",
                        overrides={"source": "PV"},
                        variant="source=PV",
                    ),
                ],
                output_dir=tmp_path,
            )

        yf_source.fetch.assert_called_once_with("SPY")
        pv_source.fetch.assert_called_once_with("SPY")
        assert [record.data_source for record in records] == ["YF", "PV"]


class TestRunIdFromHydratedModelName:
    """
    tassall vfinx --excel-results regression: spec.model_name carries the
    resolved "configs/assets.ini:VFINX" ModelStore lookup token —
    run_id and output filenames must come from the hydrated config.key.
    """

    _INI_BODY = "[VFINX]\nstrategy: ASSET\ndescription: test asset\ntickers: VFINX\n"

    def _run_specs(
        self,
        tmp_path,
        specs,
        prices=None,
        result=None,
        timestamp_format="%Y%m%dT%H%M%S",
    ):
        """Run specs through run_batch with a real ModelStore and a fully
        faked downstream pipeline. Returns (records, run_contexts)."""
        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
            patch.object(Orchestrator, "validate_frequency_compatibility"),
        ):
            orch = Orchestrator(timestamp_format=timestamp_format)

            orch.market_data = MagicMock()
            orch.market_data.fetch.return_value = prices or _make_fake_prices()

            fake_strategy = MagicMock()
            fake_strategy.run.side_effect = lambda **kw: result or _make_fake_result()
            orch._build_strategy = MagicMock(return_value=fake_strategy)

            orch.analytics_layer = MagicMock()
            orch.analytics_layer.compute.return_value = _make_mock_metrics()

            records = orch.run_batch(runs=specs, output_dir=tmp_path)
            run_contexts = [
                call.args[2] for call in orch.analytics_layer.compute.call_args_list
            ]
            return records, run_contexts

    @pytest.mark.parametrize("level", [logging.WARNING, logging.INFO, logging.DEBUG])
    def test_heartbeat_uses_hydrated_name_at_every_log_tier(
        self,
        level,
        tmp_path,
        caplog,
        capsys,
    ):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        token = f"{ini.as_posix()}:VFINX"

        with caplog.at_level(level, logger="tassall.orchestrator"):
            self._run_specs(tmp_path, [RunSpec(model_name=token)])

        out = capsys.readouterr().out
        assert "[1/1] VFINX" in out
        assert token not in out

    def test_heartbeat_shows_variant_when_present(self, tmp_path, capsys):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        token = f"{ini.as_posix()}:VFINX"

        self._run_specs(
            tmp_path,
            [RunSpec(model_name=token, variant="lbp_weights=EQ")],
        )

        out = capsys.readouterr().out
        assert "[1/1] VFINX [lbp_weights=EQ]" in out

    def test_heartbeat_counter_width_tracks_total(self, tmp_path, capsys):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        token = f"{ini.as_posix()}:VFINX"
        specs = [RunSpec(model_name=token) for _ in range(10)]

        self._run_specs(tmp_path, specs)

        lines = [
            line for line in capsys.readouterr().out.splitlines() if "] VFINX" in line
        ]
        assert lines[0] == "[ 1/10] VFINX"
        assert lines[-1] == "[10/10] VFINX"

    def test_buy_and_hold_summaries_are_info_not_prints_and_price_data_is_debug(
        self,
        tmp_path,
        caplog,
        capsys,
    ):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        spec = RunSpec(model_name=f"{ini.as_posix()}:VFINX")

        with caplog.at_level(logging.INFO, logger="tassall.orchestrator"):
            self._run_specs(tmp_path, [spec])

        info_messages = [record.getMessage() for record in caplog.records]
        assert any(
            "Indicators: N/A (buy-and-hold strategy)" in m for m in info_messages
        )
        assert any("Signals:   N/A (buy-and-hold strategy)" in m for m in info_messages)
        assert any("Decisions: N/A (buy-and-hold strategy)" in m for m in info_messages)
        assert any("Allocation:" in m for m in info_messages)
        assert any("Simulation:" in m for m in info_messages)
        assert any("Analytics:" in m for m in info_messages)
        assert not any("PriceData:" in m for m in info_messages)

        stdout = capsys.readouterr().out
        assert "[1/1] VFINX" in stdout
        assert "Indicators:" not in stdout
        assert "Signals:" not in stdout
        assert "Decisions:" not in stdout
        assert "Allocation:" not in stdout
        assert "Simulation:" not in stdout
        assert "Analytics:" not in stdout

        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger="tassall.orchestrator"):
            self._run_specs(tmp_path, [spec])
        price_record = next(
            record for record in caplog.records if "PriceData:" in record.getMessage()
        )
        assert price_record.levelno == logging.DEBUG

    def test_data_gap_warning_is_visible_at_quiet_level(self, tmp_path, caplog):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                ticker="VFINX",
                gap_type="trailing",
                data_start=date(2020, 1, 1),
                data_end=date(2020, 3, 31),
                window_start=date(2020, 1, 1),
                window_end=date(2020, 4, 30),
            )
        ]

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            self._run_specs(
                tmp_path,
                [RunSpec(model_name=f"{ini.as_posix()}:VFINX")],
                prices=prices,
            )

        warning = next(
            record
            for record in caplog.records
            if "DATA GAP (trailing)" in record.getMessage()
        )
        assert warning.levelno == logging.WARNING
        assert warning.getMessage() == (
            "[VFINX] DATA GAP (trailing): VFINX data ends 2020-03-31, "
            "expected through 2020-04-30 (30 day(s) behind)"
        )

    def test_trailing_gap_logging_routes_by_membership_explanation(self, caplog):
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                "EXPECTED",
                "trailing",
                date(2020, 1, 1),
                date(2020, 3, 31),
                date(2020, 1, 1),
                date(2020, 4, 30),
                membership_explained=True,
            ),
            CoverageGap(
                "LOUD",
                "trailing",
                date(2020, 1, 1),
                date(2020, 3, 31),
                date(2020, 1, 1),
                date(2020, 4, 30),
            ),
        ]
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.INFO, logger="tassall.orchestrator"):
            orch._log_coverage_gaps(prices, "TEST")

        records = {
            record.getMessage(): record.levelno
            for record in caplog.records
            if "DATA GAP (trailing)" in record.getMessage()
        }
        assert records == {
            "[TEST] DATA GAP (trailing): EXPECTED data ends 2020-03-31, "
            "expected through 2020-04-30 (30 day(s) behind)": logging.INFO,
            "[TEST] DATA GAP (trailing): LOUD data ends 2020-03-31, "
            "expected through 2020-04-30 (30 day(s) behind)": logging.WARNING,
        }

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            orch._log_coverage_gaps(prices, "TEST")
        assert [
            record.getMessage()
            for record in caplog.records
            if "DATA GAP (trailing)" in record.getMessage()
        ] == [
            "[TEST] DATA GAP (trailing): LOUD data ends 2020-03-31, "
            "expected through 2020-04-30 (30 day(s) behind)"
        ]

    def test_leading_gap_logging_routes_both_message_shapes(self, caplog):
        result = _make_fake_result(
            [
                AssetLeadingShortfall(
                    "ROLE-INFO", "offensive", 2, membership_explained=True
                ),
                AssetLeadingShortfall("ROLE-WARN", "offensive", 3),
                AssetLeadingShortfall("PLAIN-INFO", None, 4, membership_explained=True),
                AssetLeadingShortfall("PLAIN-WARN", None, 5),
            ]
        )
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.INFO, logger="tassall.orchestrator"):
            orch._log_leading_asset_shortfalls(result, "TEST")

        records = {
            record.getMessage(): record.levelno
            for record in caplog.records
            if "DATA GAP (leading)" in record.getMessage()
        }
        assert records == {
            "[TEST] DATA GAP (leading): ROLE-INFO (offensive) missing 2 periods": (
                logging.INFO
            ),
            "[TEST] DATA GAP (leading): ROLE-WARN (offensive) missing 3 periods": (
                logging.WARNING
            ),
            "[TEST] DATA GAP (leading): PLAIN-INFO missing 4 periods": logging.INFO,
            "[TEST] DATA GAP (leading): PLAIN-WARN missing 5 periods": logging.WARNING,
        }

    def test_membership_gap_summary_counts_explained_records(self, caplog):
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                ticker=ticker,
                gap_type="trailing",
                data_start=date(2020, 1, 1),
                data_end=date(2020, 3, 31),
                window_start=date(2020, 1, 1),
                window_end=date(2020, 4, 30),
                membership_explained=True,
            )
            for ticker in ("A", "B")
        ]
        result = _make_fake_result(
            [AssetLeadingShortfall("C", "offensive", 1, membership_explained=True)]
        )
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            orch._log_membership_gap_summary(prices, result, "TEST")

        assert [record.getMessage() for record in caplog.records] == [
            "[TEST] 2 trailing / 1 leading universe-member data gaps "
            "(expected for point-in-time universes; run with --info for detail)"
        ]

        caplog.clear()
        prices.coverage_gaps.pop()
        result.leading_asset_shortfalls = []
        orch._log_membership_gap_summary(prices, result, "TEST")
        assert [record.getMessage() for record in caplog.records] == [
            "[TEST] 1 trailing / 0 leading universe-member data gaps "
            "(expected for point-in-time universes; run with --info for detail)"
        ]

        caplog.clear()
        prices.coverage_gaps[0].membership_explained = False
        result.leading_asset_shortfalls = [AssetLeadingShortfall("C", None, 1)]
        orch._log_membership_gap_summary(prices, result, "TEST")
        assert caplog.records == []

    def test_run_routes_explained_gap_detail_behind_summary(self, tmp_path, caplog):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        spec = RunSpec(model_name=f"{ini.as_posix()}:VFINX")
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                "TRAIL",
                "trailing",
                date(2020, 1, 1),
                date(2020, 3, 31),
                date(2020, 1, 1),
                date(2020, 4, 30),
                membership_explained=True,
            )
        ]
        result = _make_fake_result(
            [AssetLeadingShortfall("LEAD", None, 1, membership_explained=True)]
        )

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            self._run_specs(tmp_path, [spec], prices=prices, result=result)

        messages = [record.getMessage() for record in caplog.records]
        assert (
            "[VFINX] 1 trailing / 1 leading universe-member data gaps "
            "(expected for point-in-time universes; run with --info for detail)"
            in messages
        )
        assert not any("DATA GAP (trailing)" in message for message in messages)
        assert not any("DATA GAP (leading)" in message for message in messages)

        caplog.clear()
        with caplog.at_level(logging.INFO, logger="tassall.orchestrator"):
            self._run_specs(tmp_path, [spec], prices=prices, result=result)

        messages = [record.getMessage() for record in caplog.records]
        assert (
            "[VFINX] DATA GAP (trailing): TRAIL data ends 2020-03-31, "
            "expected through 2020-04-30 (30 day(s) behind)" in messages
        )
        assert "[VFINX] DATA GAP (leading): LEAD missing 1 periods" in messages

    @pytest.mark.parametrize(
        ("data_end", "window_end", "days_behind"),
        [
            (date(2026, 8, 20), date(2026, 8, 24), 4),
            (date(2026, 8, 21), date(2026, 8, 28), 7),
        ],
        ids=["daily", "weekly"],
    )
    def test_data_gap_warning_uses_nonzero_days_for_sub_month_lags(
        self, caplog, data_end, window_end, days_behind
    ):
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                ticker="LAG",
                gap_type="trailing",
                data_start=date(2026, 8, 1),
                data_end=data_end,
                window_start=date(2026, 8, 1),
                window_end=window_end,
            )
        ]
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            orch._log_coverage_gaps(prices, "TEST")

        assert (
            f"expected through {window_end} ({days_behind} day(s) behind)"
            in caplog.text
        )

    def test_partial_gaps_log_one_ordered_warning(self, caplog):
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                ticker=ticker,
                gap_type="partial",
                data_start=date(2026, 1, 1),
                data_end=date(2026, 8, 28),
                window_start=date(2026, 1, 1),
                window_end=date(2026, 8, 31),
            )
            for ticker in ("VFINX", "PRWCX")
        ]
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            orch._log_coverage_gaps(prices, "MIXED")

        messages = [
            record.getMessage()
            for record in caplog.records
            if "PARTIAL DATA" in record.getMessage()
        ]
        assert messages == [
            "[MIXED] PARTIAL DATA (last row 2026-08-31): awaiting VFINX, "
            "PRWCX - current signal computed from a partial field"
        ]

        caplog.clear()
        prices.coverage_gaps = []
        orch._log_coverage_gaps(prices, "COMPLETE")
        assert not any(
            "PARTIAL DATA" in record.getMessage() for record in caplog.records
        )

    def test_constituent_cache_hit_replays_coverage_for_second_parent(self, tmp_path):
        from types import SimpleNamespace

        constituent_path = tmp_path / "models.ini"
        constituent_path.touch()
        constituent = make_model()
        composite = replace(
            make_model(),
            start_date=date(2022, 1, 1),
            end_date=date(2023, 12, 31),
        )
        prices = _make_fake_prices()
        result = SimpleNamespace(price_data=prices, leading_asset_shortfalls=[])
        orch = object.__new__(Orchestrator)
        orch._config_dir = tmp_path
        orch._constituent_result_cache = {}
        orch.model_store = MagicMock()
        orch.model_store.resolve_reference.return_value = (
            constituent_path,
            "CONSTITUENT",
        )
        orch.model_store.load_section.return_value = constituent
        orch._log_coverage_gaps = MagicMock()
        orch._log_leading_asset_shortfalls = MagicMock()
        orch._log_membership_gap_summary = MagicMock()

        def run_loaded(imposed, label, config_dir):
            orch._log_coverage_gaps(prices, label)
            orch._log_leading_asset_shortfalls(result, label)
            orch._log_membership_gap_summary(prices, result, label)
            return prices, result

        orch._run_loaded_model = MagicMock(side_effect=run_loaded)
        with patch("tassall.orchestrator._apply_overrides", return_value=constituent):
            orch._constituent_result("REF", composite, "PARENT-A", tmp_path)
            orch._constituent_result("REF", composite, "PARENT-B", tmp_path)

        orch._run_loaded_model.assert_called_once()
        assert orch._log_coverage_gaps.call_args_list == [
            call(prices, "PARENT-A / REF"),
            call(prices, "PARENT-B / REF"),
        ]
        assert orch._log_leading_asset_shortfalls.call_args_list == [
            call(result, "PARENT-A / REF"),
            call(result, "PARENT-B / REF"),
        ]
        assert orch._log_membership_gap_summary.call_args_list == [
            call(prices, result, "PARENT-A / REF"),
            call(prices, result, "PARENT-B / REF"),
        ]

    def test_leading_warnings_are_logged_from_result_with_role_aware_messages(
        self, tmp_path, caplog
    ):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)
        result = _make_fake_result(
            [
                AssetLeadingShortfall("VEU", "offensive", 12),
                AssetLeadingShortfall("VFINX", None, 2),
            ]
        )

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            self._run_specs(
                tmp_path,
                [RunSpec(model_name=f"{ini.as_posix()}:VFINX")],
                result=result,
            )

        messages = [record.getMessage() for record in caplog.records]
        assert (
            "[VFINX] DATA GAP (leading): VEU (offensive) missing 12 periods" in messages
        )
        assert "[VFINX] DATA GAP (leading): VFINX missing 2 periods" in messages

    def test_price_coverage_logger_ignores_legacy_leading_gap(self, caplog):
        prices = _make_fake_prices()
        prices.coverage_gaps = [
            CoverageGap(
                ticker="VFINX",
                gap_type="leading",
                data_start=date(2020, 2, 1),
                data_end=date(2020, 3, 31),
                window_start=date(2020, 1, 1),
                window_end=date(2020, 3, 31),
            )
        ]
        orch = object.__new__(Orchestrator)

        with caplog.at_level(logging.WARNING, logger="tassall.orchestrator"):
            orch._log_coverage_gaps(prices, "VFINX")

        assert not any("DATA GAP (leading)" in r.getMessage() for r in caplog.records)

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

        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
            patch.object(Orchestrator, "validate_frequency_compatibility"),
        ):
            orch = Orchestrator()
            orch.market_data = MagicMock()
            orch.market_data.fetch.return_value = _make_fake_prices()
            fake_strategy = MagicMock()
            fake_strategy.run.side_effect = lambda **kw: _make_fake_result()
            orch._build_strategy = MagicMock(return_value=fake_strategy)
            orch.analytics_layer = MagicMock()
            orch.analytics_layer.compute.return_value = _make_mock_metrics()
            records = orch.run_batch(
                runs=[spec], config_dir=tmp_path, output_dir=tmp_path
            )
            run_id = orch.analytics_layer.compute.call_args.args[2].run_id

        assert re.fullmatch(f"VFINX{_RUN_ID_RE}", run_id), run_id
        assert records[0].model_name == "VFINX"

    def test_custom_timestamp_format_names_per_run_id(self, tmp_path):
        ini = tmp_path / "assets.ini"
        ini.write_text(self._INI_BODY)

        _, run_contexts = self._run_specs(
            tmp_path,
            [RunSpec(model_name=f"{ini.as_posix()}:VFINX")],
            timestamp_format="%Y-%m-%d",
        )

        assert re.fullmatch(
            r"VFINX_Results_\d{4}-\d{2}-\d{2}_1",
            run_contexts[0].run_id,
        )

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
            RunSpec(
                model_name=f"{ini_a.as_posix()}:VFINX",
                display_name="VFINX (file_a.ini)",
            ),
            RunSpec(
                model_name=f"{ini_b.as_posix()}:VFINX",
                display_name="VFINX (file_b.ini)",
            ),
        ]
        records, run_contexts = self._run_specs(tmp_path, specs)

        for rc in run_contexts:
            assert re.fullmatch(f"VFINX{_RUN_ID_RE}", rc.run_id), rc.run_id
        assert len({rc.run_id for rc in run_contexts}) == 2
        assert [r.model_name for r in records] == [
            "VFINX (file_a.ini)",
            "VFINX (file_b.ini)",
        ]


class TestExcelAutoOpen:
    _INI_BODY = "[VFINX]\nstrategy: ASSET\ndescription: test\ntickers: VFINX\n"

    def _run_batch(
        self,
        tmp_path,
        *,
        run_count: int = 1,
        render_paths: list[Path] | None = None,
        dump_paths: list[Path | None] | None = None,
        expected_include_asset_tabs: bool | None = None,
        **run_batch_kwargs,
    ):
        ini = tmp_path / "auto-open.ini"
        ini.write_text(self._INI_BODY, encoding="utf-8")
        specs = [
            RunSpec(model_name=f"{ini.as_posix()}:VFINX") for _ in range(run_count)
        ]
        summary_path = tmp_path / "batch_Summary.xlsx"

        with (
            patch("tassall.orchestrator.build_registry", return_value={}),
            patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
            patch.object(Orchestrator, "validate_frequency_compatibility"),
            patch("tassall.orchestrator._open_file") as open_file,
            patch(
                "tassall.orchestrator.write_batch_summary",
                return_value=summary_path,
            ) as write_summary,
            patch("tassall.orchestrator._dump_debug_excel") as dump_debug,
        ):
            orch = Orchestrator()
            orch.market_data = MagicMock()
            orch.market_data.fetch.return_value = _make_fake_prices()
            fake_strategy = MagicMock()
            fake_strategy.run.side_effect = lambda **kwargs: _make_fake_result()
            orch._build_strategy = MagicMock(return_value=fake_strategy)
            orch.analytics_layer = MagicMock()
            orch.analytics_layer.compute.return_value = _make_mock_metrics()
            orch.excel_presenter = MagicMock()
            if render_paths is not None:
                orch.excel_presenter.render.side_effect = render_paths
            if dump_paths is not None:
                dump_debug.side_effect = dump_paths

            orch.run_batch(
                runs=specs,
                config_dir=tmp_path,
                output_dir=tmp_path,
                **run_batch_kwargs,
            )
            if expected_include_asset_tabs is not None:
                assert (
                    orch.excel_presenter.render.call_args.kwargs["include_asset_tabs"]
                    is expected_include_asset_tabs
                )

        return open_file, write_summary, dump_debug, summary_path

    def test_results_path_opens_for_single_run(self, tmp_path):
        results_path = tmp_path / "results.xlsx"
        open_file, _, _, _ = self._run_batch(
            tmp_path,
            render_paths=[results_path],
            excel_results=True,
            open_per_model=True,
        )

        open_file.assert_called_once_with(results_path)

    def test_excel_assets_reaches_presenter_on_serial_path(self, tmp_path):
        self._run_batch(
            tmp_path,
            render_paths=[tmp_path / "results.xlsx"],
            expected_include_asset_tabs=True,
            excel_results=True,
            excel_assets=True,
        )

    def test_suppressed_paths_print_count_without_opening(self, tmp_path, capsys):
        paths = [tmp_path / "first.xlsx", tmp_path / "second.xlsx"]
        open_file, _, _, _ = self._run_batch(
            tmp_path,
            run_count=2,
            render_paths=paths,
            excel_results=True,
            open_per_model=False,
        )

        open_file.assert_not_called()
        assert (
            f"2 workbook(s) written to {tmp_path} (batch run, not auto-opened)"
            in capsys.readouterr().out
        )

    def test_summary_opens_after_suppressed_per_model_paths(self, tmp_path, capsys):
        results_path = tmp_path / "results.xlsx"
        open_file, _, _, summary_path = self._run_batch(
            tmp_path,
            render_paths=[results_path],
            excel_results=True,
            excel_summary=True,
            open_per_model=False,
            open_summary=True,
        )

        open_file.assert_called_once_with(summary_path)
        assert "1 workbook(s) written" in capsys.readouterr().out

    def test_results_open_before_summary(self, tmp_path):
        results_path = tmp_path / "results.xlsx"
        open_file, _, _, summary_path = self._run_batch(
            tmp_path,
            render_paths=[results_path],
            excel_results=True,
            excel_summary=True,
            open_per_model=True,
            open_summary=True,
        )

        assert open_file.call_args_list == [call(results_path), call(summary_path)]

    def test_missing_debug_writer_opens_nothing_and_prints_no_note(
        self, tmp_path, capsys
    ):
        open_file, _, _, _ = self._run_batch(
            tmp_path,
            dump_paths=[None],
            excel_dump=True,
            open_per_model=True,
        )

        open_file.assert_not_called()
        assert "workbook(s) written" not in capsys.readouterr().out

    def test_summary_api_default_does_not_open(self, tmp_path):
        open_file, write_summary, _, _ = self._run_batch(
            tmp_path,
            excel_summary=True,
        )

        write_summary.assert_called_once()
        open_file.assert_not_called()

    def test_no_excel_flags_open_nothing(self, tmp_path):
        open_file, _, _, _ = self._run_batch(tmp_path)

        open_file.assert_not_called()

    def test_duplicate_paths_open_once(self, tmp_path):
        shared_path = tmp_path / "shared.xlsx"
        open_file, _, _, _ = self._run_batch(
            tmp_path,
            run_count=2,
            render_paths=[shared_path, shared_path],
            excel_results=True,
            open_per_model=True,
        )

        open_file.assert_called_once_with(shared_path)

    def test_duplicate_paths_report_one_workbook(self, tmp_path, capsys):
        shared_path = tmp_path / "shared.xlsx"
        self._run_batch(
            tmp_path,
            run_count=2,
            render_paths=[shared_path, shared_path],
            excel_results=True,
            open_per_model=False,
        )

        assert "1 workbook(s) written" in capsys.readouterr().out


def _debug_excel_inputs():
    prices = make_price_data({"SPY": "D"})
    index = prices.prices.index
    indicators = MagicMock(by_universe={})
    signals = MagicMock(by_universe={})
    decisions = MagicMock(
        decisions=pd.DataFrame({"decision": ["SPY"] * len(index)}, index=index),
        final_assets=pd.DataFrame({"asset": ["SPY"] * len(index)}, index=index),
        final_possession=pd.Series(["offensive"] * len(index), index=index),
    )
    allocation = MagicMock(
        weights=pd.DataFrame({"SPY": [1.0] * len(index)}, index=index),
        possession=pd.Series(["offensive"] * len(index), index=index),
        chosen_assets=pd.DataFrame({"asset": ["SPY"] * len(index)}, index=index),
        signal_period=pd.Series(index, index=index),
    )
    result = MagicMock(
        portfolio_value=pd.Series(range(len(index)), index=index),
        period_returns=pd.Series([0.0] * len(index), index=index),
        period_returns_df=None,
        portfolio_values_df=None,
        drawdown_df=None,
        annual_returns_df=None,
    )
    return prices, indicators, signals, decisions, allocation, result


class TestDebugSheetCollection:
    def test_market_data_sheets_use_calendar_and_preserve_complement(self):
        prices, indicators, signals, decisions, allocation, result = (
            _debug_excel_inputs()
        )
        index = prices.prices.index
        off_calendar_date = index[1]
        calendar = index.delete(1)
        prices.trading_calendar = calendar
        prices.source_tickers = pd.DataFrame(
            {ticker: ticker for ticker in prices.prices.columns}, index=index
        )

        sheets = _collect_debug_sheets(
            prices, indicators, signals, decisions, allocation, result
        )

        pd.testing.assert_frame_equal(sheets["prices"], prices.prices.loc[calendar])
        pd.testing.assert_frame_equal(
            sheets["returns"], prices.prices.loc[calendar].pct_change()
        )
        pd.testing.assert_frame_equal(
            sheets["availability"], prices.availability.astype(int).loc[calendar]
        )
        pd.testing.assert_frame_equal(
            sheets["source_tickers"], prices.source_tickers.loc[calendar]
        )
        expected_off_calendar = prices.prices.loc[~prices.prices.index.isin(calendar)]
        pd.testing.assert_frame_equal(
            sheets["prices_off_calendar"], expected_off_calendar
        )
        assert sheets["prices_off_calendar"].index.equals(
            pd.DatetimeIndex([off_calendar_date])
        )
        assert sheets["prices_off_calendar"].columns.equals(prices.prices.columns)

    def test_prices_off_calendar_sheet_is_absent_for_full_calendar(self):
        prices, indicators, signals, decisions, allocation, result = (
            _debug_excel_inputs()
        )

        sheets = _collect_debug_sheets(
            prices, indicators, signals, decisions, allocation, result
        )

        assert "prices_off_calendar" not in sheets


class TestDebugExcelReturnPath:
    def test_returns_written_path(self, tmp_path):
        prices, indicators, signals, decisions, allocation, result = (
            _debug_excel_inputs()
        )

        path = _dump_debug_excel(
            run_id="MODEL_Results_20260731T120000",
            model_name="MODEL",
            prices=prices,
            indicators=indicators,
            signals=signals,
            decisions=decisions,
            allocation=allocation,
            result=result,
            output_dir=tmp_path,
        )

        assert path == tmp_path / "MODEL_Results_20260731T120000_Debug.xlsx"
        assert path.exists()

    def test_returns_none_without_xlsxwriter(self, tmp_path):
        prices, indicators, signals, decisions, allocation, result = (
            _debug_excel_inputs()
        )
        with patch.dict(sys.modules, {"xlsxwriter": None}):
            path = _dump_debug_excel(
                run_id="MODEL_Results_20260731T120000",
                model_name="MODEL",
                prices=prices,
                indicators=indicators,
                signals=signals,
                decisions=decisions,
                allocation=allocation,
                result=result,
                output_dir=tmp_path,
            )

        assert path is None


class TestOpenFile:
    def test_windows_uses_startfile(self, tmp_path):
        path = tmp_path / "book.xlsx"
        with (
            patch("tassall.orchestrator.sys.platform", "win32"),
            patch("tassall.orchestrator.os.startfile", create=True) as startfile,
        ):
            _open_file(path)

        startfile.assert_called_once_with(str(path))

    @pytest.mark.parametrize(
        ("platform", "command"),
        [("darwin", "open"), ("linux", "xdg-open")],
    )
    def test_posix_uses_platform_launcher(self, tmp_path, platform, command):
        path = tmp_path / "book.xlsx"
        with (
            patch("tassall.orchestrator.sys.platform", platform),
            patch("tassall.orchestrator.subprocess.run") as run,
        ):
            _open_file(path)

        run.assert_called_once_with([command, str(path)], check=True)

    def test_os_error_is_swallowed_and_logged(self, tmp_path, caplog):
        path = tmp_path / "book.xlsx"
        with (
            caplog.at_level(logging.WARNING, logger="tassall.orchestrator"),
            patch("tassall.orchestrator.sys.platform", "win32"),
            patch(
                "tassall.orchestrator.os.startfile",
                side_effect=OSError("launch failed"),
                create=True,
            ),
        ):
            _open_file(path)

        assert "Could not auto-open" in caplog.text

    def test_called_process_error_is_swallowed_and_logged(self, tmp_path, caplog):
        path = tmp_path / "book.xlsx"
        error = subprocess.CalledProcessError(1, ["xdg-open", str(path)])
        with (
            caplog.at_level(logging.WARNING, logger="tassall.orchestrator"),
            patch("tassall.orchestrator.sys.platform", "linux"),
            patch("tassall.orchestrator.subprocess.run", side_effect=error),
        ):
            _open_file(path)

        assert "Could not auto-open" in caplog.text


def _make_batch_cache_test_orchestrator() -> Orchestrator:
    with (
        patch("tassall.orchestrator.build_registry", return_value={}),
        patch("tassall.orchestrator.build_fetcher", return_value=MagicMock()),
    ):
        return Orchestrator()


def _configure_fake_downstream(orch: Orchestrator) -> None:
    fake_strategy = MagicMock()
    fake_strategy.run.side_effect = lambda **kwargs: _make_fake_result()
    orch._build_strategy = MagicMock(return_value=fake_strategy)
    orch.analytics_layer = MagicMock()
    orch.analytics_layer.compute.return_value = _make_mock_metrics()


class TestPriceDataBatchCacheLifetime:
    def test_successive_batches_each_reassemble_same_model(self, tmp_path):
        model = replace(
            make_model(),
            start_date=date(2020, 1, 1),
            end_date=date(2020, 12, 31),
            warmup_days=62,
            taa_config=TaaConfig(
                default_lbp=LbpConfig(lengths=[1], units=["M"], weights=[100])
            ),
        )
        frames = {
            ticker: make_daily_prices(ticker, "2019-01-02", "2020-12-31")
            for ticker in ("SPY", "CASH", "CPIAUCSL")
        }
        fetcher = MagicMock(spec=Fetcher)
        fetcher.fetch.side_effect = lambda config: frames[config.ticker]
        orch = _make_batch_cache_test_orchestrator()
        orch.market_data = MarketData(fetcher=fetcher)
        orch.model_store = MagicMock()
        orch.model_store.load.return_value = model
        _configure_fake_downstream(orch)

        with (
            patch.object(Orchestrator, "validate_frequency_compatibility"),
            patch.object(
                orch.market_data,
                "_build_price_matrix",
                wraps=orch.market_data._build_price_matrix,
            ) as assemble,
        ):
            orch.run_batch([RunSpec(model_name=model.key)], output_dir=tmp_path)
            assert assemble.call_count == 1
            orch.run_batch([RunSpec(model_name=model.key)], output_dir=tmp_path)

        assert assemble.call_count == 2

    @pytest.mark.parametrize("batch_kind", ["normal", "empty", "failing"])
    def test_reset_precedes_any_run(self, tmp_path, batch_kind):
        model = make_model()
        orch = _make_batch_cache_test_orchestrator()
        orch.market_data = MagicMock()
        events: list[str] = []
        orch.market_data.reset_batch_cache.side_effect = lambda: events.append("reset")
        orch.market_data.fetch.return_value = _make_fake_prices()
        orch.model_store = MagicMock()

        def load(*args, **kwargs):
            events.append("load")
            assert events[0] == "reset"
            if batch_kind == "failing":
                raise ValueError("synthetic load failure")
            return model

        orch.model_store.load.side_effect = load
        _configure_fake_downstream(orch)
        runs = [] if batch_kind == "empty" else [RunSpec(model_name=model.key)]

        with patch.object(Orchestrator, "validate_frequency_compatibility"):
            orch.run_batch(runs, output_dir=tmp_path)

        assert events[0] == "reset"
        orch.market_data.reset_batch_cache.assert_called_once_with()
        if batch_kind == "empty":
            assert events == ["reset"]


class TestResolveChunksize:
    def test_small_batch_uses_balanced_chunk(self):
        # ceil(6 / (4*4)) = 1, under the cap.
        assert _resolve_chunksize(6, 4) == 1

    def test_large_batch_is_capped_for_live_progress(self):
        # ceil(38760 / (4*4)) = 2423 would stall progress; capped to 8.
        assert _resolve_chunksize(38760, 4) == 8

    def test_never_below_one(self):
        assert _resolve_chunksize(0, 4) == 1


class TestWorkerFloor:
    """run_batch never spawns more workers than tasks (single-run -> serial)."""

    def _dispatch_taken(self, tmp_path, monkeypatch, n_runs, workers):
        orch = Orchestrator(cache_dir=tmp_path / "cache")
        taken: list[str] = []
        monkeypatch.setattr(
            orch,
            "_run_batch_serial",
            lambda *a, **k: (taken.append("serial"), ([], []))[1],
        )
        monkeypatch.setattr(
            orch,
            "_run_batch_parallel",
            lambda *a, **k: (taken.append("parallel"), ([], []))[1],
        )
        specs = [RunSpec(model_name=f"m{i}") for i in range(n_runs)]
        orch.run_batch(specs, workers=workers)
        return taken[0]

    def test_single_run_stays_serial_despite_high_workers(self, tmp_path, monkeypatch):
        assert self._dispatch_taken(tmp_path, monkeypatch, 1, 8) == "serial"

    def test_multi_run_parallelizes(self, tmp_path, monkeypatch):
        assert self._dispatch_taken(tmp_path, monkeypatch, 4, 8) == "parallel"

    def test_workers_one_stays_serial(self, tmp_path, monkeypatch):
        assert self._dispatch_taken(tmp_path, monkeypatch, 4, 1) == "serial"


class TestSpawnedParallelBatch:
    @pytest.mark.parametrize("force_refresh", [False, True])
    def test_cross_process_single_flight(self, tmp_path, force_refresh):
        context = multiprocessing.get_context("spawn")
        cache_dir = tmp_path / "cache"
        orchestrator = Orchestrator(
            cache_dir=cache_dir,
            force_refresh=force_refresh,
            config_dir=Path("configs"),
            data_dir=Path("data"),
            today=date(2022, 12, 31),
        )
        if force_refresh:
            cached = orchestrator._registry["CSV"].fetch("CASH")
            CacheUtil.save(cache_dir / "CSV" / "CASH.csv", cached)

        tasks = [
            (
                RunSpec(model_name=PARALLEL_TEST.key, variant=f"worker={index}"),
                Path("configs/test"),
                False,
                False,
                False,
                tmp_path,
                index,
                2,
                None,
            )
            for index in (1, 2)
        ]
        with context.Manager() as manager:
            write_lock = manager.Lock()
            refreshed_keys = manager.dict() if force_refresh else None
            barrier = context.Barrier(2)
            call_log = manager.list()
            pid_set = manager.dict()
            with ProcessPoolExecutor(
                max_workers=2,
                mp_context=context,
                initializer=_test_init_worker,
                initargs=(
                    orchestrator._worker_config(),
                    logging.WARNING,
                    write_lock,
                    refreshed_keys,
                    barrier,
                    call_log,
                    pid_set,
                ),
            ) as executor:
                results = list(
                    executor.map(_test_run_spec_in_worker, tasks, chunksize=1)
                )

            cash_calls = [item for item in call_log if item[0] == "CASH"]
            assert len(cash_calls) == 1, [record.error_msg for record, _ in results]
            assert len(pid_set) >= 2
            assert all(not record.failed for record, _ in results)

    def test_parallel_matches_serial_including_failure(self, tmp_path):
        data_dir = tmp_path / "csv-data"
        csv_dir = data_dir / "CSV"
        csv_dir.mkdir(parents=True)
        for ticker in ("CASH", "SAVINGS", "CHECKING"):
            source = Path("data") / "CSV" / f"{ticker}.csv"
            (csv_dir / source.name).write_text(
                source.read_text(encoding="utf-8"), encoding="utf-8"
            )
        (csv_dir / "BAD.csv").write_text(
            "date,return\n2020-01-31,not-a-number\n", encoding="utf-8"
        )
        model_file = tmp_path / "parallel-models.ini"
        model_file.write_text(
            """[Backfill]\n
strategy: ASSET\n
description: Recursive CSV backfill\n
source: CSV\n
start_date: 2020-01-01\n
end_date: 2022-12-31\n
start_balance: 10000\n
ticker: CSV|CASH>CSV|SAVINGS>CSV|CHECKING\n
risk_free_ticker: CSV|CASH\n
benchmark_ticker: CSV|CASH\n
inflation_ticker: CSV|CASH\n
trading_frequency: ME\n
\n
[Optional-Inflation]\n
strategy: ASSET\n
description: Missing optional CSV inflation\n
source: CSV\n
start_date: 2020-01-01\n
end_date: 2022-12-31\n
start_balance: 10000\n
ticker: CSV|CASH\n
risk_free_ticker: CSV|CASH\n
benchmark_ticker: CSV|CASH\n
inflation_ticker: CSV|ABSENT\n
trading_frequency: ME\n
\n
[Fatal-Inflation]\n
strategy: ASSET\n
description: Invalid CSV inflation\n
source: CSV\n
start_date: 2020-01-01\n
end_date: 2022-12-31\n
start_balance: 10000\n
ticker: CSV|CASH\n
risk_free_ticker: CSV|CASH\n
benchmark_ticker: CSV|CASH\n
inflation_ticker: CSV|BAD\n
trading_frequency: ME\n
""",
            encoding="utf-8",
        )
        specs = [
            RunSpec(model_name=f"{model_file.as_posix()}:Backfill", variant="first"),
            RunSpec(
                model_name=f"{model_file.as_posix()}:Optional-Inflation",
                variant="optional",
            ),
            RunSpec(
                model_name=f"{model_file.as_posix()}:Fatal-Inflation",
                variant="failure",
            ),
        ]
        common = {
            "config_dir": Path("configs"),
            "data_dir": data_dir,
            "today": date(2022, 12, 31),
        }
        serial = Orchestrator(cache_dir=tmp_path / "serial-cache", **common).run_batch(
            specs,
            config_dir=Path("configs/test"),
            output_dir=tmp_path / "serial-output",
            workers=1,
        )
        parallel = Orchestrator(
            cache_dir=tmp_path / "parallel-cache", **common
        ).run_batch(
            specs,
            config_dir=Path("configs/test"),
            output_dir=tmp_path / "parallel-output",
            workers=2,
        )

        assert [record.variant for record in serial] == [
            "first",
            "optional",
            "failure",
        ]
        assert [record.failed for record in serial] == [False, False, True]
        assert all(
            _records_equal(left, right)
            for left, right in zip(serial, parallel, strict=True)
        )
        assert [record.score for record in serial] == [
            record.score for record in parallel
        ]

    def test_broken_process_pool_has_clear_error(self, tmp_path):
        orchestrator = Orchestrator(cache_dir=tmp_path / "cache")
        with patch("tassall.orchestrator._run_spec_in_worker", _kill_worker):
            with pytest.raises(RuntimeError, match="worker failed to start"):
                orchestrator.run_batch(
                    [RunSpec(model_name=PARALLEL_TEST.key)] * 2,
                    config_dir=Path("configs/test"),
                    output_dir=tmp_path,
                    workers=2,
                )

    def test_batch_infrastructure_error_aborts(self, tmp_path):
        orchestrator = Orchestrator(cache_dir=tmp_path / "cache")
        with patch(
            "tassall.orchestrator._run_spec_in_worker",
            _raise_batch_infrastructure,
        ):
            with pytest.raises(RuntimeError, match="cache coordination failed"):
                orchestrator.run_batch(
                    [RunSpec(model_name=PARALLEL_TEST.key)] * 2,
                    config_dir=Path("configs/test"),
                    output_dir=tmp_path,
                    workers=2,
                )

    def test_non_picklable_task_has_clear_error(self, tmp_path):
        orchestrator = Orchestrator(cache_dir=tmp_path / "cache")
        spec = RunSpec(
            model_name=PARALLEL_TEST.key,
            overrides={"start_balance": lambda: 10_000},
        )
        with pytest.raises(RuntimeError, match="must be picklable"):
            orchestrator.run_batch(
                [spec, RunSpec(model_name=PARALLEL_TEST.key)],
                config_dir=Path("configs/test"),
                output_dir=tmp_path,
                workers=2,
            )

    def test_worker_warning_survives_spawn_logging_setup(self, tmp_path, capfd):
        root_logger = logging.getLogger()
        prior_level = root_logger.level
        root_logger.setLevel(logging.WARNING)
        try:
            records = Orchestrator(
                cache_dir=tmp_path / "cache",
                today=date(2027, 1, 1),
            ).run_batch(
                [
                    RunSpec(
                        model_name=PARALLEL_TEST.key,
                        overrides={"end_date": date(2026, 12, 31)},
                    )
                ]
                * 2,
                config_dir=Path("configs/test"),
                output_dir=tmp_path,
                workers=2,
            )
        finally:
            root_logger.setLevel(prior_level)

        captured = capfd.readouterr()
        assert not records[0].failed
        assert "DATA GAP (trailing)" in captured.err


class TestWorkerConstruction:
    def test_worker_task_threads_excel_assets(self, tmp_path, monkeypatch):
        worker = MagicMock()
        expected = (_make_summary_records()[0], [tmp_path / "results.xlsx"])
        worker._run_one_spec.return_value = expected
        monkeypatch.setattr(
            "tassall.orchestrator._WORKER_ORCHESTRATOR",
            worker,
        )
        spec = RunSpec(model_name="TDM")
        task = (spec, None, False, True, True, tmp_path, 1, 1, None)

        result = _run_spec_in_worker(task)

        assert result == expected
        worker._run_one_spec.assert_called_once_with(
            spec,
            None,
            False,
            True,
            True,
            tmp_path,
            1,
            1,
            None,
        )

    def test_config_task_and_open_ended_today_are_picklable(self, tmp_path):
        (tmp_path / "Open.ini").write_text(
            "[Open]\n"
            "strategy: ASSET\n"
            "description: Open-ended today test\n"
            "source: CSV\n"
            "start_date: 2020-01-01\n"
            "end_date:\n"
            "start_balance: 10000\n"
            "ticker: CASH\n"
            "risk_free_ticker: CSV|CASH\n"
            "benchmark_ticker: CSV|CASH\n"
            "trading_frequency: ME\n",
            encoding="utf-8",
        )
        fixed_today = date(2024, 2, 29)
        config = OrchestratorConfig(
            cache_dir=tmp_path / "cache",
            force_refresh=False,
            max_cache_age_hours=12,
            config_dir=Path("configs"),
            data_dir=Path("data"),
            today=fixed_today,
            timestamp_format="%Y-%m-%d",
        )
        round_tripped = pickle.loads(pickle.dumps(config))
        first = Orchestrator.from_config(round_tripped)
        second = Orchestrator.from_config(round_tripped)

        assert first._timestamp_format == "%Y-%m-%d"
        assert second._timestamp_format == "%Y-%m-%d"

        assert (
            first.model_store.load("Open", config_dir=tmp_path).end_date == fixed_today
        )
        assert (
            second.model_store.load("Open", config_dir=tmp_path).end_date == fixed_today
        )

        task = (
            RunSpec(
                model_name="Open",
                overrides={"start_date": date(2021, 1, 1), "lbp_lengths": [1, 3]},
                variant="pickled",
            ),
            tmp_path,
            False,
            False,
            False,
            tmp_path / "output",
            1,
            1,
            None,
        )
        assert pickle.loads(pickle.dumps(task)) == task


class TestExtractedRunBody:
    def test_direct_success_and_failure_return_records(self, tmp_path):
        orchestrator = _make_batch_cache_test_orchestrator()
        orchestrator.model_store = MagicMock()
        orchestrator.model_store.load.return_value = make_model()
        orchestrator.market_data = MagicMock()
        orchestrator.market_data.fetch.return_value = _make_fake_prices()
        _configure_fake_downstream(orchestrator)

        with patch.object(Orchestrator, "validate_frequency_compatibility"):
            success, success_paths = orchestrator._run_one_spec(
                RunSpec(model_name="compat_test"),
                None,
                False,
                False,
                False,
                tmp_path,
                1,
                2,
            )

        orchestrator.model_store.load.side_effect = ModelError("load failed")
        failure, failure_paths = orchestrator._run_one_spec(
            RunSpec(model_name="NOPE"),
            None,
            False,
            False,
            False,
            tmp_path,
            2,
            2,
        )

        assert not success.failed
        assert success_paths == []
        assert failure.failed
        assert failure.error_msg == "load failed"
        assert failure_paths == []


def test_screen_frames_extend_debug_workbook_only_when_present():
    inputs = _debug_excel_inputs()
    _, _, signals, decisions, _, _ = inputs
    signals.offensive_ranking = None
    decisions.offensive_screen = None
    names = [
        "prices",
        "returns",
        "availability",
        "dec_decisions",
        "dec_assets",
        "dec_possession",
        "alloc_weights",
        "alloc_possession",
        "alloc_assets",
        "alloc_signal_period",
        "sim_portfolio",
        "sim_returns",
    ]
    assert list(_collect_debug_sheets(*inputs)) == names
    signals.offensive_ranking = pd.DataFrame({"rank_1": ["A"]})
    decisions.offensive_screen = pd.DataFrame({"screened_out": ["A"]})
    sheets = _collect_debug_sheets(*inputs)
    assert set(sheets) == {*names, "sig_offensive_ranking", "dec_offensive_screen"}
    assert sheets["sig_offensive_ranking"] is signals.offensive_ranking
    assert sheets["dec_offensive_screen"] is decisions.offensive_screen


@pytest.mark.parametrize("workers,invalid", [(1, False), (2, False), (2, True)])
def test_publish_worker_reports(tmp_path, workers, invalid, capsys):
    from tassall.contracts import SiteRequest

    (tmp_path / "models").mkdir()
    site = SiteRequest(tmp_path, "Today", (), (("Models", "index.html"),), "index.html")
    assert pickle.loads(pickle.dumps(site)) == site
    second = "CON" if invalid else "Second"
    runs = [
        RunSpec(model_name=PARALLEL_TEST.key, display_name=name)
        for name in ("First", second)
    ]
    records = Orchestrator(
        cache_dir=tmp_path / "cache", today=date(2022, 12, 31)
    ).run_batch(
        runs,
        config_dir=Path("configs/test"),
        workers=workers,
        site=site,
        output_dir=tmp_path,
    )
    assert not records[0].failed, records[0].error_msg
    assert (tmp_path / records[0].report_file).is_file()
    assert records[1].failed == invalid, records[1].error_msg
    if invalid:
        assert records[1].report_file == ""
    else:
        assert (tmp_path / records[1].report_file).is_file()
    assert "workbook(s) written" not in capsys.readouterr().out


def test_constituent_publish_identity(tmp_path):
    from tassall.contracts import PortfolioConfig, SiteRequest, TickerConfig

    catalog = tmp_path / "sleeves.ini"
    catalog.write_text(
        "[Straße]\nstrategy: ASSET\ntickers: CASH\n[Strasse]\nstrategy: ASSET\ntickers: CASH\n"
    )
    single = tmp_path / "single.ini"
    single.write_text("[Solo]\nstrategy: ASSET\ntickers: CASH\n", encoding="utf-8")
    published = (
        (str(catalog), "Straße", "First"),
        (str(catalog), "Strasse", "Second"),
        (str(single), "Solo", "Solo"),
    )
    site = SiteRequest(
        tmp_path, "Today", published, (("Models", "index.html"),), "index.html"
    )
    orch = Orchestrator(cache_dir=tmp_path / "cache")
    for reference, expected in [
        ("straße", "First"),
        ("strasse", "Second"),
        ("single.ini", "Solo"),
    ]:
        blend = make_model()
        blend.strategy = "PORTFOLIO"
        blend.portfolio_config = PortfolioConfig([100])
        blend.tickers = [TickerConfig(reference, "MODEL")]
        (part,) = orch._published_constituents(blend, tmp_path, site)
        assert (part.reference, part.published_name) == (reference, expected)
