"""
data_sources/private/__init__.py

Registers private data sources into the DATA_SOURCE_REGISTRY.

This file is gitignored and never committed. It is imported opportunistically
by market_data/__init__.py — if it doesn't exist, the import silently passes.

To add a private source:
  1. Place its module in this directory.
  2. Import it here and add it to the registry in register_private_sources().
"""

from __future__ import annotations

from tassall.market_data.data_sources.base_data_source import BaseDataSource
from tassall.market_data.data_sources.private.portfoliovisualizer_data_source import (
    PortfolioVisualizerDataSource,
)


def register_private_sources(registry: dict[str, BaseDataSource]) -> None:
    """
    Called by market_data.build_registry() to inject private sources.

    Args:
        registry: The DATA_SOURCE_REGISTRY dict to mutate in place.
    """
    registry["PortfolioVisualizer"] = PortfolioVisualizerDataSource()