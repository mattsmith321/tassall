"""
fred_data_source.py — FRED (Federal Reserve Economic Data) market data source.

Used for risk-free rate proxies such as TB3MS (3-Month Treasury Bill,
Secondary Market Rate) and DTB3 (3-Month Treasury Bill: Secondary Market Rate,
daily). FRED series are annualized percentage rates and must be converted to
daily decimal returns for use in TASSALL.

Requires the fredapi library and a FRED API key (free from fred.stlouisfed.org).
"""

from __future__ import annotations

import logging

import pandas as pd

from tassall.market_data.data_sources.base_data_source import BaseDataSource

logger = logging.getLogger(__name__)

# FRED series are typically available from the early 20th century.
# We request the full available history and let MarketData window it.
_FRED_START = "1900-01-01"


class FREDDataSource(BaseDataSource):
    """
    Data source backed by the FRED API via the fredapi library.

    FRED series return annualized percentage rates (e.g. 5.25 = 5.25% per year).
    This source converts them to daily decimal returns suitable for use as a
    risk-free rate in momentum and Sharpe calculations:

        daily_return = (annual_rate_pct / 100) / 252

    The result is stored in both 'close' and 'adj_close' columns so that
    TASSALL's standard adj_close pipeline works without special-casing.
    OHLC and volume are set to NaN / 0 respectively — FRED series have no
    price structure.

    Ticker examples:
        TB3MS  — 3-Month Treasury Bill: Secondary Market Rate (monthly)
        DTB3   — 3-Month Treasury Bill: Secondary Market Rate (daily)
        DFF    — Federal Funds Effective Rate (daily)
    """

    api_key_required = True

    # FRED data doesn't have OHLCV — we synthesize the standard schema.
    # _fetch_raw returns a pre-normalized DataFrame, so COLUMN_MAPPINGS
    # and COLUMN_ORDER are used only for the final column selection/order.
    COLUMN_MAPPINGS: dict[str, str] = {}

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
        if not api_key:
            raise ValueError(
                "FREDDataSource requires an API key. "
                "Get one free at https://fred.stlouisfed.org/docs/api/api_key.html"
            )

        # TODO - Uncomment        
        # from fredapi import Fred
        # self._client = Fred(api_key=api_key)

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Fetch a FRED series and return a normalized daily decimal-return DataFrame.

        FRED series are annualized percentage rates. Conversion:
            daily_return = (rate_pct / 100) / 252

        Monthly series (e.g. TB3MS) are forward-filled to produce a daily
        series. This is correct for risk-free rate usage: the rate is
        known at month-start and held constant until the next observation.
        """
        logger.debug("FRED: fetching series %s", ticker)
        series = self._client.get_series(ticker, observation_start=_FRED_START)

        if series is None or series.empty:
            raise ValueError(f"FRED returned no data for series '{ticker}'")

        # Convert annualized % to daily decimal return
        daily_return = (series / 100) / 252

        # Forward-fill to daily frequency (handles monthly series like TB3MS)
        daily_return = daily_return.resample("D").last().ffill()

        # Drop weekends — TASSALL works on business-day-aligned data
        daily_return = daily_return[daily_return.index.dayofweek < 5]

        # Build a DataFrame matching COLUMN_ORDER
        df = pd.DataFrame(index=daily_return.index)
        df["ticker"] = ticker
        df["open"]      = float("nan")
        df["high"]      = float("nan")
        df["low"]       = float("nan")
        df["close"]     = daily_return.values
        df["volume"]    = 0
        df["adj_close"] = daily_return.values

        return df

    def _normalize(self, ticker: str, df: pd.DataFrame) -> pd.DataFrame:
        """
        Override normalization — _fetch_raw already returns the canonical schema,
        so we only need to standardize the index.
        """
        df.index.name = "date"
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df = df.sort_index()
        return df