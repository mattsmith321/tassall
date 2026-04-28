"""
sources/private/__init__.py

Registers private sources into the SOURCE_REGISTRY.

This file is gitignored and never committed. It is imported opportunistically
by market_data/__init__.py — if it doesn't exist, the import silently passes.

To add a private source:
  1. Place its module in this directory.
  2. Import it here and add it to the registry in register_private_sources().
"""

from __future__ import annotations

from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.sources.private.lazyportfolioetf_source import (
    LazyPortfolioETFSource,
)
from tassall.market_data.sources.private.portfoliovisualizer_source import (
    PortfolioVisualizerSource,
)


def register_private_sources(registry: dict[str, BaseSource]) -> None:
    """
    Called by market_data.build_registry() to inject private sources.

    Args:
        registry: The SOURCE_REGISTRY dict to mutate in place.
    """
    registry["LZP"] = LazyPortfolioETFSource()
    registry["PV"] = PortfolioVisualizerSource()
 