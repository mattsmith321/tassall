"""
fredapi_source.py - FRED (Federal Reserve Economic Data) market data source.

Supported series use an explicit dispatch because their published values have
different financial meanings:

* DTB3 is a daily Treasury-bill discount rate. It is converted to a cumulative
  total-return index so ``pct_change()`` recovers the daily holding-period return.
* CPIAUCSL and CPIAUCNS are monthly published price-index levels. Their levels pass
  straight through as ``adj_close`` with month-end labels and no rate conversion.

## DTB3 Conversion Methodology

DTB3 quotes an annualized discount-basis rate in percent (e.g. 1.33 = 1.33%/yr).
The conversion is:

    1. Percent to decimal:       d = rate / 100
    2. Discount to add-on rate:  add_on = d / (1 - d * 91 / 360)
       Convention: 91-day bill, 360-day discount year
    3. Add-on to daily HPR:      daily_hpr = (1 + add_on)^(1/365) - 1
       Convention: 365-day compounding year
    4. Cumulative index:         adj_close = cumprod(1 + daily_hpr)

## Gap Handling

DTB3 gaps carry the previous day's rate before conversion. CPI gaps carry the
previous published index level on a complete monthly grid.

## Adding New FRED Series

Every new series requires an explicit dispatch branch and a documented conversion
or level-passthrough decision. Unknown series raise ``NotImplementedError`` rather
than silently receiving the wrong treatment.

Requires the fredapi library and a FRED API key (free from fred.stlouisfed.org).
"""

from __future__ import annotations

import logging

import pandas as pd

from tassall.market_data.sources.base_source import BaseSource

logger = logging.getLogger(__name__)

# FRED series are typically available from the early 20th century.
# We request the full available history and let MarketData window it.
_FRED_START = "1900-01-01"
_MONTHLY_SERIES = frozenset({"CPIAUCSL", "CPIAUCNS"})


class FredApiSource(BaseSource):
    """
    Data source backed by the FRED API via the fredapi library.

    DTB3 is converted from a daily discount rate to a cumulative return index.
    CPIAUCSL and CPIAUCNS pass through as monthly price-index levels.

    See the module docstring for the conversion and passthrough methodologies.
    """

    api_key_required = True

    # _fetch_raw returns a pre-normalized DataFrame. COLUMN_MAPPINGS is unused;
    # COLUMN_ORDER defines the schema that each fetch helper must construct.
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
                "FredApi requires an API key. "
                "Get one free at https://fred.stlouisfed.org/docs/api/api_key.html"
            )

        from fredapi import Fred

        self._client = Fred(api_key=api_key)

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """Dispatch a supported series to its explicit conversion path."""
        if ticker == "DTB3":
            return self._fetch_dtb3_index(ticker)
        if ticker in _MONTHLY_SERIES:
            return self._fetch_cpi_level(ticker)
        raise NotImplementedError(
            "FredApiSource supports DTB3, CPIAUCSL, CPIAUCNS. "
            f"Add an explicit conversion for {ticker!r} before use."
        )

    def _fetch_dtb3_index(self, ticker: str) -> pd.DataFrame:
        """Fetch DTB3 and return its cumulative total-return index."""
        logger.debug("FRED: fetching series %s", ticker)
        series = self._client.get_series(ticker, observation_start=_FRED_START)

        if series is None or series.empty:
            raise ValueError(f"FRED returned no data for series '{ticker}'")

        # Carry the previous day's rate through missing FRED observations.
        series = series.ffill()

        # Percent to decimal to add-on rate.
        # Convention: 91-day bill, 360-day discount year.
        d = series / 100
        add_on = d / (1 - d * 91 / 360)

        # Add-on rate to daily HPR.
        # Convention: 365-day compounding year.
        daily_hpr = (1 + add_on) ** (1 / 365) - 1

        # Resample to daily calendar, carry the rate, and drop weekends.
        daily_hpr = daily_hpr.resample("D").last().ffill()
        daily_hpr = daily_hpr[daily_hpr.index.dayofweek < 5]

        cum_index = (1 + daily_hpr).cumprod()

        df = pd.DataFrame(index=cum_index.index)
        df["ticker"] = ticker
        df["open"] = float("nan")
        df["high"] = float("nan")
        df["low"] = float("nan")
        df["close"] = cum_index.to_numpy()
        df["volume"] = 0
        df["adj_close"] = cum_index.to_numpy()
        return df

    def _fetch_cpi_level(self, ticker: str) -> pd.DataFrame:
        """Fetch a FRED CPI index and return month-end published levels."""
        logger.debug("FRED: fetching series %s", ticker)
        series = self._client.get_series(ticker, observation_start=_FRED_START)

        if series is None or series.empty:
            raise ValueError(f"FRED returned no data for series '{ticker}'")

        level = series.resample("ME").last().ffill().dropna()
        df = pd.DataFrame(index=level.index)
        df["ticker"] = ticker
        df["open"] = float("nan")
        df["high"] = float("nan")
        df["low"] = float("nan")
        df["close"] = level.to_numpy()
        df["volume"] = 0
        df["adj_close"] = level.to_numpy()
        return df

    def frequency_for(self, ticker: str) -> str:
        """Report monthly frequency for CPI and daily frequency for DTB3."""
        return "ME" if ticker in _MONTHLY_SERIES else self.source_frequency

    def _normalize(self, ticker: str, df: pd.DataFrame) -> pd.DataFrame:
        """
        Normalize the index of an already canonical FRED DataFrame.

        Each fetch helper constructs ``COLUMN_ORDER`` directly. This override
        standardizes only the index and preserves ascending cumulative-index order.
        """
        df.index.name = "date"
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df = df.sort_index()
        return df
