"""
tassall/market_data/__init__.py

DATA_SOURCE_REGISTRY is the single mapping from source name strings to
fully-constructed BaseDataSource instances. The orchestrator builds this
registry at startup (injecting API keys from environment) and passes it
to the Fetcher.

Private sources (gitignored, never committed) can register themselves by
placing a register_private_sources() function in:
    src/tassall/market_data/sources/private/__init__.py

That file is imported opportunistically — if it doesn't exist (e.g. on a
machine without private sources), the import silently passes. No committed
code references private class names directly.

Pattern for private/__init__.py:
    from tassall.market_data.data_sources.private.my_source import MyDataSource

    def register_private_sources(registry):
        registry["MySource"] = MyDataSource()

Public re-exports for convenience:
    from tassall.market_data import MarketData, build_registry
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

    API keys are read from environment variables:
        FRED_API_KEY   — required for FREDDataSource

    Sources that don't require an API key (e.g. YFinance) are always included.
    Sources whose API key is absent are omitted with a warning — they will
    produce a clear error at fetch time if a model references them.

    Private sources are loaded opportunistically from:
        tassall.market_data.data_sources.private

    Returns:
        dict mapping source name strings to BaseDataSource instances.
    """
    registry: dict[str, BaseDataSource] = {}

    # --- Built-in sources ---

    # YFinance: no API key required
    registry["YFinance"] = YFinanceDataSource()

    # FRED: API key required
    fred_key = os.environ.get("FRED_API_KEY")
    if fred_key:
        registry["FRED"] = FREDDataSource(api_key=fred_key)
    else:
        logger.warning(
            "FRED_API_KEY not set — FREDDataSource will not be available. "
            "Set the environment variable to enable FRED data (TB3MS, DTB3, DFF, etc.)"
        )

    # --- Private sources (gitignored, optional) ---
    try:
        from tassall.market_data.data_sources.private import register_private_sources
        register_private_sources(registry)
        logger.info("Private data sources registered.")
    except ImportError:
        pass  # No private sources on this machine — that's fine

    logger.info(
        "DATA_SOURCE_REGISTRY built: %s",
        sorted(registry.keys()),
    )
    return registry


def build_fetcher(
    registry: dict[str, BaseDataSource],
    default_source: str,
    cache_dir: Path | str = Path("data/cache"),
    force_refresh: bool = False,
    max_cache_age_hours: int = 12,
) -> Fetcher:
    """
    Convenience factory: construct a Fetcher with the given registry and settings.

    Args:
        registry:           Output of build_registry().
        default_source:     Model-level default source name (e.g. "YFinance").
        cache_dir:          Root cache directory. Defaults to "data/cache".
        force_refresh:      If True, bypass disk cache reads for this run.
        max_cache_age_hours: Cache staleness threshold.

    Returns:
        Fetcher instance ready for use by MarketData.
    """
    return Fetcher(
        registry=registry,
        default_source=default_source,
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