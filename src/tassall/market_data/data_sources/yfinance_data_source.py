"""
yfinance_data_source.py — YFinance market data source.

Uses yfinance.download() with multi_level_index=False to avoid the
MultiIndex column structure introduced in yfinance >= 0.2.x.
Fetches full available history (period="max").
"""

from __future__ import annotations

import logging

import pandas as pd

from tassall.market_data.data_sources.base_data_source import BaseDataSource

logger = logging.getLogger(__name__)


class YFinanceDataSource(BaseDataSource):
    """
    Data source backed by the yfinance library (Yahoo Finance).

    No API key required.
    Returns full history via period="max".

    Column mapping handles yfinance's capitalized column names.
    "Adj Close" is the adjusted close — the column used for all
    return calculations in TASSALL.
    """

    api_key_required = False

    COLUMN_MAPPINGS: dict[str, str] = {
        "Open":      "open",
        "High":      "high",
        "Low":       "low",
        "Close":     "close",
        "Adj Close": "adj_close",
        "Volume":    "volume",
    }

    COLUMN_ORDER: list[str] = [
        "ticker",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "adj_close",
    ]

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key)

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Download full history from Yahoo Finance.

        multi_level_index=False collapses the MultiIndex column structure
        introduced in yfinance >= 0.2.x so downstream column handling is
        straightforward.

        auto_adjust=False preserves the separate "Adj Close" column.
        Setting auto_adjust=True would fold adjustments into OHLC and drop
        "Adj Close", which would break COLUMN_MAPPINGS.
        """
        import yfinance as yf

        df = yf.download(
            ticker,
            period="max",
            interval="1d",
            auto_adjust=False,
            progress=False,
            multi_level_index=False,
        )

        if df.empty:
            raise ValueError(f"YFinance returned no data for ticker '{ticker}'")

        return df