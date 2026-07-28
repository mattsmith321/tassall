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
from pathlib import Path

import pandas as pd

from tassall.contracts import TickerConfig
from tassall.market_data.cache import CacheUtil
from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.splice import snap_month_end_to_business_day, splice

logger = logging.getLogger(__name__)

DEFAULT_MAX_CACHE_AGE_HOURS = 12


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
    ) -> None:
        self._registry = registry
        self._cache_dir = cache_dir
        self._force_refresh = force_refresh
        self._max_cache_age_hours = max_cache_age_hours

        # In-memory session cache: avoids fetching the same ticker twice in one run.
        # Key: (source_key, ticker). Value: normalized DataFrame.
        self._session_cache: dict[tuple[str, str], pd.DataFrame] = {}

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

        # 1. Session cache
        if session_key in self._session_cache:
            logger.debug("Session cache hit: %s / %s", source_key, ticker)
            return self._session_cache[session_key]

        # 2. Disk cache
        cache_path = CacheUtil.cache_path(self._cache_dir, source_key, ticker)
        if not self._force_refresh and CacheUtil.exists(cache_path):
            if not CacheUtil.is_stale(cache_path, self._max_cache_age_hours):
                logger.info("Disk cache hit: %s / %s", source_key, ticker)
                df = CacheUtil.load(cache_path)
                self._session_cache[session_key] = df
                return df
            else:
                logger.info(
                    "Disk cache stale: %s / %s — re-fetching", source_key, ticker
                )
        elif self._force_refresh:
            logger.info("Force refresh: %s / %s", source_key, ticker)
        else:
            logger.info("No cache: %s / %s — fetching", source_key, ticker)

        # 3. Live fetch
        source = self._resolve_source(source_key, ticker)
        df = source.fetch(ticker)

        CacheUtil.save(cache_path, df)
        self._session_cache[session_key] = df

        return df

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
