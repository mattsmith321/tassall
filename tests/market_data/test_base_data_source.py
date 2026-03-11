"""
tests/market_data/test_base_data_source.py

Unit tests for tassall.market_data.sources.base_data_source.BaseDataSource.

Uses a concrete StubDataSource defined in this file rather than mocking
the ABC — testing the real _normalize() implementation is the goal.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tassall.market_data.data_sources.base_data_source import BaseDataSource


# ---------------------------------------------------------------------------
# Minimal concrete stub for testing BaseDataSource behavior
# ---------------------------------------------------------------------------

class StubDataSource(BaseDataSource):
    """Minimal concrete subclass. _fetch_raw is never called in these tests."""

    api_key_required = False

    COLUMN_MAPPINGS = {
        "RawOpen":      "open",
        "RawHigh":      "high",
        "RawLow":       "low",
        "RawClose":     "close",
        "RawAdjClose":  "adj_close",
        "RawVolume":    "volume",
    }

    COLUMN_ORDER = [
        "ticker",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "adj_close",
    ]

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        raise NotImplementedError("StubDataSource._fetch_raw should not be called in unit tests")


def make_raw_df(n: int = 5, tz: str | None = None) -> pd.DataFrame:
    """Build a raw DataFrame with StubDataSource's pre-mapping column names."""
    idx = pd.date_range("2020-01-02", periods=n, freq="B")
    if tz:
        idx = idx.tz_localize(tz)
    return pd.DataFrame(
        {
            "RawOpen":     [100.0 + i for i in range(n)],
            "RawHigh":     [101.0 + i for i in range(n)],
            "RawLow":      [99.0  + i for i in range(n)],
            "RawClose":    [100.5 + i for i in range(n)],
            "RawAdjClose": [100.5 + i for i in range(n)],
            "RawVolume":   [1_000_000] * n,
        },
        index=idx,
    )


# ---------------------------------------------------------------------------
# source_name auto-derivation
# ---------------------------------------------------------------------------

class TestSourceName:

    def test_stub_source_name(self):
        assert StubDataSource.source_name == "Stub"

    def test_yfinance_source_name(self):
        from tassall.market_data.data_sources.yfinance_data_source import YFinanceDataSource
        assert YFinanceDataSource.source_name == "YFinance"

    def test_fred_source_name(self):
        from tassall.market_data.data_sources.fred_data_source import FREDDataSource
        assert FREDDataSource.source_name == "FRED"

    def test_source_name_is_class_variable(self):
        """source_name is on the class, not the instance."""
        source = StubDataSource()
        assert StubDataSource.source_name == source.source_name


# ---------------------------------------------------------------------------
# _normalize(): column renaming
# ---------------------------------------------------------------------------

class TestNormalizeColumnRename:

    def test_raw_columns_renamed(self):
        source = StubDataSource()
        raw = make_raw_df()
        result = source._normalize("SPY", raw)
        assert "adj_close" in result.columns
        assert "RawAdjClose" not in result.columns

    def test_ticker_column_added(self):
        source = StubDataSource()
        raw = make_raw_df()
        result = source._normalize("SPY", raw)
        assert "ticker" in result.columns
        assert (result["ticker"] == "SPY").all()

    def test_ticker_column_not_overwritten_if_present(self):
        """If the raw data already has a 'ticker' column, it should be preserved."""
        source = StubDataSource()
        raw = make_raw_df()
        raw = raw.rename(columns={"RawOpen": "open", "RawHigh": "high",
                                   "RawLow": "low", "RawClose": "close",
                                   "RawAdjClose": "adj_close", "RawVolume": "volume"})
        raw["ticker"] = "ALREADY_SET"
        result = source._normalize("SPY", raw)
        assert (result["ticker"] == "ALREADY_SET").all()


# ---------------------------------------------------------------------------
# _normalize(): column ordering
# ---------------------------------------------------------------------------

class TestNormalizeColumnOrder:

    def test_columns_in_correct_order(self):
        source = StubDataSource()
        result = source._normalize("SPY", make_raw_df())
        assert list(result.columns) == StubDataSource.COLUMN_ORDER

    def test_missing_required_column_raises(self):
        """If a column in COLUMN_ORDER is absent after renaming, ValueError is raised."""
        source = StubDataSource()
        raw = make_raw_df().drop(columns=["RawAdjClose"])  # adj_close will be missing
        with pytest.raises(ValueError, match="missing expected columns"):
            source._normalize("SPY", raw)


# ---------------------------------------------------------------------------
# _normalize(): index handling
# ---------------------------------------------------------------------------

class TestNormalizeIndex:

    def test_index_name_is_date(self):
        source = StubDataSource()
        result = source._normalize("SPY", make_raw_df())
        assert result.index.name == "date"

    def test_tz_aware_index_stripped(self):
        """tz-aware index (e.g. UTC from some APIs) must be stripped to tz-naive."""
        source = StubDataSource()
        raw = make_raw_df(tz="UTC")
        result = source._normalize("SPY", raw)
        assert result.index.tz is None

    def test_index_is_datetimeindex(self):
        source = StubDataSource()
        result = source._normalize("SPY", make_raw_df())
        assert isinstance(result.index, pd.DatetimeIndex)

    def test_result_sorted_ascending(self):
        source = StubDataSource()
        raw = make_raw_df()
        # Reverse the rows to test that sort is applied
        raw = raw.iloc[::-1]
        result = source._normalize("SPY", raw)
        assert result.index.is_monotonic_increasing


# ---------------------------------------------------------------------------
# api_key_required default
# ---------------------------------------------------------------------------

class TestApiKeyRequired:

    def test_default_is_true(self):
        """BaseDataSource defaults api_key_required=True; subclasses opt out."""
        assert BaseDataSource.api_key_required is True

    def test_stub_overrides_to_false(self):
        assert StubDataSource.api_key_required is False