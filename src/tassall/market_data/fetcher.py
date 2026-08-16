"""
fetcher.py — Fetcher: cache-aware, chain-resolving ticker data retrieval.

The Fetcher is the single point of contact between the market data registry
(sources) and the cache. It knows about:
  - Which source to use (read directly from TickerConfig.source)
  - Cache read/write/staleness
  - Backfill chain traversal (recursive TickerConfig.backfill)
  - Splice assembly

It does NOT know about:
  - Date windowing (MarketData's responsibility)
  - Resampling (Indicator layer's responsibility)
  - default_source fallback (resolved at parse time by ModelStore)

Every TickerConfig passed to the Fetcher has a fully resolved .source field.
There is no default_source at this layer.

force_refresh is set at construction time (run-level decision), not
per-call, matching the --force-refresh CLI flag semantics.
"""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from multiprocessing.managers import RemoteError
from pathlib import Path
from typing import Protocol

import pandas as pd

from tassall.contracts import TickerConfig
from tassall.market_data.cache import CacheUtil
from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.splice import snap_month_end_to_business_day, splice

logger = logging.getLogger(__name__)

DEFAULT_MAX_CACHE_AGE_HOURS = 12
CacheKey = tuple[str, str]


class BatchInfrastructureError(RuntimeError):
    """Raised when batch-level cross-process cache coordination fails."""


class WriteLock(Protocol):
    """Structural type shared by raw and Manager-backed process locks."""

    def acquire(self) -> bool: ...

    def release(self) -> None: ...


