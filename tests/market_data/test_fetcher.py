"""
tests/market_data/test_fetcher.py

Unit tests for tassall.market_data.fetcher.Fetcher.

The Fetcher orchestrates cache reads/writes and source calls.
All external I/O (source network calls, disk cache) is replaced with
mocks or tmp_path so tests are fast and deterministic.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from tassall.contracts import TickerConfig
from tassall.market_data.cache import CacheUtil
from tassall.market_data.fetcher import BatchInfrastructureError, Fetcher
from tassall.market_data.sources.base_source import BaseSource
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
    source = MagicMock(spec=BaseSource)
    source.source_name = "MockSource"
    source.fetch.return_value = spy_df
    return source


@pytest.fixture
def registry(mock_source):
    return {"YF": mock_source}


def make_fetcher(registry, tmp_path, force_refresh=False):
    return Fetcher(
        registry=registry,
        cache_dir=tmp_path,
        force_refresh=force_refresh,
    )


def make_frequency_source(df, frequency):
    source = MagicMock(spec=BaseSource)
    source.source_frequency = frequency
    source.frequency_for.return_value = frequency
    source.fetch.return_value = df
    return source


class TestCacheOutcomeLogging:
    def test_no_cache_logs_at_info(self, registry, tmp_path, caplog):
        fetcher = make_fetcher(registry, tmp_path)
        with caplog.at_level(logging.INFO, logger="tassall.market_data.fetcher"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert any(
            record.levelno == logging.INFO and "No cache:" in record.getMessage()
            for record in caplog.records
        )

    def test_disk_cache_hit_logs_at_info(self, registry, tmp_path, spy_df, caplog):
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)
        fetcher = make_fetcher(registry, tmp_path)
        with caplog.at_level(logging.INFO, logger="tassall.market_data.fetcher"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert any(
            record.levelno == logging.INFO and "Disk cache hit:" in record.getMessage()
            for record in caplog.records
        )

    def test_disk_cache_stale_logs_at_info(
        self,
        registry,
        tmp_path,
        spy_df,
        caplog,
    ):
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)
        old_time = (datetime.now() - timedelta(hours=25)).timestamp()
        os.utime(cache_path, (old_time, old_time))
        fetcher = make_fetcher(registry, tmp_path)
        with caplog.at_level(logging.INFO, logger="tassall.market_data.fetcher"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert any(
            record.levelno == logging.INFO
            and "Disk cache stale:" in record.getMessage()
            for record in caplog.records
        )

    def test_force_refresh_logs_at_info(self, registry, tmp_path, caplog):
        fetcher = make_fetcher(registry, tmp_path, force_refresh=True)
        with caplog.at_level(logging.INFO, logger="tassall.market_data.fetcher"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert any(
            record.levelno == logging.INFO and "Force refresh:" in record.getMessage()
            for record in caplog.records
        )


# ---------------------------------------------------------------------------
# Cache miss: fetches from source and writes to disk
# ---------------------------------------------------------------------------


class TestCacheMiss:
    def test_source_called_on_cache_miss(self, registry, mock_source, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        mock_source.fetch.assert_called_once_with("SPY")

    def test_cache_file_written_after_fetch(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        assert cache_path.exists()

    def test_returns_data_on_cache_miss(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert not result.empty
        assert "adj_close" in result.columns


# ---------------------------------------------------------------------------
# Cache hit: reads from disk, skips source
# ---------------------------------------------------------------------------


class TestCacheHit:
    def test_source_not_called_on_cache_hit(
        self, registry, mock_source, tmp_path, spy_df
    ):
        # Pre-populate the cache
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_not_called()

    def test_returns_cached_data(self, registry, tmp_path, spy_df):
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        assert len(result) == len(spy_df)


# ---------------------------------------------------------------------------
# Stale cache: older than max_cache_age_hours → re-fetch and rewrite
# ---------------------------------------------------------------------------


class TestStaleCache:
    def _backdate(self, path, hours: int) -> None:
        old_time = (datetime.now() - timedelta(hours=hours)).timestamp()
        os.utime(path, (old_time, old_time))

    def test_stale_cache_refetches_from_source(
        self, registry, mock_source, tmp_path, spy_df
    ):
        """A cache file older than max_cache_age_hours must not be served."""
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)
        self._backdate(cache_path, hours=25)  # default max age is 12h

        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_called_once_with("SPY")

    def test_stale_cache_file_rewritten(self, registry, tmp_path, spy_df):
        """After a stale re-fetch the cache file must be fresh again."""
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)
        self._backdate(cache_path, hours=25)

        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        assert not CacheUtil.is_stale(cache_path, max_age_hours=12)

    def test_custom_max_age_respected(self, registry, mock_source, tmp_path, spy_df):
        """A 2-hour-old file is stale when max_cache_age_hours=1."""
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)
        self._backdate(cache_path, hours=2)

        fetcher = Fetcher(registry=registry, cache_dir=tmp_path, max_cache_age_hours=1)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_called_once_with("SPY")


# ---------------------------------------------------------------------------
# force_refresh: bypasses cache read but still writes
# ---------------------------------------------------------------------------


class TestForceRefresh:
    def test_source_called_even_with_valid_cache(
        self, registry, mock_source, tmp_path, spy_df
    ):
        # Pre-populate a fresh cache
        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(cache_path, spy_df)

        fetcher = make_fetcher(registry, tmp_path, force_refresh=True)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_called_once_with("SPY")

    def test_cache_still_written_after_force_refresh(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path, force_refresh=True)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        cache_path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        assert cache_path.exists()


# ---------------------------------------------------------------------------
# Session cache: same ticker not fetched twice in one run
# ---------------------------------------------------------------------------


class TestSessionCache:
    def test_source_called_only_once_for_duplicate_tickers(
        self, registry, mock_source, tmp_path
    ):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        mock_source.fetch.assert_called_once()

    def test_different_tickers_each_fetch_once(self, registry, mock_source, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        fetcher.fetch(TickerConfig(ticker="IEF", source="YF"))
        assert mock_source.fetch.call_count == 2

    def test_same_ticker_different_sources_fetched_separately(self, tmp_path, spy_df):
        """Session cache keys on (source, ticker) — same symbol from two
        sources is two distinct fetches."""
        yf_source = MagicMock(spec=BaseSource)
        yf_source.source_name = "YF"
        yf_source.fetch.return_value = spy_df

        pv_source = MagicMock(spec=BaseSource)
        pv_source.source_name = "PV"
        pv_source.fetch.return_value = spy_df

        fetcher = Fetcher(
            registry={"YF": yf_source, "PV": pv_source}, cache_dir=tmp_path
        )
        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        fetcher.fetch(TickerConfig(ticker="SPY", source="PV"))

        yf_source.fetch.assert_called_once_with("SPY")
        pv_source.fetch.assert_called_once_with("SPY")


class TestWriteCoordination:
    def test_cold_entry_is_populated_once_across_fetchers(
        self, registry, mock_source, tmp_path
    ):
        lock = MagicMock()
        lock.acquire.return_value = True
        first = Fetcher(registry, tmp_path, write_lock=lock)
        second = Fetcher(registry, tmp_path, write_lock=lock)

        first.fetch(TickerConfig(ticker="SPY", source="YF"))
        second.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_called_once_with("SPY")
        lock.acquire.assert_called_once_with()
        lock.release.assert_called_once_with()

    def test_warm_entry_does_not_acquire_lock(
        self, registry, mock_source, tmp_path, spy_df
    ):
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, spy_df)
        lock = MagicMock()
        fetcher = Fetcher(registry, tmp_path, write_lock=lock)

        fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        lock.acquire.assert_not_called()
        mock_source.fetch.assert_not_called()

    def test_force_refresh_uses_shared_dict_as_set(
        self, registry, mock_source, tmp_path
    ):
        lock = MagicMock()
        lock.acquire.return_value = True
        refreshed: dict[tuple[str, str], bool] = {}
        first = Fetcher(
            registry,
            tmp_path,
            force_refresh=True,
            write_lock=lock,
            refreshed_keys=refreshed,
        )
        second = Fetcher(
            registry,
            tmp_path,
            force_refresh=True,
            write_lock=lock,
            refreshed_keys=refreshed,
        )

        first.fetch(TickerConfig(ticker="SPY", source="YF"))
        second.fetch(TickerConfig(ticker="SPY", source="YF"))

        mock_source.fetch.assert_called_once_with("SPY")
        assert refreshed == {("YF", "SPY"): True}

    def test_save_failure_records_no_marker_and_later_fetch_retries(
        self, registry, mock_source, tmp_path
    ):
        lock = MagicMock()
        lock.acquire.return_value = True
        refreshed: dict[tuple[str, str], bool] = {}
        first = Fetcher(
            registry,
            tmp_path,
            force_refresh=True,
            write_lock=lock,
            refreshed_keys=refreshed,
        )
        second = Fetcher(
            registry,
            tmp_path,
            force_refresh=True,
            write_lock=lock,
            refreshed_keys=refreshed,
        )
        real_save = CacheUtil.save
        calls = 0

        def fail_once(path, df):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError("synthetic save failure")
            real_save(path, df)

        with patch.object(CacheUtil, "save", side_effect=fail_once):
            with pytest.raises(OSError, match="synthetic save failure"):
                first.fetch(TickerConfig(ticker="SPY", source="YF"))
            assert refreshed == {}
            second.fetch(TickerConfig(ticker="SPY", source="YF"))

        assert mock_source.fetch.call_count == 2
        assert refreshed == {("YF", "SPY"): True}

    def test_proxy_file_not_found_is_batch_infrastructure_error(
        self, registry, tmp_path
    ):
        lock = MagicMock()
        lock.acquire.side_effect = FileNotFoundError("manager pipe missing")
        fetcher = Fetcher(registry, tmp_path, write_lock=lock)

        with pytest.raises(BatchInfrastructureError, match="acquisition failed"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

    def test_source_connection_error_remains_ordinary(self, registry, tmp_path):
        lock = MagicMock()
        lock.acquire.return_value = True
        registry["YF"].fetch.side_effect = ConnectionError("source offline")
        fetcher = Fetcher(registry, tmp_path, write_lock=lock)

        with pytest.raises(ConnectionError, match="source offline"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))

        lock.release.assert_called_once_with()


# ---------------------------------------------------------------------------
# Per-ticker source override via TickerConfig.source
# ---------------------------------------------------------------------------


class TestPerTickerSourceOverride:
    def test_uses_ticker_config_source_over_default(self, tmp_path, spy_df):
        fred_source = MagicMock(spec=BaseSource)
        fred_source.source_name = "FRED"
        fred_source.fetch.return_value = spy_df

        yfinance_source = MagicMock(spec=BaseSource)
        yfinance_source.source_name = "YF"
        yfinance_source.fetch.return_value = spy_df

        registry = {"YF": yfinance_source, "FRED": fred_source}
        fetcher = Fetcher(
            registry=registry,
            cache_dir=tmp_path,
        )

        fetcher.fetch(TickerConfig(ticker="TB3MS", source="FRED"))

        fred_source.fetch.assert_called_once_with("TB3MS")
        yfinance_source.fetch.assert_not_called()

    def test_unregistered_source_raises_value_error(self, registry, tmp_path):
        fetcher = make_fetcher(registry, tmp_path)
        with pytest.raises(ValueError, match="not registered"):
            fetcher.fetch(TickerConfig(ticker="SPY", source="NonExistentSource"))


# ---------------------------------------------------------------------------
# Backfill chain: recursive resolution and splice
# ---------------------------------------------------------------------------


class TestBackfillChain:
    def test_backfill_chain_fetches_both_tickers(self, tmp_path, spy_df, vfinx_df):
        source = MagicMock(spec=BaseSource)
        source.source_name = "YF"
        source.fetch.side_effect = lambda ticker: (
            spy_df if ticker == "SPY" else vfinx_df
        )

        registry = {"YF": source}
        fetcher = Fetcher(
            registry=registry,
            cache_dir=tmp_path,
        )

        config = TickerConfig(
            ticker="SPY",
            source="YF",
            backfill=TickerConfig(ticker="VFINX", source="YF"),
        )
        fetcher.fetch(config)

        called_tickers = [c.args[0] for c in source.fetch.call_args_list]
        assert "SPY" in called_tickers
        assert "VFINX" in called_tickers

    def test_backfill_extends_history(self, tmp_path, spy_df, vfinx_df):
        source = MagicMock(spec=BaseSource)
        source.source_name = "YF"
        source.fetch.side_effect = lambda ticker: (
            spy_df if ticker == "SPY" else vfinx_df
        )

        registry = {"YF": source}
        fetcher = Fetcher(
            registry=registry,
            cache_dir=tmp_path,
        )

        config = TickerConfig(
            ticker="SPY",
            source="YF",
            backfill=TickerConfig(ticker="VFINX", source="YF"),
        )
        result = fetcher.fetch(config)

        # Result should start earlier than spy_df alone
        assert result.index.min() < spy_df.index.min()

    def test_no_backfill_returns_primary_only(self, registry, tmp_path, spy_df):
        fetcher = make_fetcher(registry, tmp_path)
        result = fetcher.fetch(TickerConfig(ticker="SPY", source="YF"))
        assert result.index.min() == spy_df.index.min()

    def test_multi_level_chain_resolves_recursively(self, tmp_path, spy_df, vfinx_df):
        """A three-link chain (SPY ← VFINX ← OLDFUND) fetches all three and
        extends history to the oldest link."""
        oldfund_df = make_daily_prices(
            "OLDFUND", "1990-01-02", "2000-06-30", start_price=20.0
        )
        series = {"SPY": spy_df, "VFINX": vfinx_df, "OLDFUND": oldfund_df}

        source = MagicMock(spec=BaseSource)
        source.source_name = "YF"
        source.fetch.side_effect = lambda ticker: series[ticker]

        fetcher = Fetcher(registry={"YF": source}, cache_dir=tmp_path)
        config = TickerConfig(
            ticker="SPY",
            source="YF",
            backfill=TickerConfig(
                ticker="VFINX",
                source="YF",
                backfill=TickerConfig(ticker="OLDFUND", source="YF"),
            ),
        )
        result = fetcher.fetch(config)

        called = [c.args[0] for c in source.fetch.call_args_list]
        assert set(called) == {"SPY", "VFINX", "OLDFUND"}
        assert result.index.min() == oldfund_df.index.min()
        assert result.index.is_unique


class TestMonthlyBackfillNormalization:
    @pytest.fixture
    def monthly_backfill(self):
        return pd.DataFrame(
            {
                "ticker": ["MONTHLY", "MONTHLY"],
                "adj_close": [90.0, 100.0],
            },
            index=pd.DatetimeIndex(
                ["1952-05-31", "1952-06-30"],
                name="date",
            ),
        )

    def test_monthly_backfill_snaps_when_primary_is_daily(
        self, tmp_path, monthly_backfill
    ):
        daily_primary = make_daily_prices(
            "PRIMARY", "1952-06-30", "1952-07-03", start_price=100.0
        )
        registry = {
            "DAILY": make_frequency_source(daily_primary, "D"),
            "MONTHLY": make_frequency_source(monthly_backfill, "ME"),
        }
        config = TickerConfig(
            ticker="PRIMARY",
            source="DAILY",
            backfill=TickerConfig(ticker="MONTHLY", source="MONTHLY"),
        )

        result = make_fetcher(registry, tmp_path).fetch(config)
        backfill_tail = result[result.index < daily_primary.index.min()]

        assert backfill_tail.index.tolist() == [pd.Timestamp("1952-05-30")]
        assert (backfill_tail.index.dayofweek < 5).all()

    def test_monthly_backfill_is_unchanged_when_primary_is_monthly(
        self, tmp_path, monthly_backfill
    ):
        monthly_primary = monthly_backfill.loc[["1952-06-30"]].copy()
        monthly_primary["ticker"] = "PRIMARY"
        registry = {
            "PRIMARY": make_frequency_source(monthly_primary, "ME"),
            "MONTHLY": make_frequency_source(monthly_backfill, "ME"),
        }
        config = TickerConfig(
            ticker="PRIMARY",
            source="PRIMARY",
            backfill=TickerConfig(ticker="MONTHLY", source="MONTHLY"),
        )

        result = make_fetcher(registry, tmp_path).fetch(config)
        backfill_tail = result[result.index < monthly_primary.index.min()]
        original_tail = monthly_backfill[
            monthly_backfill.index < monthly_primary.index.min()
        ]

        pd.testing.assert_index_equal(backfill_tail.index, original_tail.index)
