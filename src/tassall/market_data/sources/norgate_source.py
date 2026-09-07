"""
norgate_source.py - Norgate Data market data source.

Uses the optional ``norgatedata`` package to fetch daily price history from
the local Norgate Data Updater (NDU) database. The package is imported lazily
so TASSALL remains usable when the Norgate extra is not installed.
"""

from __future__ import annotations

import pandas as pd

from tassall.market_data.sources.base_source import BaseSource

_OPTIONAL_COLUMNS = ("Volume", "Unadjusted Close", "Dividend")


class NorgateDataSource(BaseSource):
    """Daily total-return prices backed by the local Norgate Data database."""

    api_key_required = False

    COLUMN_MAPPINGS: dict[str, str] = {
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
        "Unadjusted Close": "unadjusted_close",
        "Dividend": "dividend",
    }

    COLUMN_ORDER: list[str] = [
        "ticker",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "adj_close",
        "unadjusted_close",
        "dividend",
    ]

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__(api_key)
        import norgatedata

        self._norgatedata = norgatedata

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        """Fetch the full daily, total-return-adjusted history for ``ticker``."""
        if not self._norgatedata.status():
            raise RuntimeError(
                "NorgateDataSource: the Norgate Data Updater (NDU) is not running. "
                "Start NDU and retry."
            )

        df = self._norgatedata.price_timeseries(
            ticker,
            stock_price_adjustment_setting=(
                self._norgatedata.StockPriceAdjustmentType.TOTALRETURN
            ),
            padding_setting=self._norgatedata.PaddingType.NONE,
            interval="D",
            timeseriesformat="pandas-dataframe",
        )
        if df is None or df.empty:
            raise ValueError(f"Norgate returned no data for ticker '{ticker}'")

        for column in _OPTIONAL_COLUMNS:
            if column not in df.columns:
                df[column] = float("nan")

        df["adj_close"] = df["Close"]
        return df
