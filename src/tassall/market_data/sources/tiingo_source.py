"""
tiingo_source.py — Tiingo market data source.

Uses the tiingo library's TiingoClient.get_dataframe() to fetch full
available history for a ticker. Tiingo provides properly adjusted closes
for mutual funds (adj_close reflects total-return NAV without
double-counting distributions), making it a reliable alternative to
YFinance for mutual fund tickers.

Requires:
    pip install tiingo
    TIINGO_API_KEY environment variable (free tier available at tiingo.com)

Free tier limits (as of 2025): 500 unique tickers/month, 50 API calls/hour.
The Fetcher's disk cache means each ticker is only fetched once per
max_cache_age_hours, so the hourly call rate is rarely a concern.

Column mapping from Tiingo camelCase to TASSALL snake_case:

    Tiingo raw          TASSALL canonical
    ----------          -----------------
    open                open              (no rename needed)
    high                high
    low                 low
    close               close
    volume              volume
    adjOpen             adj_open
    adjHigh             adj_high
    adjLow              adj_low
    adjClose            adj_close         ← used for all return calculations
    divCash             dividend
    splitFactor         split

Note: Tiingo's adjClose is the correct column for mutual fund total-return
history. Unlike YFinance's Adj Close, Tiingo does not double-count
year-end capital gains distributions on mutual fund NAVs.

The dividend and split columns are retained in COLUMN_ORDER for
transparency (they are visible in --dump-excel debug output) but are
not consumed by any downstream layer.
"""

from __future__ import annotations

import logging
import os

import pandas as pd

from tassall.market_data.sources.base_source import BaseSource

logger = logging.getLogger(__name__)

# Fetch full available history — MarketData windows to model start/end.
_TIINGO_START = "1950-01-01"
_TIINGO_END = "2099-12-31"


class TiingoSource(BaseSource):
    """
    Data source backed by the Tiingo API via the tiingo library.

    Requires a TIINGO_API_KEY environment variable or an explicit api_key
    constructor argument. Get a free key at https://www.tiingo.com.

    Returns daily OHLCV data with Tiingo's adjusted columns. adj_close
    is Tiingo's adjClose — a properly adjusted total-return series that
    correctly handles mutual fund NAV history without distribution
    double-counting.
    """

    api_key_required = True

    COLUMN_MAPPINGS: dict[str, str] = {
        "adjOpen":    "adj_open",
        "adjHigh":    "adj_high",
        "adjLow":     "adj_low",
        "adjClose":   "adj_close",
        "divCash":    "dividend",
        "splitFactor": "split",
    }

    COLUMN_ORDER: list[str] = [
        "ticker",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "adj_open",
        "adj_high",
        "adj_low",
        "adj_close",
        "dividend",
        "split",
    ]

    def __init__(self, api_key: str | None = None) -> None:
        """
        Initialize the Tiingo source.

        The API key is resolved in this order:
          1. Explicit api_key constructor argument
          2. TIINGO_API_KEY environment variable

        The tiingo library is imported lazily here (not at module level)
        so that the rest of TASSALL can start without tiingo installed,
        matching the pattern used by YFinanceSource for yfinance.

        Args:
            api_key: Tiingo API key. If None, TIINGO_API_KEY env var is used.

        Raises:
            ValueError: If no API key can be found.
        """
        resolved_key = api_key or os.environ.get("TIINGO_API_KEY")
        if not resolved_key:
            raise ValueError(
                "TiingoSource requires an API key. "
                "Pass api_key= or set the TIINGO_API_KEY environment variable. "
                "Free keys are available at https://www.tiingo.com."
            )

        super().__init__(resolved_key)

        from tiingo import TiingoClient
        self._client = TiingoClient({"session": True, "api_key": resolved_key})
        logger.debug("TiingoSource: client initialized")

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Fetch full daily history for ticker from the Tiingo API.

        Uses TiingoClient.get_dataframe() which returns a DataFrame with
        a DatetimeIndex and camelCase column names. The date range is set
        to the maximum possible window; Tiingo clips to actual availability.

        Args:
            ticker: Ticker symbol, e.g. "VFINX", "AAPL".

        Returns:
            Raw DataFrame with Tiingo's camelCase columns and DatetimeIndex.
            _normalize() in BaseSource handles renaming and reordering.

        Raises:
            ValueError: If Tiingo returns no data for the ticker.
        """
        logger.debug("Tiingo: fetching %s", ticker)

        df = self._client.get_dataframe(
            ticker,
            fmt="json",
            startDate=_TIINGO_START,
            endDate=_TIINGO_END,
            frequency="daily",
        )

        if df is None or df.empty:
            raise ValueError(f"Tiingo returned no data for ticker '{ticker}'")

        return df
