"""
custom_source.py — CUSTOM data source for our own committed return series.

Reads plain CSV files of per-period returns and synthesizes an adj_close price
index via cumulative product — the same technique the PV/LZP sources use, but in
a simple CSV format and tracked in the repo.

File layout expected:
    custom_data/{ticker}.csv        (header: date,return)

'return' is a per-period simple return (decimal, e.g. 0.0018 = 0.18%). adj_close
is synthesized as cumprod(1 + return), starting at 1 + return[0]. Only adj_close
is available — no OHLCV.

Unlike PV/LZP data, these files are non-proprietary and tracked (custom_data/ is
not gitignored), so CUSTOM-backed models run on a clean checkout.

Frequency (monthly vs daily) is a property of each file, inferred from the median
spacing of its dates and reported per-ticker via frequency_for(). The class-level
source_frequency is left at the daily default so BaseSource._normalize does not
snap dates — each file's dates are authoritative as written.

Cache: like PV/LZP, CUSTOM files pass through the normal disk/session cache, so
hand-edits to a CSV appear only after cache expiry (12h) or with --force-refresh.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from tassall.market_data.sources.base_source import BaseSource

logger = logging.getLogger(__name__)

# Median date gap (days) at or above which a file is treated as monthly ("ME");
# below it, daily ("D"). Monthly ~30, weekly ~7, daily ~1.
_MONTHLY_MIN_GAP_DAYS = 20


class CustomSource(BaseSource):
    """
    Data source backed by local CSV files of per-period returns.

    Each ticker maps to a single CSV at ``{data_dir}/{ticker}.csv`` with a
    ``date,return`` header. See the module docstring for the format and the
    cumprod → adj_close synthesis.
    """

    api_key_required = False

    # _fetch_raw returns adj_close directly; no raw-column renaming needed.
    COLUMN_MAPPINGS: dict[str, str] = {}
    COLUMN_ORDER: list[str] = ["ticker", "adj_close"]

    def __init__(
        self,
        api_key: str | None = None,
        data_dir: Path = Path("custom_data"),
    ) -> None:
        super().__init__(api_key)
        self._data_dir = Path(data_dir)
        # ticker -> inferred "D"/"ME"; populated on read, reused by frequency_for.
        self._freq_cache: dict[str, str] = {}

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Read a returns CSV and return a single-column adj_close DataFrame.

        adj_close = cumprod(1 + return), starting at 1 + return[0]. The frequency
        implied by the file's date spacing is cached for frequency_for().
        """
        returns = self._read_returns(ticker)
        self._freq_cache[ticker] = self._infer_frequency(returns.index)

        adj_close = (1.0 + returns["return"]).cumprod()
        df = pd.DataFrame({"adj_close": adj_close.to_numpy()}, index=returns.index)
        df.index.name = "date"
        return df

    def frequency_for(self, ticker: str) -> str:
        """
        Report this ticker's data frequency ("D" or "ME"), inferred from its
        file's date spacing. Falls back to reading the file when the value is not
        already cached (e.g. a disk-cache hit that skipped _fetch_raw).
        """
        if ticker in self._freq_cache:
            return self._freq_cache[ticker]
        try:
            returns = self._read_returns(ticker)
        except (FileNotFoundError, ValueError):
            return self.source_frequency
        freq = self._infer_frequency(returns.index)
        self._freq_cache[ticker] = freq
        return freq

    def _read_returns(self, ticker: str) -> pd.DataFrame:
        """Read, validate, and sort the ``date,return`` CSV for a ticker."""
        file_path = self._data_dir / f"{ticker}.csv"
        if not file_path.exists():
            raise FileNotFoundError(
                f"CustomSource: no data file found for '{ticker}'. "
                f"Expected: {file_path}"
            )

        logger.debug("CustomSource: reading %s", file_path)
        raw = pd.read_csv(file_path)

        cols = {str(c).strip().lower(): c for c in raw.columns}
        if "date" not in cols or "return" not in cols:
            raise ValueError(
                f"CustomSource: '{ticker}' CSV must have 'date' and 'return' "
                f"columns; got {list(raw.columns)}"
            )
        raw = raw.rename(columns={cols["date"]: "date", cols["return"]: "return"})

        raw["date"] = pd.to_datetime(raw["date"], errors="coerce")
        if raw["date"].isna().any():
            raise ValueError(f"CustomSource: '{ticker}' has unparseable date value(s)")

        raw["return"] = pd.to_numeric(raw["return"], errors="coerce")
        if not np.isfinite(raw["return"].to_numpy()).all():
            raise ValueError(
                f"CustomSource: '{ticker}' has non-finite or missing return value(s)"
            )

        raw = raw.set_index("date").sort_index()
        if raw.index.has_duplicates:
            raise ValueError(f"CustomSource: '{ticker}' has duplicate dates")

        return raw[["return"]]

    @staticmethod
    def _infer_frequency(index: pd.DatetimeIndex) -> str:
        """Infer 'ME' or 'D' from the median spacing of the dates."""
        if len(index) < 2:
            return "ME"
        median_gap = index.to_series().diff().dropna().dt.days.median()
        return "ME" if median_gap >= _MONTHLY_MIN_GAP_DAYS else "D"
