"""
tassall/market_data/__init__.py

SOURCE_REGISTRY maps short source key strings to fully-constructed
BaseSource instances. Keys are the stable external contract used in
INI files as SOURCE|TICKER prefixes (e.g. "YF", "TIINGO", "FRED", "PV").

Built-in sources:
    YF     — Yahoo Finance (yfinance, no API key required)
    TIINGO — Tiingo (requires TIINGO_API_KEY env var)
    FRED   — Federal Reserve Economic Data (requires FRED_API_KEY env var)
    ND     - Norgate Data (optional norgatedata package and local NDU app)

Optional user sources (PV, LZP) register via the separately installed
``tassall_user_sources`` package (lives in the tassall-lab workspace):

    def register_user_sources(registry: dict) -> None:
        registry["PV"] = PortfolioVisualizerSource()

Each user source resolves its own data dir from its registry KEY
(``data/<KEY>`` relative to CWD, ``TASSALL_<KEY>_DIR`` to override); the
engine passes nothing but the registry. Absence of the package simply means
those source keys do not resolve.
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
from tassall.market_data.sources.csv_source import CsvSource
from tassall.market_data.sources.fredapi_source import FredApiSource
from tassall.market_data.sources.norgate_source import NorgateDataSource
from tassall.market_data.sources.tiingo_source import TiingoSource
from tassall.market_data.sources.yfinance_source import YFinanceSource

logger = logging.getLogger(__name__)


def build_registry(
    data_dir: Path | None = None,
) -> dict[str, BaseSource]:
    """
    Construct the SOURCE_REGISTRY with fully-instantiated sources.

    Registry keys are short uppercase identifiers used as SOURCE| prefixes
    in INI ticker tokens (e.g. YF|VFINX, TIINGO|VFINX, FRED|DTB3, PV|CASHX).

    Built-in sources:
        YF     — always included, no API key required
        TIINGO — included only if TIINGO_API_KEY env var is set
        FRED   — included only if FRED_API_KEY env var is set
        ND     - included only if the optional norgatedata package is installed

    User sources (PV, LZP) are registered by the optional
    ``tassall_user_sources`` package if it is installed; each resolves its
    own data dir from its registry KEY.

    Args:
        data_dir: Optional root for tracked CSV return-series files.

    Returns:
        dict mapping source key strings to BaseDataSource instances.
    """
    registry: dict[str, BaseSource] = {}

    # YF: no API key required
    registry["YF"] = YFinanceSource()

    # CSV: tracked local-file loader for our own committed return series.
    # No API key; ships with the engine, so registered here rather than as an
    # optional user source.
    registry["CSV"] = CsvSource() if data_dir is None else CsvSource(data_dir=data_dir)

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

    # ND: optional local Norgate Data package. Import happens inside the source
    # constructor so true package absence can be suppressed narrowly here.
    try:
        registry["ND"] = NorgateDataSource()
    except ModuleNotFoundError as exc:
        if exc.name != "norgatedata":
            raise
        logger.warning(
            "norgatedata not installed - Norgate Data (ND) source unavailable. "
            "Install with 'python -m pip install norgatedata' (requires a "
            "Norgate Data subscription and the NDU app, norgatedata.com)."
        )

    # Optional user-sources package (separately installed). The narrow guard
    # suppresses only true package absence; defects inside an installed
    # package stay loud.
    try:
        from tassall_user_sources import register_user_sources

        register_user_sources(registry)
        logger.debug("User sources registered.")
    except ModuleNotFoundError as exc:
        if exc.name != "tassall_user_sources":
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
