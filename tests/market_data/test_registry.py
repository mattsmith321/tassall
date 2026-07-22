"""
tests/market_data/test_registry.py

Unit tests for tassall.market_data.build_registry() and build_fetcher().

build_registry() gates the TIINGO and FRED sources on their API-key
environment variables; YF is always present. Tracked local-file adapters are
registered with their configured data roots.
"""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from tassall.market_data import build_fetcher, build_registry
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.sources.custom_source import CustomSource
from tassall.market_data.sources.yfinance_source import YFinanceSource


class TestBuildRegistry:
    def test_private_data_dirs_are_forwarded(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        pv_dir = tmp_path / "pv"
        lzp_dir = tmp_path / "lzp"

        with patch(
            "tassall.market_data.sources.private.register_private_sources"
        ) as register:
            registry = build_registry(pv_dir=pv_dir, lzp_dir=lzp_dir)

        register.assert_called_once_with(
            registry,
            pv_dir=pv_dir,
            lzp_dir=lzp_dir,
        )

    def test_startup_plumbing_logs_at_debug(self, monkeypatch, caplog):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)

        with (
            patch("tassall.market_data.sources.private.register_private_sources"),
            caplog.at_level(logging.DEBUG, logger="tassall.market_data"),
        ):
            build_registry()

        levels = {record.getMessage(): record.levelno for record in caplog.records}
        assert levels["Private sources registered."] == logging.DEBUG
        registry_message = next(
            message
            for message in levels
            if message.startswith("SOURCE_REGISTRY built:")
        )
        assert levels[registry_message] == logging.DEBUG

    def test_yf_always_registered(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry()
        assert "YF" in registry
        assert isinstance(registry["YF"], YFinanceSource)

    def test_custom_registered_with_default_dir(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry()
        assert isinstance(registry["CUSTOM"], CustomSource)
        assert registry["CUSTOM"]._data_dir == Path("custom_data")

    def test_custom_data_dir_forwarded(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry(custom_data_dir=tmp_path / "cd")
        assert registry["CUSTOM"]._data_dir == tmp_path / "cd"

    def test_tiingo_absent_without_key(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry()
        assert "TIINGO" not in registry

    def test_fred_absent_without_key(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry()
        assert "FRED" not in registry

    def test_tiingo_registered_with_key(self, monkeypatch):
        pytest.importorskip("tiingo")
        monkeypatch.setenv("TIINGO_API_KEY", "dummy-key-for-test")
        registry = build_registry()
        assert "TIINGO" in registry
        assert registry["TIINGO"].source_frequency == "D"

    def test_fred_registered_with_key(self, monkeypatch):
        pytest.importorskip("fredapi")
        monkeypatch.setenv("FRED_API_KEY", "dummy-key-for-test")
        registry = build_registry()
        assert "FRED" in registry
        assert registry["FRED"].source_frequency == "D"


class TestBuildFetcher:
    def test_returns_configured_fetcher(self, tmp_path):
        registry = {"YF": YFinanceSource()}
        fetcher = build_fetcher(registry, cache_dir=tmp_path)
        assert isinstance(fetcher, Fetcher)

    def test_cache_dir_accepts_str(self, tmp_path):
        """build_fetcher coerces a str cache_dir to Path."""
        registry = {"YF": YFinanceSource()}
        fetcher = build_fetcher(registry, cache_dir=str(tmp_path))
        assert fetcher._cache_dir == Path(tmp_path)
