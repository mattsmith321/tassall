"""
tassall/market_data/__init__.py

SOURCE_REGISTRY maps short source key strings to fully-constructed
BaseSource instances. Keys are the stable external contract used in
INI files as SOURCE|TICKER prefixes (e.g. "YF", "TIINGO", "FRED", "PV").

Built-in sources:
    YF     — Yahoo Finance (yfinance, no API key required)
    TIINGO — Tiingo (requires TIINGO_API_KEY env var)
    FRED   — Federal Reserve Economic Data (requires FRED_API_KEY env var)

Tracked local-file adapters register via:
    src/tassall/market_data/sources/private/__init__.py

    def register_private_sources(registry: dict, pv_dir=None, lzp_dir=None) -> None:
        registry["PV"] = PortfolioVisualizerSource()
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from tassall.market_data.fetcher import (
    BatchInfrastructureError,
    CacheKey,
    Fetcher,
    WriteLock,
)
from tassall.market_data.market_data import (
    DataCoverageError,
    MarketData,
    TradingCalendarError,
)
from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.sources.custom_source import CustomSource
from tassall.market_data.sources.fredapi_source import FredApiSource
from tassall.market_data.sources.tiingo_source import TiingoSource
from tassall.market_data.sources.yfinance_source import YFinanceSource

logger = logging.getLogger(__name__)


def build_registry(
    pv_dir: Path | None = None,
    lzp_dir: Path | None = None,
    custom_data_dir: Path | None = None,
) -> dict[str, BaseSource]:
    """
    Construct the SOURCE_REGISTRY with fully-instantiated sources.

    Registry keys are short uppercase identifiers used as SOURCE| prefixes
    in INI ticker tokens (e.g. YF|VFINX, TIINGO|VFINX, FRED|DTB3, PV|CASHX).

    Built-in sources:
        YF     — always included, no API key required
        TIINGO — included only if TIINGO_API_KEY env var is set
        FRED   — included only if FRED_API_KEY env var is set

    Local-file adapters are registered from the tracked package:
        tassall.market_data.sources.private

    Args:
        pv_dir: Optional PortfolioVisualizer data root.
        lzp_dir: Optional LazyPortfolioETF data root.
        custom_data_dir: Optional root for tracked CUSTOM return-series CSVs.

    Returns:
        dict mapping source key strings to BaseDataSource instances.
    """
    registry: dict[str, BaseSource] = {}

    # YF: no API key required
    registry["YF"] = YFinanceSource()

    # CUSTOM: tracked local-file loader for our own committed return series.
    # No API key; not proprietary, so registered here rather than as a private source.
    registry["CUSTOM"] = (
        CustomSource()
        if custom_data_dir is None
        else CustomSource(data_dir=custom_data_dir)
    )

    # TIINGO: API key required
    tiingo_key = os.environ.get("TIINGO_API_KEY")
    if tiingo_key:
        registry["TIINGO"] = TiingoSource(api_key=tiingo_key)
    else:
        logger.warning(
            "TIINGO_API_KEY not set — Tiingo source unavailable. "
            "Set the environment variable to enable Tiingo data. "
            "Free keys available at https://www.tiingo.com."
        )

    # FRED: API key required
    fred_key = os.environ.get("FRED_API_KEY")
    if fred_key:
        registry["FRED"] = FredApiSource(api_key=fred_key)
    else:
        logger.warning(
            "FRED_API_KEY not set — FRED source unavailable. "
            "Set the environment variable to enable FRED data (DTB3, TB3MS, DFF, etc.)"
        )

    # The package is tracked. Keep the narrow missing-package fallback for
    # installations that omit it, but never hide defects inside the package.
    try:
        from tassall.market_data.sources.private import register_private_sources

        register_private_sources(registry, pv_dir=pv_dir, lzp_dir=lzp_dir)
        logger.debug("Private sources registered.")
    except ModuleNotFoundError as exc:
        if exc.name != "tassall.market_data.sources.private":
            raise

    logger.debug("SOURCE_REGISTRY built: %s", sorted(registry.keys()))
    return registry


def build_fetcher(
    registry: dict[str, BaseSource],
    cache_dir: Path | str = Path(".tassall_cache"),
    force_refresh: bool = False,
    max_cache_age_hours: int = 12,
) -> Fetcher:
    """
    Convenience factory: construct a Fetcher with the given registry and settings.

    Note: default_source is no longer a Fetcher constructor argument.
    Every TickerConfig.source is resolved at model-store parse time, so
    the Fetcher always has an explicit source per ticker.

    Args:
        registry:            Output of build_registry().
        cache_dir:           Root cache directory. Defaults to ".tassall_cache".
        force_refresh:       If True, bypass disk cache reads for this run.
        max_cache_age_hours: Cache staleness threshold.

    Returns:
        Fetcher instance ready for use by MarketData.
    """
    return Fetcher(
        registry=registry,
        cache_dir=Path(cache_dir),
        force_refresh=force_refresh,
        max_cache_age_hours=max_cache_age_hours,
    )


__all__ = [
    "MarketData",
    "DataCoverageError",
    "TradingCalendarError",
    "build_registry",
    "build_fetcher",
    "BaseSource",
    "BatchInfrastructureError",
    "CacheKey",
    "WriteLock",
]
