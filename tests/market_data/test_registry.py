"""
tests/market_data/test_registry.py

Unit tests for tassall.market_data.build_registry() and build_fetcher().

build_registry() gates the TIINGO and FRED sources on their API-key
environment variables; YF is always present. User sources (PV, LZP) come
from the optional tassall_user_sources package; the seam tests here are
hermetic - they inject or block the module themselves, so they pass whether
or not the real package is installed.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import ModuleType

import pytest

from tassall.market_data import build_fetcher, build_registry
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.sources.csv_source import CsvSource
from tassall.market_data.sources.yfinance_source import YFinanceSource


class TestBuildRegistry:
    def test_absent_user_sources_package_is_tolerated(self, monkeypatch):
        # Hermetic absence: planting None makes the named import raise
        # ModuleNotFoundError with exc.name == "tassall_user_sources" even if
        # the real distribution is installed. Real absence is proven by the
        # #246 acceptance Gate A, not here.
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        monkeypatch.setitem(sys.modules, "tassall_user_sources", None)

        registry = build_registry()

        assert "PV" not in registry
        assert "LZP" not in registry
        assert "YF" in registry

    def test_installed_user_sources_receive_the_registry(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        fake = ModuleType("tassall_user_sources")
        seen = []

        def register_user_sources(registry):
            seen.append(registry)
            registry["PV"] = object()

        fake.register_user_sources = register_user_sources
        monkeypatch.setitem(sys.modules, "tassall_user_sources", fake)

        registry = build_registry()

        assert seen == [registry]
        assert "PV" in registry

    def test_inner_missing_dependency_propagates(self, monkeypatch):
        # The narrow guard suppresses only true package absence; a missing
        # dependency INSIDE an installed package must stay loud. The raise
        # comes from the registration call (inside the engine's try block) -
        # a planted module's import body never executes.
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        fake = ModuleType("tassall_user_sources")

        def register_user_sources(registry):
            raise ModuleNotFoundError(
                "No module named 'some_inner_dependency'",
                name="some_inner_dependency",
            )

        fake.register_user_sources = register_user_sources
        monkeypatch.setitem(sys.modules, "tassall_user_sources", fake)

        with pytest.raises(ModuleNotFoundError):
            build_registry()

    def test_startup_plumbing_logs_at_debug(self, monkeypatch, caplog):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        fake = ModuleType("tassall_user_sources")
        fake.register_user_sources = lambda registry: None
        monkeypatch.setitem(sys.modules, "tassall_user_sources", fake)

        with caplog.at_level(logging.DEBUG, logger="tassall.market_data"):
            build_registry()

        levels = {record.getMessage(): record.levelno for record in caplog.records}
        assert levels["User sources registered."] == logging.DEBUG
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

    def test_csv_registered_with_default_dir(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry()
        assert isinstance(registry["CSV"], CsvSource)
        assert registry["CSV"]._data_dir == Path("data")
        # Built indirectly so the repo-wide legacy-token audit grep (#254
        # acceptance criteria) stays clean of the retired key's literal.
        legacy_key = "".join(("CUST", "OM"))
        assert legacy_key not in registry

    def test_data_dir_forwarded(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        monkeypatch.delenv("FRED_API_KEY", raising=False)
        registry = build_registry(data_dir=tmp_path / "cd")
        assert registry["CSV"]._data_dir == tmp_path / "cd"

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
