"""
fredapi_source.py — FRED (Federal Reserve Economic Data) market data source.

Currently supports one series: DTB3 (3-Month Treasury Bill: Secondary Market Rate,
daily, discount basis). This is the risk-free rate used in TASSALL and is the same
source PortfolioVisualizer uses for its CASH proxy (confirmed via PV FAQ).

## DTB3 Conversion Methodology

DTB3 quotes an annualized discount-basis rate in percent (e.g. 1.33 = 1.33%/yr).
This is converted to a cumulative total-return index via three steps:

    1. Percent → decimal:       d = rate / 100
    2. Discount → add-on rate:  add_on = d / (1 - d × 91 / 360)
       Convention: 91-day bill, 360-day discount year
    3. Add-on → daily HPR:      daily_hpr = (1 + add_on)^(1/365) - 1
       Convention: 365-day compounding year
    4. Cumulative index:        adj_close = cumprod(1 + daily_hpr), starts at 1.0

The cumulative index is structurally identical to an equity adj_close series:
pct_change() recovers the daily HPR, and it flows through the standard
adj_close pipeline without special-casing.

## Gap Handling

DTB3 has occasional missing values (FRED '.' entries arrive as NaN). These are
forward-filled before conversion. The previous day's rate is the correct carry
assumption for a held Treasury bill.

## Adding New FRED Series

Only DTB3 is supported. Each new FRED series requires its own explicit conversion
decision: raise NotImplementedError for anything else rather than silently applying
a wrong formula.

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


class FredApiSource(BaseSource):
    """
    Data source backed by the FRED API via the fredapi library.

    Currently supports DTB3 only. DTB3 (3-Month Treasury Bill: Secondary Market
    Rate, daily, discount basis) is converted from an annualized discount-basis
    percentage rate to a cumulative total-return index so it integrates with the
    standard adj_close pipeline.

    See module docstring for the full conversion methodology.
    """

    api_key_required = True

    # _fetch_raw returns a pre-normalized DataFrame. COLUMN_MAPPINGS is unused;
    # COLUMN_ORDER defines the final column selection applied by _normalize().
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
        """
        Fetch DTB3 from FRED and return a cumulative total-return index DataFrame.

        Only DTB3 is supported. Any other ticker raises NotImplementedError to
        force an explicit conversion decision rather than silently misapplying
        the discount-rate formula.

        Conversion (DTB3 specific):
            1. Percent → decimal:       d = rate / 100
            2. Discount → add-on rate:  add_on = d / (1 - d × 91 / 360)
            3. Add-on → daily HPR:      daily_hpr = (1 + add_on)^(1/365) - 1
            4. Resample to daily, forward-fill, drop weekends
            5. Cumulative index:        cum_index = cumprod(1 + daily_hpr)
        """
        if ticker != "DTB3":
            raise NotImplementedError(
                f"FredApiSource only supports DTB3. "
                f"Add an explicit conversion for {ticker!r} before use."
            )

        logger.debug("FRED: fetching series %s", ticker)
        series = self._client.get_series(ticker, observation_start=_FRED_START)

        if series is None or series.empty:
            raise ValueError(f"FRED returned no data for series '{ticker}'")

        # Forward-fill NaN values (FRED '.' entries arrive as NaN).
        # The previous day's rate is the correct carry assumption for a held bill.
        series = series.ffill()

        # Step 1+2: percent → decimal → add-on rate
        # Convention: 91-day bill, 360-day discount year
        d = series / 100
        add_on = d / (1 - d * 91 / 360)

        # Step 3: add-on → daily HPR
        # Convention: 365-day compounding year
        daily_hpr = (1 + add_on) ** (1 / 365) - 1

        # Step 4: resample to daily calendar, forward-fill, drop weekends
        daily_hpr = daily_hpr.resample("D").last().ffill()
        daily_hpr = daily_hpr[daily_hpr.index.dayofweek < 5]

        # Step 5: cumulative total-return index starting at 1.0
        cum_index = (1 + daily_hpr).cumprod()

        # Build DataFrame matching COLUMN_ORDER
        df = pd.DataFrame(index=cum_index.index)
        df["ticker"]    = ticker
        df["open"]      = float("nan")
        df["high"]      = float("nan")
        df["low"]       = float("nan")
        df["close"]     = cum_index.values
        df["volume"]    = 0
        df["adj_close"] = cum_index.values

        return df

    def _normalize(self, ticker: str, df: pd.DataFrame) -> pd.DataFrame:
        """
        Override normalization — _fetch_raw already returns the canonical schema.
        Standardize the index only; sort_index() preserves ascending cumulative
        index order.
        """
        df.index.name = "date"
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df = df.sort_index()
        return df
