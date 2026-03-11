"""
base_data_source.py — Abstract base class for all market data sources.

Responsibilities:
  - Define the fetch() public interface
  - Provide _normalize() so subclasses only implement _fetch_raw()
  - Auto-derive source_name from the class name for logging

A data source knows only how to talk to one API/file and return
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


class BaseDataSource(ABC):
    """
    Abstract base for all market data sources.

    Subclasses must define:
        COLUMN_MAPPINGS  — dict mapping raw column names to TASSALL standard names
        COLUMN_ORDER     — list of columns in the order the normalized DataFrame should have
        api_key_required — bool class variable (default True)

    Subclasses must implement:
        _fetch_raw(ticker) → pd.DataFrame

    source_name is derived automatically from the class name by stripping
    the "DataSource" suffix, e.g. YFinanceDataSource → "YFinance".
    """

    api_key_required: bool = True
    COLUMN_MAPPINGS: dict[str, str] = {}
    COLUMN_ORDER: list[str] = []
    source_name: str  # set automatically via __init_subclass__

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        cls.source_name = cls.__name__.removesuffix("DataSource")

    def __init__(self, api_key: str | None = None) -> None:
        """
        Args:
            api_key: API key for the data source, or None if not required.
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
          4. Normalize the index to tz-naive date (yyyy-mm-dd)
          5. Sort ascending by date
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

        # 5. Sort ascending
        df = df.sort_index()

        return df