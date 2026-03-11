"""
tassall/market_data/__init__.py

DATA_SOURCE_REGISTRY maps short source key strings to fully-constructed
BaseDataSource instances. Keys are the stable external contract used in
INI files as SOURCE:TICKER prefixes (e.g. "YF", "FRED", "PV").

Built-in sources:
    YF    — Yahoo Finance (yfinance, no API key required)
    FRED  — Federal Reserve Economic Data (requires FRED_API_KEY env var)

Private sources (gitignored) register via:
    src/tassall/market_data/data_sources/private/__init__.py

    def register_private_sources(registry: dict) -> None:
        registry["PV"] = PortfolioVisualizerDataSource()
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from tassall.market_data.data_sources.base_data_source import BaseDataSource
from tassall.market_data.data_sources.yfinance_data_source import YFinanceDataSource
from tassall.market_data.data_sources.fred_data_source import FREDDataSource
from tassall.market_data.fetcher import Fetcher
from tassall.market_data.market_data import MarketData

logger = logging.getLogger(__name__)


def build_registry() -> dict[str, BaseDataSource]:
    """
    Construct the DATA_SOURCE_REGISTRY with fully-instantiated data sources.

    Registry keys are short uppercase identifiers used as SOURCE: prefixes
    in INI ticker tokens (e.g. YF:VFINX, FRED:DTB3, PV:CASH).

    Built-in sources:
        YF    — always included, no API key required
        FRED  — included only if FRED_API_KEY env var is set

    Private sources are loaded opportunistically from:
        tassall.market_data.data_sources.private

    Returns:
        dict mapping source key strings to BaseDataSource instances.
    """
    registry: dict[str, BaseDataSource] = {}

    # YF: no API key required
    registry["YF"] = YFinanceDataSource()

    # FRED: API key required
    fred_key = os.environ.get("FRED_API_KEY")
    if fred_key:
        registry["FRED"] = FREDDataSource(api_key=fred_key)
    else:
        logger.warning(
            "FRED_API_KEY not set — FRED source unavailable. "
            "Set the environment variable to enable FRED data (DTB3, TB3MS, DFF, etc.)"
        )

    # Private sources (gitignored, optional)
    try:
        from tassall.market_data.data_sources.private import register_private_sources
        register_private_sources(registry)
        logger.info("Private data sources registered.")
    except ImportError:
        pass  # No private sources on this machine — that's fine

    logger.info("DATA_SOURCE_REGISTRY built: %s", sorted(registry.keys()))
    return registry


def build_fetcher(
    registry: dict[str, BaseDataSource],
    cache_dir: Path | str = Path("data/cache"),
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
        cache_dir:           Root cache directory. Defaults to "data/cache".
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
    "build_registry",
    "build_fetcher",
    "BaseDataSource",
]