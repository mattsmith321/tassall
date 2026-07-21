"""
sources/private/__init__.py

Registers private sources into the SOURCE_REGISTRY.

The adapter package is tracked. Its user-supplied data under ``data/custom/``
and proprietary model configs under ``configs/private/`` remain gitignored.

To add a private source:
  1. Place its module in this directory.
  2. Import it here and add it to the registry in register_private_sources().
"""

from __future__ import annotations

from pathlib import Path

from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.sources.private.lazyportfolioetf_source import (
    LazyPortfolioETFSource,
)
from tassall.market_data.sources.private.portfoliovisualizer_source import (
    PortfolioVisualizerSource,
)


def register_private_sources(
    registry: dict[str, BaseSource],
    pv_dir: Path | None = None,
    lzp_dir: Path | None = None,
) -> None:
    """
    Called by market_data.build_registry() to inject private sources.

    Args:
        registry: The SOURCE_REGISTRY dict to mutate in place.
        pv_dir: Optional PortfolioVisualizer data root.
        lzp_dir: Optional LazyPortfolioETF data root.
    """
    registry["LZP"] = (
        LazyPortfolioETFSource()
        if lzp_dir is None
        else LazyPortfolioETFSource(data_dir=lzp_dir)
    )
    registry["PV"] = (
        PortfolioVisualizerSource()
        if pv_dir is None
        else PortfolioVisualizerSource(data_dir=pv_dir)
    )
