"""
tests/market_data/test_base_source.py

Unit tests for tassall.market_data.sources.base_source.BaseSource.

Uses a concrete StubSource defined in this file rather than mocking
the ABC — testing the real _normalize() implementation is the goal.
"""

from __future__ import annotations

import pandas as pd
import pytest

from tassall.market_data.sources.base_source import BaseSource

# ---------------------------------------------------------------------------
# Minimal concrete stubs for testing BaseDataSource behavior
# ---------------------------------------------------------------------------


class StubSource(BaseSource):
    """Minimal concrete subclass. _fetch_raw is never called in these tests."""

    api_key_required = False

    COLUMN_MAPPINGS = {
        "RawOpen": "open",
        "RawHigh": "high",
        "RawLow": "low",
        "RawClose": "close",
        "RawAdjClose": "adj_close",
        "RawVolume": "volume",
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
        raise NotImplementedError(
            "StubSource._fetch_raw should not be called in unit tests"
        )


class MonthlyStubSource(BaseSource):
    """Concrete stub that declares itself as monthly-native."""

    api_key_required = False
    source_frequency = "ME"

    COLUMN_MAPPINGS = {}
    COLUMN_ORDER = ["ticker", "adj_close"]

    def _fetch_raw(self, ticker: str) -> pd.DataFrame:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Shared raw DataFrame factories
# ---------------------------------------------------------------------------


def make_raw_df(n: int = 5, tz: str | None = None) -> pd.DataFrame:
    """Build a raw DataFrame with StubSource's pre-mapping column names."""
    idx = pd.date_range("2020-01-02", periods=n, freq="B")
    if tz:
        idx = idx.tz_localize(tz)
    return pd.DataFrame(
        {
            "RawOpen": [100.0 + i for i in range(n)],
            "RawHigh": [101.0 + i for i in range(n)],
            "RawLow": [99.0 + i for i in range(n)],
            "RawClose": [100.5 + i for i in range(n)],
            "RawAdjClose": [100.5 + i for i in range(n)],
            "RawVolume": [1_000_000] * n,
        },
        index=idx,
    )


def make_monthly_raw_df(dates: list[str]) -> pd.DataFrame:
    """Build a minimal monthly raw DataFrame with arbitrary (possibly non-month-end) dates."""
    idx = pd.to_datetime(dates)
    return pd.DataFrame(
        {"adj_close": [100.0 + i for i in range(len(dates))]},
        index=idx,
    )


# ---------------------------------------------------------------------------
# source_name auto-derivation
# ---------------------------------------------------------------------------


class TestSourceName:
    def test_stub_source_name(self):
        assert StubSource.source_name == "Stub"

    def test_yfinance_source_name(self):
        from tassall.market_data.sources.yfinance_source import YFinanceSource

        assert YFinanceSource.source_name == "YFinance"

    def test_fred_source_name(self):
        from tassall.market_data.sources.fredapi_source import FredApiSource

        assert FredApiSource.source_name == "FredApi"

    def test_tiingo_source_name(self):
        from tassall.market_data.sources.tiingo_source import TiingoSource

        assert TiingoSource.source_name == "Tiingo"

    def test_source_name_is_class_variable(self):
        """source_name is on the class, not the instance."""
        source = StubSource()
        assert StubSource.source_name == source.source_name


# ---------------------------------------------------------------------------
# _normalize(): column renaming
# ---------------------------------------------------------------------------


class TestNormalizeColumnRename:
    def test_raw_columns_renamed(self):
        source = StubSource()
        raw = make_raw_df()
        result = source._normalize("SPY", raw)
        assert "adj_close" in result.columns
        assert "RawAdjClose" not in result.columns

    def test_ticker_column_added(self):
        source = StubSource()
        raw = make_raw_df()
        result = source._normalize("SPY", raw)
        assert "ticker" in result.columns
        assert (result["ticker"] == "SPY").all()

    def test_ticker_column_not_overwritten_if_present(self):
        """If the raw data already has a 'ticker' column, it should be preserved."""
        source = StubSource()
        raw = make_raw_df()
        raw = raw.rename(
            columns={
                "RawOpen": "open",
                "RawHigh": "high",
                "RawLow": "low",
                "RawClose": "close",
                "RawAdjClose": "adj_close",
                "RawVolume": "volume",
            }
        )
        raw["ticker"] = "ALREADY_SET"
        result = source._normalize("SPY", raw)
        assert (result["ticker"] == "ALREADY_SET").all()


# ---------------------------------------------------------------------------
# _normalize(): column ordering
# ---------------------------------------------------------------------------


class TestNormalizeColumnOrder:
    def test_columns_in_correct_order(self):
        source = StubSource()
        result = source._normalize("SPY", make_raw_df())
        assert list(result.columns) == StubSource.COLUMN_ORDER

    def test_missing_required_column_raises(self):
        """If a column in COLUMN_ORDER is absent after renaming, ValueError is raised."""
        source = StubSource()
        raw = make_raw_df().drop(columns=["RawAdjClose"])  # adj_close will be missing
        with pytest.raises(ValueError, match="missing expected columns"):
            source._normalize("SPY", raw)


# ---------------------------------------------------------------------------
# _normalize(): index handling
# ---------------------------------------------------------------------------


class TestNormalizeIndex:
    def test_index_name_is_date(self):
        source = StubSource()
        result = source._normalize("SPY", make_raw_df())
        assert result.index.name == "date"

    def test_tz_aware_index_stripped(self):
        """tz-aware index (e.g. UTC from some APIs) must be stripped to tz-naive."""
        source = StubSource()
        raw = make_raw_df(tz="UTC")
        result = source._normalize("SPY", raw)
        assert result.index.tz is None

    def test_index_is_datetimeindex(self):
        source = StubSource()
        result = source._normalize("SPY", make_raw_df())
        assert isinstance(result.index, pd.DatetimeIndex)

    def test_result_sorted_ascending(self):
        source = StubSource()
        raw = make_raw_df()
        # Reverse the rows to test that sort is applied
        raw = raw.iloc[::-1]
        result = source._normalize("SPY", raw)
        assert result.index.is_monotonic_increasing


# ---------------------------------------------------------------------------
# fetch(): public composition of _fetch_raw + _normalize
# ---------------------------------------------------------------------------


class TestFetch:
    def test_fetch_returns_normalized_frame(self):
        """fetch() must run _fetch_raw output through _normalize."""

        class FetchStubSource(StubSource):
            def _fetch_raw(self, ticker: str) -> pd.DataFrame:
                return make_raw_df()

        result = FetchStubSource().fetch("SPY")
        assert list(result.columns) == StubSource.COLUMN_ORDER
        assert result.index.name == "date"
        assert (result["ticker"] == "SPY").all()

    def test_fetch_empty_raw_returns_empty_normalized(self):
        """An empty raw frame must flow through fetch() without raising."""

        class EmptyStubSource(StubSource):
            def _fetch_raw(self, ticker: str) -> pd.DataFrame:
                return make_raw_df(n=0)

        result = EmptyStubSource().fetch("SPY")
        assert result.empty
        assert list(result.columns) == StubSource.COLUMN_ORDER


# ---------------------------------------------------------------------------
# TiingoSource API key resolution (raises before the lazy tiingo import,
# so no library or network is needed)
# ---------------------------------------------------------------------------


class TestTiingoKeyResolution:
    def test_no_key_no_env_raises(self, monkeypatch):
        monkeypatch.delenv("TIINGO_API_KEY", raising=False)
        from tassall.market_data.sources.tiingo_source import TiingoSource

        with pytest.raises(ValueError, match="TIINGO_API_KEY"):
            TiingoSource()


# ---------------------------------------------------------------------------
# api_key_required default
# ---------------------------------------------------------------------------


class TestApiKeyRequired:
    def test_default_is_true(self):
        """BaseDataSource defaults api_key_required=True; subclasses opt out."""
        assert BaseSource.api_key_required is True

    def test_stub_overrides_to_false(self):
        assert StubSource.api_key_required is False


# ---------------------------------------------------------------------------
# source_frequency — class variable default and overrides
# ---------------------------------------------------------------------------


class TestNativeFrequency:
    def test_default_source_frequency_is_daily(self):
        """BaseSource default is daily. Daily sources need not override."""
        assert StubSource.source_frequency == "D"

    def test_yfinance_source_frequency_is_daily(self):
        from tassall.market_data.sources.yfinance_source import YFinanceSource

        assert YFinanceSource.source_frequency == "D"

    def test_fred_source_frequency_is_daily(self):
        from tassall.market_data.sources.fredapi_source import FredApiSource

        assert FredApiSource.source_frequency == "D"

    def test_tiingo_source_frequency_is_daily(self):
        from tassall.market_data.sources.tiingo_source import TiingoSource

        assert TiingoSource.source_frequency == "D"

    def test_source_frequency_is_class_variable(self):
        """Accessible on both class and instance."""
        source = StubSource()
        assert source.source_frequency == "D"


# ---------------------------------------------------------------------------
# Monthly source normalization — month-end date snapping
# ---------------------------------------------------------------------------


class TestMonthlySourceNormalization:
    """
    Monthly-native sources must normalize their date index to true
    calendar month-end (not last business day, not whatever day the
    source happened to use).

    We test this via MonthlyStubSource (source_frequency="ME") and verify
    that _normalize() snaps arbitrary dates to true month-end.
    """

    def test_monthly_stub_source_frequency(self):
        assert MonthlyStubSource.source_frequency == "ME"

    def test_arbitrary_day_normalized_to_month_end(self):
        """
        Arbitrary mid-month dates must snap to the last calendar day of their month.
        2020-01-15 → 2020-01-31, 2020-02-10 → 2020-02-29, 2020-03-20 → 2020-03-31.
        """
        source = MonthlyStubSource()
        raw = make_monthly_raw_df(["2020-01-15", "2020-02-10", "2020-03-20"])
        result = source._normalize("CASH", raw)
        expected = pd.DatetimeIndex(
            pd.to_datetime(["2020-01-31", "2020-02-29", "2020-03-31"]),
            name="date",
        )
        pd.testing.assert_index_equal(result.index, expected)

    def test_already_month_end_unchanged(self):
        """
        Dates that are already true calendar month-end must not be shifted.
        MonthEnd(0) applied to a month-end date is a no-op.
        """
        source = MonthlyStubSource()
        raw = make_monthly_raw_df(["2020-01-31", "2020-02-29", "2020-03-31"])
        result = source._normalize("CASH", raw)
        expected = pd.DatetimeIndex(
            pd.to_datetime(["2020-01-31", "2020-02-29", "2020-03-31"]),
            name="date",
        )
        pd.testing.assert_index_equal(result.index, expected)

    def test_last_business_day_normalized_to_true_month_end(self):
        """
        2020-01-30 is a Thursday — the last business day of January 2020.
        It must be normalized to 2020-01-31, not left as 2020-01-30.
        This is the critical distinction between 'last business day' and
        'true calendar month-end'.
        """
        source = MonthlyStubSource()
        raw = make_monthly_raw_df(["2020-01-30"])
        result = source._normalize("CASH", raw)
        assert result.index[0] == pd.Timestamp("2020-01-31")

    def test_daily_source_dates_not_altered(self):
        """
        Daily sources must NOT have their dates shifted to month-end.
        Mid-month business-day dates must pass through unchanged.
        """
        source = StubSource()
        raw = make_raw_df(n=3)  # 2020-01-02, 2020-01-03, 2020-01-06 (business days)
        result = source._normalize("SPY", raw)
        assert result.index[0] == pd.Timestamp("2020-01-02")
