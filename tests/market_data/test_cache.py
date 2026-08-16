"""
tests/market_data/test_cache.py

Unit tests for tassall.market_data.cache.CacheUtil.

All tests use pytest's tmp_path fixture â€” no real .tassall_cache/ directory
is touched. Tests verify path construction, save/load round-trips,
staleness logic, and missing-file behavior.
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta
from unittest.mock import patch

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

    def test_failed_write_preserves_destination_and_cleans_temp(
        self, tmp_path, monkeypatch
    ):
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        original = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        CacheUtil.save(path, original)
        before = path.read_bytes()

        def fail_write(*args, **kwargs):
            raise OSError("synthetic partial write")

        monkeypatch.setattr(pd.DataFrame, "to_csv", fail_write)
        with pytest.raises(OSError, match="synthetic partial write"):
            CacheUtil.save(path, original)

        assert path.read_bytes() == before
        assert list(path.parent.glob("*.tmp")) == []

    def test_success_uses_atomic_replace(self, tmp_path):
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        with patch("tassall.market_data.cache.os.replace", wraps=os.replace) as replace:
            CacheUtil.save(path, df)
        replace.assert_called_once()
        assert path.exists()

    def test_each_save_uses_a_distinct_temp_name(self, tmp_path):
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        temp_names: list[str] = []
        real_replace = os.replace

        def record_replace(source, destination):
            temp_names.append(str(source))
            real_replace(source, destination)

        with patch("tassall.market_data.cache.os.replace", side_effect=record_replace):
            CacheUtil.save(path, df)
            CacheUtil.save(path, df)

        assert len(set(temp_names)) == 2

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX file-mode bits only")
    def test_saved_file_honours_umask_not_mkstemp_0600(self, tmp_path):
        # mkstemp creates 0600; save() must restore the umask-derived mode a
        # normal open() would have produced (typically group/other-readable).
        path = CacheUtil.cache_path(tmp_path, "YF", "SPY")
        df = make_daily_prices("SPY", "2020-01-02", "2020-03-31")
        umask = os.umask(0)
        os.umask(umask)
        CacheUtil.save(path, df)
        assert (path.stat().st_mode & 0o777) == (0o666 & ~umask)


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
