"""
tests/market_data/test_cache.py

Unit tests for tassall.market_data.cache.CacheUtil.

All tests use pytest's tmp_path fixture â€” no real .tassall_cache/ directory
is touched. Tests verify path construction, save/load round-trips,
staleness logic, and missing-file behavior.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from tassall.market_data.cache import CacheUtil
from tests.conftest import make_daily_prices

# ---------------------------------------------------------------------------
# cache_path()
# ---------------------------------------------------------------------------


class TestCachePath:
    def test_path_structure(self, tmp_path):
        """Source registry keys ("YF", "FRED") are the cache subdirectories —
        the Fetcher passes TickerConfig.source, matching .tassall_cache/YF/ etc."""
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        assert path == tmp_path / "YF" / "SPY.csv"

    def test_different_sources_produce_different_dirs(self, tmp_path):
        p1 = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        p2 = CacheUtil.cache_path(tmp_path, "FRED", "SPY")
        assert p1.parent != p2.parent

    def test_different_tickers_produce_different_files(self, tmp_path):
        p1 = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        p2 = CacheUtil.cache_path(tmp_path, "YF", "IEF")
        assert p1 != p2

    def test_hyphenated_ticker(self, tmp_path):
        """Tickers like BRK-B should produce valid filenames."""
        path = CacheUtil.cache_path(tmp_path, "YF", "BRK-B")
        assert path.name == "BRK-B.csv"


# ---------------------------------------------------------------------------
# exists()
# ---------------------------------------------------------------------------


class TestExists:
    def test_returns_false_when_no_file(self, tmp_path):
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        assert CacheUtil.exists(path) is False

    def test_returns_true_after_save(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        assert CacheUtil.exists(path) is True


# ---------------------------------------------------------------------------
# save() and load() round-trip
# ---------------------------------------------------------------------------


class TestSaveLoad:
    def test_round_trip_preserves_shape(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-12-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        loaded = CacheUtil.load(path)
        assert loaded.shape == df.shape

    def test_round_trip_preserves_adj_close_values(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-12-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        loaded = CacheUtil.load(path)
        pd.testing.assert_series_equal(
            loaded["adj_close"].reset_index(drop=True),
            df["adj_close"].reset_index(drop=True),
        )

    def test_round_trip_float_columns_are_float64(self, tmp_path):
        """CSV round-trips can silently change dtype; load() must restore float64."""
        df = make_daily_prices("SPY", "2020-01-02", "2020-06-30")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        loaded = CacheUtil.load(path)
        float_cols = loaded.select_dtypes(include=["float"]).columns
        for col in float_cols:
            assert loaded[col].dtype == "float64", (
                f"Column {col} has dtype {loaded[col].dtype}"
            )

    def test_round_trip_index_name_is_date(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-06-30")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        loaded = CacheUtil.load(path)
        assert loaded.index.name == "date"

    def test_round_trip_index_is_datetimeindex(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-06-30")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        loaded = CacheUtil.load(path)
        assert isinstance(loaded.index, pd.DatetimeIndex)

    def test_save_creates_parent_directories(self, tmp_path):
        """save() must create nested directories that don't exist yet."""
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        deep_path = tmp_path / "YF" / "SPY.csv"
        assert not deep_path.parent.exists()
        CacheUtil.save(deep_path, df)
        assert deep_path.exists()

    def test_load_missing_file_raises(self, tmp_path):
        path = CacheUtil.cache_path(tmp_path, "YF", "MISSING")
        with pytest.raises(Exception):
            CacheUtil.load(path)


# ---------------------------------------------------------------------------
# is_stale()
# ---------------------------------------------------------------------------


class TestIsStale:
    def test_fresh_file_is_not_stale(self, tmp_path):
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)
        assert CacheUtil.is_stale(path, max_age_hours=12) is False

    def test_old_file_is_stale(self, tmp_path):
        """Simulate a file modified 25 hours ago."""
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)

        # Backdate the file's mtime by 25 hours
        old_time = (datetime.now() - timedelta(hours=25)).timestamp()
        import os

        os.utime(path, (old_time, old_time))

        assert CacheUtil.is_stale(path, max_age_hours=12) is True

    def test_stale_threshold_is_respected(self, tmp_path):
        """A file 2 hours old should be stale with max_age_hours=1 but fresh with max_age_hours=3."""
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        CacheUtil.save(path, df)

        two_hours_ago = (datetime.now() - timedelta(hours=2)).timestamp()
        import os

        os.utime(path, (two_hours_ago, two_hours_ago))

        assert CacheUtil.is_stale(path, max_age_hours=1) is True
        assert CacheUtil.is_stale(path, max_age_hours=3) is False