class Fetcher:
    """
    Cache-aware, backfill-chain-resolving ticker data fetcher.

    Args:
        registry:            SOURCE_REGISTRY dict mapping source key → source instance.
                             Keys match the SOURCE: prefix used in INI files (YF, FRED, PV, ...).
        cache_dir:           Root directory for the CSV cache (e.g. Path(".tassall_cache")).
        force_refresh:       If True, bypass cache reads and always fetch from source.
                             Cache writes still occur so subsequent runs benefit.
        max_cache_age_hours: Maximum acceptable cache file age before re-fetching.
    """

    def __init__(
        self,
        registry: dict[str, BaseSource],
        cache_dir: Path,
        force_refresh: bool = False,
        max_cache_age_hours: int = DEFAULT_MAX_CACHE_AGE_HOURS,
        write_lock: WriteLock | None = None,
        refreshed_keys: MutableMapping[CacheKey, bool] | None = None,
    ) -> None:
        self._registry = registry
        self._cache_dir = cache_dir
        self._force_refresh = force_refresh
        self._max_cache_age_hours = max_cache_age_hours
        self._write_lock = write_lock
        self._refreshed_keys = refreshed_keys

        # In-memory session cache: avoids fetching the same ticker twice in one run.
        # Key: (source_key, ticker). Value: normalized DataFrame.
        self._session_cache: dict[tuple[str, str], pd.DataFrame] = {}

    def set_write_coordination(
        self,
        write_lock: WriteLock | None,
        refreshed_keys: MutableMapping[CacheKey, bool] | None,
    ) -> None:
        """Inject batch-runtime cross-process cache write coordination."""
        self._write_lock = write_lock
        self._refreshed_keys = refreshed_keys

    def fetch(self, ticker_config: TickerConfig) -> pd.DataFrame:
        """
        Fetch the full available history for a ticker, resolving any backfill chain.

        ticker_config.source must be a registered source key. It is resolved
        at model-store parse time — the Fetcher never applies a default.

        If ticker_config.backfill is set, the chain is traversed recursively
        and results are spliced into a single continuous series.
        """
        primary = self._fetch_one(ticker_config)

        if ticker_config.backfill:
            logger.debug(
                "Backfill chain: %s ← %s",
                ticker_config.ticker,
                ticker_config.backfill.ticker,
            )
            backfill_df = self.fetch(ticker_config.backfill)  # recursive
            primary_source = self._registry[ticker_config.source]
            backfill_source = self._registry[ticker_config.backfill.source]
            primary_frequency = primary_source.frequency_for(ticker_config.ticker)
            backfill_frequency = backfill_source.frequency_for(
                ticker_config.backfill.ticker
            )
            if backfill_frequency == "ME" and primary_frequency != "ME":
                backfill_df = snap_month_end_to_business_day(backfill_df)
            primary = splice(primary, backfill_df)

        return primary

    def _fetch_one(self, ticker_config: TickerConfig) -> pd.DataFrame:
        """
        Fetch a single ticker (no chain traversal) with cache logic.

        Order of precedence:
          1. Session cache (in-memory, this run only)
          2. Disk cache (if not stale and not force_refresh)
          3. Live fetch from source → written to disk cache
        """
        source_key = ticker_config.source
        ticker = ticker_config.ticker
        session_key = (source_key, ticker)
        cache_path = CacheUtil.cache_path(self._cache_dir, source_key, ticker)

        cached = self._read_fast_cache(session_key, cache_path)
        if cached is not None:
            return cached
        self._log_cache_miss(session_key, cache_path)

        if self._write_lock is None:
            return self._fetch_and_store(ticker_config, cache_path, session_key)
        return self._fetch_with_coordination(ticker_config, cache_path, session_key)

    def _read_fast_cache(self, key: CacheKey, cache_path: Path) -> pd.DataFrame | None:
        """Return a lock-free session or fresh-disk hit, if one exists."""
        source_key, ticker = key
        if key in self._session_cache:
            logger.debug("Session cache hit: %s / %s", source_key, ticker)
            return self._session_cache[key]
        if self._force_refresh or not CacheUtil.exists(cache_path):
            return None
        if CacheUtil.is_stale(cache_path, self._max_cache_age_hours):
            return None
        logger.info("Disk cache hit: %s / %s", source_key, ticker)
        df = CacheUtil.load(cache_path)
        self._session_cache[key] = df
        return df

    def _log_cache_miss(self, key: CacheKey, cache_path: Path) -> None:
        """Log why the lock-free cache path did not return data."""
        source_key, ticker = key
        if self._force_refresh:
            logger.info("Force refresh: %s / %s", source_key, ticker)
        elif CacheUtil.exists(cache_path):
            logger.info("Disk cache stale: %s / %s - re-fetching", source_key, ticker)
        else:
            logger.info("No cache: %s / %s - fetching", source_key, ticker)

    def _fetch_with_coordination(
        self,
        ticker_config: TickerConfig,
        cache_path: Path,
        key: CacheKey,
    ) -> pd.DataFrame:
        """Double-check then populate one cache entry under the Manager lock."""
        self._acquire_write_lock()
        try:
            cached = self._read_cache_after_wait(key, cache_path)
            if cached is not None:
                return cached
            df = self._fetch_and_store(ticker_config, cache_path, key)
            if self._force_refresh:
                self._record_refreshed(key)
            return df
        finally:
            self._release_write_lock()

    def _read_cache_after_wait(
        self, key: CacheKey, cache_path: Path
    ) -> pd.DataFrame | None:
        """Return data populated by a preceding lock holder, if present."""
        if self._force_refresh:
            available = self._is_refreshed(key)
        else:
            available = CacheUtil.exists(cache_path) and not CacheUtil.is_stale(
                cache_path, self._max_cache_age_hours
            )
        if not available:
            return None
        source_key, ticker = key
        logger.info("Disk cache hit after wait: %s / %s", source_key, ticker)
        df = CacheUtil.load(cache_path)
        self._session_cache[key] = df
        return df

    def _fetch_and_store(
        self,
        ticker_config: TickerConfig,
        cache_path: Path,
        session_key: CacheKey,
    ) -> pd.DataFrame:
        """Fetch one source entry, persist it, and memoize it in this process."""
        source_key, ticker = session_key
        source = self._resolve_source(source_key, ticker)
        df = source.fetch(ticker)
        CacheUtil.save(cache_path, df)
        self._session_cache[session_key] = df
        return df

    def _acquire_write_lock(self) -> None:
        """Acquire the Manager lock, translating proxy failures only."""
        assert self._write_lock is not None
        try:
            self._write_lock.acquire()
        except (OSError, EOFError, RemoteError) as exc:
            raise BatchInfrastructureError(
                "cross-process cache write-lock acquisition failed"
            ) from exc

    def _release_write_lock(self) -> None:
        """Release the Manager lock, translating proxy failures only."""
        assert self._write_lock is not None
        try:
            self._write_lock.release()
        except (OSError, EOFError, RemoteError) as exc:
            raise BatchInfrastructureError(
                "cross-process cache write-lock release failed"
            ) from exc

    def _is_refreshed(self, key: CacheKey) -> bool:
        """Return shared force-refresh membership, translating proxy failures."""
        if self._refreshed_keys is None:
            return False
        try:
            return key in self._refreshed_keys
        except (OSError, EOFError, RemoteError) as exc:
            raise BatchInfrastructureError(
                "cross-process refreshed-key lookup failed"
            ) from exc

    def _record_refreshed(self, key: CacheKey) -> None:
        """Record force-refresh completion, translating proxy failures."""
        if self._refreshed_keys is None:
            return
        try:
            self._refreshed_keys[key] = True
        except (OSError, EOFError, RemoteError) as exc:
            raise BatchInfrastructureError(
                "cross-process refreshed-key update failed"
            ) from exc

    def _resolve_source(self, source_key: str, ticker: str) -> BaseSource:
        """
        Look up the source instance from the registry.

        Raises:
            ValueError: If the source key is not registered.
        """
        source = self._registry.get(source_key)
        if source is None:
            raise ValueError(
                f"Source '{source_key}' is not registered. "
                f"Requested for ticker '{ticker}'. "
                f"Available sources: {sorted(self._registry.keys())}"
            )
        return source
