"""Tests for the optional Norgate Data source and registry seam."""

from __future__ import annotations

import logging
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest

from tassall.market_data import build_registry
from tassall.market_data.cache import CacheUtil
from tassall.market_data.sources.norgate_source import NorgateDataSource
from tassall.model_store.model_store import ModelStore


@pytest.fixture(autouse=True)
def isolate_registry_dependencies(monkeypatch):
    """Keep registry tests independent of credentials and user-source installs."""
    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setitem(sys.modules, "tassall_user_sources", None)


@pytest.fixture
def norgate_module(monkeypatch):
    """Install a complete in-memory norgatedata stand-in for one test."""
    module = ModuleType("norgatedata")
    module.StockPriceAdjustmentType = SimpleNamespace(TOTALRETURN=object())
    module.PaddingType = SimpleNamespace(NONE=object())
    module.status = Mock(return_value=True)
    module.price_timeseries = Mock()
    monkeypatch.setitem(sys.modules, "norgatedata", module)
    return module


def make_price_frame(*, stock_columns: bool = True) -> pd.DataFrame:
    """Return a small raw Norgate-style daily frame."""
    dates = pd.to_datetime(["2020-01-02", "2020-01-03"])
    data = {
        "Open": [100.0, 101.0],
        "High": [102.0, 103.0],
        "Low": [99.0, 100.0],
        "Close": [101.0, 102.0],
    }
    if stock_columns:
        data.update(
            {
                "Volume": [1000.0, 1100.0],
                "Turnover": [100_000.0, 112_200.0],
                "Unadjusted Close": [50.5, 51.0],
                "Dividend": [0.0, 0.25],
            }
        )
    return pd.DataFrame(data, index=dates)


class TestRegistry:
    def test_absent_package_is_tolerated_without_import(self, monkeypatch, caplog):
        monkeypatch.setattr(
            "tassall.market_data.importlib.util.find_spec",
            lambda name: None if name == "norgatedata" else object(),
        )
        monkeypatch.delitem(sys.modules, "norgatedata", raising=False)

        with caplog.at_level(logging.WARNING, logger="tassall.market_data"):
            registry = build_registry()

        assert "ND" not in registry
        assert "norgatedata" not in sys.modules
        assert "norgatedata not installed" in caplog.text

    def test_present_package_registers_without_import(self, monkeypatch):
        monkeypatch.setattr(
            "tassall.market_data.importlib.util.find_spec",
            lambda name: object() if name == "norgatedata" else None,
        )
        monkeypatch.delitem(sys.modules, "norgatedata", raising=False)

        registry = build_registry()

        assert isinstance(registry["ND"], NorgateDataSource)
        assert "norgatedata" not in sys.modules

    def test_present_package_imports_on_first_fetch(self, monkeypatch, norgate_module):
        monkeypatch.setattr(
            "tassall.market_data.importlib.util.find_spec",
            lambda name: object() if name == "norgatedata" else None,
        )
        norgate_module.price_timeseries.return_value = make_price_frame()

        registry = build_registry()

        assert isinstance(registry["ND"], NorgateDataSource)
        assert registry["ND"].frequency_for("SPY") == "D"
        result = registry["ND"].fetch("SPY")
        norgate_module.status.assert_called_once_with()
        norgate_module.price_timeseries.assert_called_once()
        assert np.allclose(result["adj_close"], [101.0, 102.0])


class TestFetch:
    def test_stock_columns_are_normalized(self, norgate_module):
        norgate_module.price_timeseries.return_value = make_price_frame()

        result = NorgateDataSource().fetch("SPY")

        assert list(result.columns) == NorgateDataSource.COLUMN_ORDER
        assert np.allclose(result["close"], result["adj_close"])
        assert np.allclose(result["unadjusted_close"], [50.5, 51.0])
        assert np.allclose(result["dividend"], [0.0, 0.25])
        assert "Turnover" not in result.columns

    def test_missing_index_columns_are_filled(self, norgate_module):
        norgate_module.price_timeseries.return_value = make_price_frame(
            stock_columns=False
        )

        result = NorgateDataSource().fetch("$SPX")

        assert result["volume"].isna().all()
        assert result["unadjusted_close"].isna().all()
        assert result["dividend"].isna().all()

    def test_ndu_not_running_fails_before_fetch(self, norgate_module):
        norgate_module.status.return_value = False
        source = NorgateDataSource()

        with pytest.raises(RuntimeError, match=r"\(NDU\) is not running"):
            source.fetch("SPY")

        norgate_module.price_timeseries.assert_not_called()

    @pytest.mark.parametrize(
        "raw_result",
        [None, pd.DataFrame()],
        ids=["none", "empty"],
    )
    def test_no_data_names_ticker(self, norgate_module, raw_result):
        norgate_module.price_timeseries.return_value = raw_result

        with pytest.raises(
            ValueError, match="Norgate returned no data for ticker 'BAD'"
        ):
            NorgateDataSource().fetch("BAD")

    def test_fetch_call_contract(self, norgate_module):
        norgate_module.price_timeseries.return_value = make_price_frame(
            stock_columns=False
        )

        NorgateDataSource().fetch("SPY")

        norgate_module.price_timeseries.assert_called_once_with(
            "SPY",
            stock_price_adjustment_setting=(
                norgate_module.StockPriceAdjustmentType.TOTALRETURN
            ),
            padding_setting=norgate_module.PaddingType.NONE,
            interval="D",
            timeseriesformat="pandas-dataframe",
        )

    def test_bare_value_error_names_ticker_and_preserves_cause(self, norgate_module):
        original = ValueError()
        norgate_module.price_timeseries.side_effect = original

        with pytest.raises(
            ValueError, match="Norgate returned no data for ticker 'UNKNOWN'"
        ) as exc_info:
            NorgateDataSource().fetch("UNKNOWN")

        assert exc_info.value.__cause__ is original

    def test_system_exit_becomes_ndu_runtime_error(self, norgate_module):
        original = SystemExit()
        norgate_module.price_timeseries.side_effect = original

        with pytest.raises(RuntimeError, match=r"\(NDU\) is not running") as exc_info:
            NorgateDataSource().fetch("SPY")

        assert exc_info.value.__cause__ is original


def test_dollar_symbol_parser_and_cache_round_trip(tmp_path):
    config = ModelStore()._parse_ticker("ND|$SPX", "YF")
    assert config.source == "ND"
    assert config.ticker == "$SPX"

    path = CacheUtil.cache_path(tmp_path, config.source, config.ticker)
    assert path.name == "$SPX.csv"
    frame = pd.DataFrame(
        {"ticker": ["$SPX"], "adj_close": [100.0]},
        index=pd.DatetimeIndex(["2020-01-02"], name="date"),
    )

    CacheUtil.save(path, frame)
    loaded = CacheUtil.load(path)

    assert path.exists()
    assert loaded.index.equals(frame.index)
    assert np.allclose(loaded["adj_close"], frame["adj_close"])
