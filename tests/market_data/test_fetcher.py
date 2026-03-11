"""
tests/market_data/test_fetcher.py

Unit tests for tassall.market_data.fetcher.Fetcher.

The Fetcher orchestrates cache reads/writes and data source calls.
All external I/O (data source network calls, disk cache) is replaced with
mocks or tmp_path so tests are fast and deterministic.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pandas as pd
import pytest

from tassall.contracts import TickerConfig
from tassall.market_data.cache import CacheUtil
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.data_sources.base_data_source import BaseDataSource
from tests.conftest import make_daily_prices


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def spy_df():
    return make_daily_prices("SPY", "2015-01-02", "2023-12-29")


@pytest.fixture
def vfinx_df():
    """Backfill series that pre-dates spy_df."""
    return make_daily_prices("VFINX", "2000-01-03", "2015-06-30", start_price=50.0)


@pytest.fixture
def mock_source(spy_df):
    """A mock BaseDataSource that returns spy_df for any ticker."""
    source = MagicMock(spec=BaseDataSource)
    source.source_name = "MockSource"
    source.fetch.return_value = spy_df
    return source


@pytest.fixture
def registry(mock_source):
    return {"YFinance": mock_source}


def make_fetcher(registry, tmp_path, force_refresh=False):
    return Fetcher(
        registry=registry,
        default_source="YFinance",
        cache_dir=tmp_path,
        force_refresh=force_refresh,
    )


# ---------------------------------------------------------------------------
# Cache miss: fetches from source and writes to disk
# ---------------------------------------------------------------------------

class TestCacheMiss:

    def test_source_called_on_cache_miss(self, registry, mock_source, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY"))
        mock_source.fetch.assert_called_once_with("SPY")

    def test_cache_file_written_after_fetch(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY"))
        cache_path = CacheUtil.cache_path(tmp_path, "YFinance", "SPY")
        assert cache_path.exists()

    def test_returns_data_on_cache_miss(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY"))
        assert not result.empty
        assert "adj_close" in result.columns


# ---------------------------------------------------------------------------
# Cache hit: reads from disk, skips source
# ---------------------------------------------------------------------------

class TestCacheHit:

    def test_source_not_called_on_cache_hit(self, registry, mock_source, tmp_path, spy_df):
        # Pre-populate the cache
        cache_path = CacheUtil.cache_path(tmp_path, "YFinance", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY"))

        mock_source.fetch.assert_not_called()

    def test_returns_cached_data(self, registry, tmp_path, spy_df):
        cache_path = CacheUtil.cache_path(tmp_path, "YFinance", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY"))

        assert len(result) == len(spy_df)


# ---------------------------------------------------------------------------
# force_refresh: bypasses cache read but still writes
# ---------------------------------------------------------------------------

class TestForceRefresh:

    def test_source_called_even_with_valid_cache(self, registry, mock_source, tmp_path, spy_df):
        # Pre-populate a fresh cache
        cache_path = CacheUtil.cache_path(tmp_path, "YFinance", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path, force_refresh=True)
        fetcher.fetch(TickerConfig(ticker="SPY"))

        mock_source.fetch.assert_called_once_with("SPY")

    def test_cache_still_written_after_force_refresh(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path, force_refresh=True)
        fetcher.fetch(TickerConfig(ticker="SPY"))

        cache_path = CacheUtil.cache_path(tmp_path, "YFinance", "SPY")
        assert cache_path.exists()


# ---------------------------------------------------------------------------
# Session cache: same ticker not fetched twice in one run
# ---------------------------------------------------------------------------

class TestSessionCache:

    def test_source_called_only_once_for_duplicate_tickers(self, registry, mock_source, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY"))
        fetcher.fetch(TickerConfig(ticker="SPY"))
        mock_source.fetch.assert_called_once()

    def test_different_tickers_each_fetch_once(self, registry, mock_source, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY"))
        fetcher.fetch(TickerConfig(ticker="IEF"))
        assert mock_source.fetch.call_count == 2


# ---------------------------------------------------------------------------
# Per-ticker source override via TickerConfig.data_source
# ---------------------------------------------------------------------------

class TestPerTickerSourceOverride:

    def test_uses_ticker_config_source_over_default(self, tmp_path, spy_df):
        fred_source = MagicMock(spec=BaseDataSource)
        fred_source.source_name = "FRED"
        fred_source.fetch.return_value = spy_df

        yfinance_source = MagicMock(spec=BaseDataSource)
        yfinance_source.source_name = "YFinance"
        yfinance_source.fetch.return_value = spy_df

        registry = {"YFinance": yfinance_source, "FRED": fred_source}
        fetcher = Fetcher(
            registry=registry,
            default_source="YFinance",
            cache_dir=tmp_path,
        )

        fetcher.fetch(TickerConfig(ticker="TB3MS", data_source="FRED"))

        fred_source.fetch.assert_called_once_with("TB3MS")
        yfinance_source.fetch.assert_not_called()

    def test_unregistered_source_raises_value_error(self, registry, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        with pytest.raises(ValueError, match="not registered"):
            fetcher.fetch(TickerConfig(ticker="SPY", data_source="NonExistentSource"))


# ---------------------------------------------------------------------------
# Backfill chain: recursive resolution and splice
# ---------------------------------------------------------------------------

class TestBackfillChain:

    def test_backfill_chain_fetches_both_tickers(self, tmp_path, spy_df, vfinx_df):
        source = MagicMock(spec=BaseDataSource)
        source.source_name = "YFinance"
        source.fetch.side_effect = lambda ticker: spy_df if ticker == "SPY" else vfinx_df

        registry = {"YFinance": source}
        fetcher = Fetcher(
            registry=registry,
            default_source="YFinance",
            cache_dir=tmp_path,
        )

        config = TickerConfig(
            ticker="SPY",
            backfill=TickerConfig(ticker="VFINX"),
        )
        fetcher.fetch(config)

        called_tickers = [c.args[0] for c in source.fetch.call_args_list]
        assert "SPY" in called_tickers
        assert "VFINX" in called_tickers

    def test_backfill_extends_history(self, tmp_path, spy_df, vfinx_df):
        source = MagicMock(spec=BaseDataSource)
        source.source_name = "YFinance"
        source.fetch.side_effect = lambda ticker: spy_df if ticker == "SPY" else vfinx_df

        registry = {"YFinance": source}
        fetcher = Fetcher(
            registry=registry,
            default_source="YFinance",
            cache_dir=tmp_path,
        )

        config = TickerConfig(ticker="SPY", backfill=TickerConfig(ticker="VFINX"))
        result = fetcher.fetch(config)

        # Result should start earlier than spy_df alone
        assert result.index.min() < spy_df.index.min()

    def test_no_backfill_returns_primary_only(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY"))
        assert result.index.min() == spy_df.index.min()