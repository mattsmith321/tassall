"""
base_source.py — Abstract base class for all market data sources.

Responsibilities:
  - Define the fetch() public interface
  - Provide _normalize() so subclasses only implement _fetch_raw()
  - Auto-derive source_name from the class name for logging

A source knows only how to talk to one API/file and return
a normalized daily OHLCV + adj_close DataFrame.

It knows nothing about:
  - Caching         (Fetcher's responsibility)
  - Backfill chains (Fetcher's responsibility)
  - Date windowing  (MarketData's responsibility)
  - Resampling      (Indicator layer's responsibility)
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod

import pandas as pd

logger = logging.getLogger(__name__)


class BaseSource(ABC):
    """
    Abstract base for all market data sources.

    Subclasses must define:
        COLUMN_MAPPINGS  — dict mapping raw column names to TASSALL standard names
        COLUMN_ORDER     — list of columns in the order the normalized DataFrame should have
        api_key_required — bool class variable (default True)

    Subclasses must implement:
        _fetch_raw(ticker) → pd.DataFrame

    source_name is derived automatically from the class name by stripping
    the "Source" suffix, e.g. YFinanceSource → "YFinance".
    """

    api_key_required: bool = True
    source_frequency: str = "D"  # "D" = daily (default), "ME" = monthly
    # Monthly-native sources override this to "ME".
    # Used by MarketData to populate PriceData.source_frequencies
    # and by the Orchestrator for frequency compatibility checks.
    COLUMN_MAPPINGS: dict[str, str] = {}
    COLUMN_ORDER: list[str] = []
    source_name: str  # set automatically via __init_subclass__

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        cls.source_name = cls.__name__.removesuffix("Source")

    def __init__(self, api_key: str | None = None) -> None:
        """
        Args:
            api_key: API key for the source, or None if not required.
                     Subclasses that need a key should store it here and
                     initialize their client in __init__.
        """
        self.api_key = api_key

    # ------------------------------------------------------------------
    # Public interface — called by Fetcher
    # ------------------------------------------------------------------

    def fetch(self, ticker: str) -> pd.DataFrame:
        """
        Fetch the full available history for ticker and return a normalized
        daily DataFrame.

        Returns:
            pd.DataFrame with:
                index:   DatetimeIndex named "date", tz-naive, yyyy-mm-dd
                columns: as defined by COLUMN_ORDER (ticker, open, high,
                         low, close, volume, adj_close, ...)
                sorted:  ascending by date
        """
        logger.debug("%s: fetching raw data for %s", self.source_name, ticker)
        raw = self._fetch_raw(ticker)
        normalized = self._normalize(ticker, raw)
        logger.debug(
            "%s: fetched %d rows for %s (%s → %s)",
            self.source_name,
            len(normalized),
            ticker,
            normalized.index.min().date() if not normalized.empty else "–",
            normalized.index.max().date() if not normalized.empty else "–",
        )
        return normalized

    def frequency_for(self, ticker: str) -> str:
        """
        Report the data frequency ("D" or "ME") for a specific ticker.

        Defaults to the source-level ``source_frequency``. Sources that serve
        tickers of mixed frequency (e.g. CUSTOM, whose files may be monthly or
        daily) override this to report per-ticker. MarketData uses it to populate
        PriceData.source_frequencies.
        """
        return self.source_frequency

    # ------------------------------------------------------------------
    # Subclass hook — must override
    # ------------------------------------------------------------------

    @abstractmethod
    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Fetch raw data from the underlying API or file.

        The returned DataFrame may have any column names and index format —
        _normalize() will standardize it. The only contract is that it
        contains the data for the given ticker.
        """

    # ------------------------------------------------------------------
    # Normalization — shared across all sources
    # ------------------------------------------------------------------

    def _normalize(self, ticker: str, df: pd.DataFrame) -> pd.DataFrame:
        """
        Standardize a raw DataFrame into TASSALL's canonical form.

        Steps:
          1. Rename columns per COLUMN_MAPPINGS
          2. Add 'ticker' column if absent
          3. Select and reorder per COLUMN_ORDER
          4. Normalize the index to tz-naive DatetimeIndex named "date"
          5. If source_frequency is "ME", snap all dates to true calendar
             month-end (last calendar day of the month, not last business day)
          6. Sort ascending by date
        """
        # 1. Rename columns
        df = df.rename(columns=self.COLUMN_MAPPINGS)

        # 2. Ensure ticker column exists
        if "ticker" not in df.columns:
            df = df.copy()
            df["ticker"] = ticker

        # 3. Select and reorder — raises KeyError if a required column is missing
        try:
            df = df[self.COLUMN_ORDER]
        except KeyError as exc:
            missing = set(self.COLUMN_ORDER) - set(df.columns)
            raise ValueError(
                f"{self.source_name}: normalized DataFrame for {ticker} is missing "
                f"expected columns: {missing}"
            ) from exc

        # 4. Normalize index to tz-naive DatetimeIndex named "date"
        df.index.name = "date"
        df.index = pd.to_datetime(df.index).tz_localize(None)

        # 5. Snap to true calendar month-end for monthly-native sources.
        #    pd.offsets.MonthEnd(0) maps any date to the last calendar day of
        #    its month: 2020-01-15 → 2020-01-31, 2020-01-31 → 2020-01-31.
        #    This guarantees consistent alignment regardless of what day the
        #    source happened to use (mid-month, last business day, etc.).
        if self.source_frequency == "ME":
            df.index = df.index + pd.offsets.MonthEnd(0)

        # 6. Sort ascending
        df = df.sort_index()

        return df
