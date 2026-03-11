"""
fetcher.py — Fetcher: cache-aware, chain-resolving ticker data retrieval.

The Fetcher is the single point of contact between the market data registry
(data sources) and the cache. It knows about:
  - Which data source to use (resolved from TickerConfig + registry)
  - Cache read/write/staleness
  - Backfill chain traversal (recursive TickerConfig.backfill)
  - Splice assembly

It does NOT know about:
  - Date windowing (MarketData's responsibility)
  - Resampling (Indicator layer's responsibility)
  - Model structure (MarketData passes individual TickerConfig objects)

force_refresh is set at construction time (run-level decision), not
per-call, matching the --force-refresh CLI flag semantics: when set,
every ticker in the run bypasses the cache read.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from tassall.contracts import TickerConfig
from tassall.market_data.cache import CacheUtil
from tassall.market_data.splice import splice
from tassall.market_data.data_sources.base_data_source import BaseDataSource

logger = logging.getLogger(__name__)

# Default maximum cache age. Fresh enough for EOD data used in monthly/weekly
# backtesting. Override per-instantiation if needed.
DEFAULT_MAX_CACHE_AGE_HOURS = 12


class Fetcher:
    """
    Cache-aware, backfill-chain-resolving ticker data fetcher.

    Args:
        registry:       DATA_SOURCE_REGISTRY dict mapping source name → source instance.
                        Instances (not classes) are passed in so the registry can hold
                        already-constructed sources (with API keys injected).
        default_source: The model-level default data source name (e.g. "YFinance").
                        Used when TickerConfig.data_source is None.
        cache_dir:      Root directory for the CSV cache (e.g. Path("data/cache")).
        force_refresh:  If True, bypass cache reads and always fetch from source.
                        Cache writes still occur so subsequent runs benefit.
        max_cache_age_hours: Maximum acceptable cache file age before re-fetching.
    """

    def __init__(
        self,
        registry: dict[str, BaseDataSource],
        default_source: str,
        cache_dir: Path,
        force_refresh: bool = False,
        max_cache_age_hours: int = DEFAULT_MAX_CACHE_AGE_HOURS,
    ) -> None:
        self._registry = registry
        self._default_source = default_source
        self._cache_dir = cache_dir
        self._force_refresh = force_refresh
        self._max_cache_age_hours = max_cache_age_hours

        # In-memory cache: avoid fetching the same ticker twice in one run.
        # Key: (source_name, ticker). Value: normalized DataFrame.
        self._session_cache: dict[tuple[str, str], pd.DataFrame] = {}

    def fetch(self, ticker_config: TickerConfig) -> pd.DataFrame:
        """
        Fetch the full available history for a ticker, resolving any backfill chain.

        If ticker_config.backfill is set, the backfill chain is traversed
        recursively and the results are spliced into a single continuous series.

        Args:
            ticker_config: TickerConfig describing the ticker and optional chain.

        Returns:
            Normalized daily DataFrame for the full available history,
            with backfill pre-pended and ratio-adjusted where applicable.
        """
        primary = self._fetch_one(ticker_config)

        if ticker_config.backfill:
            logger.debug(
                "Backfill chain: %s ← %s",
                ticker_config.ticker,
                ticker_config.backfill.ticker,
            )
            backfill_df = self.fetch(ticker_config.backfill)  # recursive
            primary = splice(primary, backfill_df)

        return primary

    def _fetch_one(self, ticker_config: TickerConfig) -> pd.DataFrame:
        """
        Fetch a single ticker (no chain traversal) with cache logic.

        Order of precedence:
          1. Session cache (in-memory, this run only)
          2. Disk cache (if not stale and not force_refresh)
          3. Live fetch from data source → written to disk cache
        """
        source_name = ticker_config.data_source or self._default_source
        ticker = ticker_config.ticker
        session_key = (source_name, ticker)

        # 1. Session cache
        if session_key in self._session_cache:
            logger.debug("Session cache hit: %s / %s", source_name, ticker)
            return self._session_cache[session_key]

        # 2. Disk cache
        cache_path = CacheUtil.cache_path(self._cache_dir, source_name, ticker)
        if not self._force_refresh and CacheUtil.exists(cache_path):
            if not CacheUtil.is_stale(cache_path, self._max_cache_age_hours):
                logger.info("Disk cache hit: %s / %s", source_name, ticker)
                df = CacheUtil.load(cache_path)
                self._session_cache[session_key] = df
                return df
            else:
                logger.info("Disk cache stale: %s / %s — re-fetching", source_name, ticker)
        elif self._force_refresh:
            logger.info("Force refresh: %s / %s", source_name, ticker)
        else:
            logger.info("No cache: %s / %s — fetching", source_name, ticker)

        # 3. Live fetch
        source = self._resolve_source(source_name, ticker)
        df = source.fetch(ticker)

        # Write to disk cache
        CacheUtil.save(cache_path, df)

        # Store in session cache
        self._session_cache[session_key] = df

        return df

    def _resolve_source(self, source_name: str, ticker: str) -> BaseDataSource:
        """
        Look up the data source instance from the registry.

        Raises:
            ValueError: If the source name is not in the registry.
        """
        source = self._registry.get(source_name)
        if source is None:
            raise ValueError(
                f"Data source '{source_name}' is not registered. "
                f"Requested for ticker '{ticker}'. "
                f"Available sources: {sorted(self._registry.keys())}"
            )
        return source