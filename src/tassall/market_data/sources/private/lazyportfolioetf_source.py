"""
lazyportfolioetf_source.py — LazyPortfolioETF local file data source.

Reads monthly return data from a local LazyPortfolioETF.xlsx workbook.
Used for tickers whose long historical series are available via
LazyPortfolioETF.com exports but not through standard market data providers.

File layout expected:
    data/custom/LZP/LazyPortfolioETF.xlsx

The workbook contains one sheet per ticker.  Each sheet has a header row
followed by one row per year, with columns laid out as:

    A: Year
    B: Return   (annual — ignored)
    C: Drawdown (annual — ignored)
    D–O: Jan, Feb, Mar, Apr, May, Jun, Jul, Aug, Sep, Oct, Nov, Dec

Monthly return values are expressed as percentage points (e.g. 0.45 = 0.45%).
They are divided by 100 before computing the cumulative price index.

Trailing months in partial years are stored as blank cells and are silently
dropped — only months with actual return data are included in the output.

The adapter code is tracked; its user-supplied data under ``data/custom/`` is
gitignored. Register it in ``sources/private/__init__.py``.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd
from pandas.tseries.offsets import MonthEnd

from tassall.market_data.sources.base_source import BaseSource
from tassall.market_data.sources.private._excel import quiet_openpyxl_default_style

logger = logging.getLogger(__name__)

# The constructor default points into data/custom/, which is gitignored and
# holds user-supplied data not owned or publishable.
_FILENAME = "LazyPortfolioETF.xlsx"

# Ordered month column names as they appear in columns D–O of each sheet.
_MONTH_COLS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]

# Maps month abbreviation → integer (1–12) for date construction.
_MONTH_TO_INT = {m: i for i, m in enumerate(_MONTH_COLS, start=1)}


class LazyPortfolioETFSource(BaseSource):
    """
    Data source backed by a local LazyPortfolioETF Excel workbook.

    No API key required — data is read from a local file.

    Each ticker maps to a sheet within the single workbook:
        data/custom/LZP/LazyPortfolioETF.xlsx

    The source reads the year rows, melts the Jan–Dec columns into long
    form, divides by 100 to convert percentage points to decimals, and
    synthesizes an adj_close price index starting at 1.0 via cumulative
    product of (1 + return).

    Only adj_close is available from this source. OHLCV columns are not
    present — this source is only suitable for momentum/return calculations,
    not for OHLC-dependent indicators.

    Data is monthly frequency. Only use this source with models whose
    trading_frequency aligns with monthly data (e.g. "ME").

    The underlying workbook is opened once on the first _fetch_raw call and
    cached for the lifetime of the source instance, avoiding repeated disk
    I/O when multiple tickers are fetched in the same run.
    """

    api_key_required = False
    source_frequency = "ME"  # Monthly-native source. _fetch_raw produces true
    # month-end dates; BaseSource._normalize step 5 is
    # a no-op for LZP but source_frequency is required
    # for MarketData to populate PriceData.source_frequencies.

    # No column renaming needed — _fetch_raw builds the final column names directly.
    COLUMN_MAPPINGS: dict[str, str] = {}

    # ticker is added by BaseDataSource._normalize(); adj_close is all LZP provides.
    COLUMN_ORDER: list[str] = [
        "ticker",
        "adj_close",
    ]

    def __init__(
        self,
        api_key: str | None = None,
        data_dir: Path = Path("data/custom/LZP"),
    ) -> None:
        super().__init__(api_key)
        self._data_dir = Path(data_dir)
        # Lazily opened on first _fetch_raw call and reused for all subsequent calls.
        self._wb: pd.ExcelFile | None = None

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _open_workbook(self) -> pd.ExcelFile:
        """
        Open the LazyPortfolioETF workbook if not already cached.

        Returns:
            The open pd.ExcelFile instance.

        Raises:
            FileNotFoundError: If the workbook does not exist on disk.
        """
        if self._wb is not None:
            return self._wb

        file_path = self._data_dir / _FILENAME
        if not file_path.exists():
            raise FileNotFoundError(
                f"LazyPortfolioETF: workbook not found. Expected: {file_path}"
            )

        logger.debug("LazyPortfolioETF: opening workbook %s", file_path)
        with quiet_openpyxl_default_style():
            self._wb = pd.ExcelFile(file_path)
        return self._wb

    # ------------------------------------------------------------------
    # BaseSource protocol
    # ------------------------------------------------------------------

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Read a ticker sheet from the LazyPortfolioETF workbook and return
        a monthly adj_close DataFrame.

        Parsing strategy:
          1. Open (or reuse the cached) workbook.
          2. Verify the requested ticker exists as a sheet name.
          3. Read the sheet; columns are Year, Return, Drawdown, Jan–Dec.
          4. Drop the Return and Drawdown columns (B & C) — not needed.
          5. Melt the 12 month columns into long form: (Year, month, return_pct).
          6. Drop rows where return_pct is NaN (trailing months in partial years).
          7. Map month abbreviations to integers; construct month-end DatetimeIndex.
          8. Divide by 100 to convert percentage points → decimal fractions.
          9. Synthesize adj_close as cumulative product of (1 + return), starting at 1.0.

        Args:
            ticker: Ticker symbol, used to locate the sheet and name the series.

        Returns:
            pd.DataFrame with:
                index:   DatetimeIndex of month-end dates, named "date"
                columns: ["adj_close"]
                Note: "ticker" column is added downstream by _normalize().

        Raises:
            FileNotFoundError: If the workbook does not exist, or the ticker
                               sheet is not present in the workbook.
            ValueError: If the sheet is missing expected columns.
        """
        wb = self._open_workbook()

        if ticker not in wb.sheet_names:
            # Keep the raised message concise — it surfaces on three output
            # sinks (per-model line, Run Summary, Excel). The full sheet list
            # is a diagnostic, logged separately at DEBUG.
            logger.debug(
                "LazyPortfolioETF: available sheets in %s: %s",
                self._data_dir / _FILENAME,
                wb.sheet_names,
            )
            raise FileNotFoundError(
                f"LazyPortfolioETF: no sheet found for ticker '{ticker}' "
                f"in {self._data_dir / _FILENAME}"
            )

        logger.debug("LazyPortfolioETF: reading sheet '%s'", ticker)

        df = wb.parse(ticker)

        # Validate that expected columns are present before proceeding.
        missing = ({"Year"} | set(_MONTH_COLS)) - set(df.columns)
        if missing:
            raise ValueError(
                f"LazyPortfolioETF: sheet '{ticker}' is missing expected "
                f"columns: {sorted(missing)}"
            )

        # Drop the annual Return and Drawdown columns — not needed.
        df = df.drop(columns=["Return", "Drawdown"], errors="ignore")

        # Melt the 12 month columns into long form.
        # Result columns: Year | month | return_pct
        df = df.melt(
            id_vars=["Year"],
            value_vars=_MONTH_COLS,
            var_name="month",
            value_name="return_pct",
        )

        # Drop trailing months in partial years and any other blank cells.
        df = df.dropna(subset=["return_pct"])

        # Map month abbreviation → integer for date construction.
        df["month_int"] = df["month"].map(_MONTH_TO_INT)

        # Construct month-end DatetimeIndex from Year + month integer.
        df["date"] = pd.to_datetime(
            df["Year"].astype(int).astype(str)
            + "-"
            + df["month_int"].astype(str).str.zfill(2)
        ) + MonthEnd(0)

        # Sort chronologically — melt order is not guaranteed to be date-ordered.
        df = df.sort_values("date").reset_index(drop=True)
        df = df.set_index("date")

        # Convert percentage points to decimal fractions (0.45% → 0.0045),
        # then synthesize adj_close as a cumulative return index starting at 1.0.
        df = pd.DataFrame(
            {"adj_close": (1 + df["return_pct"] / 100).cumprod()},
            index=df.index,
        )

        return df
