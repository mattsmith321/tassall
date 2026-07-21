"""
portfoliovisualizer_source.py — PortfolioVisualizer local file data source.

Reads monthly return data exported from PortfolioVisualizer.com as Excel files.
Used for tickers not available through standard market data providers (e.g. CASHX,
custom fund proxies, or historical series only available via PV exports).

File layout expected:
    data/custom/PV/{ticker}.xlsx

The Excel file is a standard PortfolioVisualizer export. This source locates the
"Monthly Returns" section by scanning for that label, then reads Year/Month/Return
columns and synthesizes an adj_close price index via cumulative product.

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


class PortfolioVisualizerSource(BaseSource):
    """
    Data source backed by local PortfolioVisualizer Excel exports.

    No API key required — data is read from local files.

    Each ticker maps to a single Excel file:
        data/custom/PV/{ticker}.xlsx

    The source locates the "Monthly Returns" section within the file,
    extracts Year/Month/Return columns, and synthesizes an adj_close
    price index starting at 1.0 via cumulative product of (1 + return).

    Only adj_close is available from this source. OHLCV columns are not
    present — this source is only suitable for momentum/return calculations,
    not for OHLC-dependent indicators.

    Data is monthly frequency. Only use this source with models whose
    trading_frequency aligns with monthly data (e.g. "ME").
    """

    api_key_required = False
    source_frequency = "ME"    # Monthly-native source. _fetch_raw produces true month-end
                               # dates; BaseSource._normalize step 5 is a no-op for PV
                               # but source_frequency is required for MarketData to
                               # populate PriceData.source_frequencies correctly.

    # No column renaming needed — _fetch_raw builds the final column names directly.
    COLUMN_MAPPINGS: dict[str, str] = {}

    # ticker is added by BaseDataSource._normalize(); adj_close is all PV provides.
    COLUMN_ORDER: list[str] = [
        "ticker",
        "adj_close",
    ]

    def __init__(
        self,
        api_key: str | None = None,
        data_dir: Path = Path("data/custom/PV"),
    ) -> None:
        super().__init__(api_key)
        self._data_dir = Path(data_dir)

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """
        Read a PortfolioVisualizer Excel export and return a monthly adj_close DataFrame.

        Parsing strategy:
          1. Read the full file with no header to locate section boundaries.
          2. Find the row containing "Monthly Returns" by scanning column A.
          3. Find the first empty row after that label — this is the section end.
          4. Re-read just that section with proper headers.
          5. Construct a month-end DatetimeIndex from Year + Month columns.
          6. Synthesize adj_close as cumulative product of (1 + period_return),
             starting at 1.0.

        Args:
            ticker: Ticker symbol, used to locate the file and name the series.

        Returns:
            pd.DataFrame with:
                index:   DatetimeIndex of month-end dates, named "date"
                columns: ["adj_close"]
                Note: "ticker" column is added downstream by _normalize().

        Raises:
            FileNotFoundError: If the Excel file for the ticker does not exist.
            ValueError: If the "Monthly Returns" section cannot be located.
        """
        file_path = self._data_dir / f"{ticker}.xlsx"

        if not file_path.exists():
            raise FileNotFoundError(
                f"PortfolioVisualizer: no data file found for '{ticker}'. "
                f"Expected: {file_path}"
            )

        logger.debug("PortfolioVisualizer: reading %s", file_path)

        # Pass 1: full file scan to locate section boundaries
        with quiet_openpyxl_default_style():
            raw = pd.read_excel(file_path, header=None)

        identifier = "Monthly Returns"
        matches = raw[raw[0] == identifier].index
        if matches.empty:
            raise ValueError(
                f"PortfolioVisualizer: could not find '{identifier}' section "
                f"in {file_path}"
            )
        identifier_row = matches[0]

        # First empty cell in column A after the identifier marks section end
        empty_after = raw[raw[0].isna() & (raw.index > identifier_row)].index
        if empty_after.empty:
            raise ValueError(
                f"PortfolioVisualizer: could not determine end of '{identifier}' "
                f"section in {file_path} — no empty row found after row {identifier_row}"
            )
        ending_row = empty_after[0]

        # Pass 2: read just the data section with proper headers
        data_start_row = identifier_row + 1
        with quiet_openpyxl_default_style():
            df = pd.read_excel(
                file_path,
                skiprows=data_start_row,
                nrows=ending_row - data_start_row,
                header=0,
                usecols="A:E",
            )

        # The 5th column (index 4) is the return column regardless of its header name
        return_col = df.columns[4]
        df = df.rename(columns={return_col: "period_return"})

        # Build month-end DatetimeIndex from Year + Month
        df["date"] = pd.to_datetime(
            df["Year"].astype(str) + "-" + df["Month"].astype(str).str.zfill(2)
        ) + MonthEnd(0)
        df = df.set_index("date")

        # Synthesize adj_close as a cumulative return index starting at 1.0.
        # This is sufficient for momentum calculations since only return ratios matter.
        df = pd.DataFrame(
            {"adj_close": (1 + df["period_return"]).cumprod()},
            index=df.index,
        )

        return df
