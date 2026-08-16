"""
cache.py — Cache utilities for the Market Data layer.

Cache structure:
    .tassall_cache/{source}/{ticker}.csv

One CSV per ticker per source. Cache validity is determined by file mtime.
The cache always stores the full available history fetched from the provider.
Date windowing to the model's start/end range happens in MarketData, not here.

The --force-refresh flag is handled by the Fetcher, which simply skips the
cache read. The cache is always written after a fresh fetch.
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


class CacheUtil:
    """
    Static utility class for reading and writing per-ticker CSV caches.

    All methods are stateless. The cache_dir root is passed in by the
    caller (Fetcher), keeping path construction flexible.
    """

    @staticmethod
    def cache_path(cache_dir: Path, source: str, ticker: str) -> Path:
        """
        Return the cache file path for a given source and ticker.

        Structure: {cache_dir}/{source}/{ticker}.csv

        Args:
            cache_dir: Root cache directory (e.g. Path(".tassall_cache"))
            source:    Source registry key, e.g. "YF" or "FRED" (used as
                       subdirectory — the Fetcher passes TickerConfig.source)
            ticker:    Ticker symbol, e.g. "SPY" (used as filename stem)
        """
        # Sanitize ticker for use as a filename (e.g. "BRK-B" → "BRK-B" is fine;
        # forward slashes would not be, but those don't appear in ticker symbols)
        return cache_dir / source / f"{ticker}.csv"

    @staticmethod
    def exists(cache_path: Path) -> bool:
        """Return True if the cache file exists."""
        return cache_path.exists()

    @staticmethod
    def is_stale(cache_path: Path, max_age_hours: int) -> bool:
        """
        Return True if the cache file is older than max_age_hours.

        Args:
            cache_path:    Path to the cache file (must exist).
            max_age_hours: Maximum acceptable age in hours.
        """
        mod_time = datetime.fromtimestamp(cache_path.stat().st_mtime)
        age = datetime.now() - mod_time
        return age > timedelta(hours=max_age_hours)

    @staticmethod
    def load(cache_path: Path) -> pd.DataFrame:
        """
        Load a cached DataFrame from CSV.

        Restores the DatetimeIndex and casts float columns to float64
        to guard against type drift that can occur after a CSV round-trip.

        Args:
            cache_path: Path to the CSV file.

        Returns:
            pd.DataFrame with DatetimeIndex named "date".

        Raises:
            Exception: Re-raises any read or parse error after logging.
        """
        logger.debug("Cache load: %s", cache_path)
        t0 = time.monotonic()
        try:
            df = pd.read_csv(cache_path, index_col=0, parse_dates=True)
            # Cast float-like columns to float64 to undo CSV type drift
            float_cols = df.select_dtypes(include=["float"]).columns
            df[float_cols] = (
                df[float_cols].apply(pd.to_numeric, errors="coerce").astype("float64")
            )
            df.index.name = "date"
            logger.debug(
                "Cache load complete: %d rows in %.3fs", len(df), time.monotonic() - t0
            )
            return df
        except Exception:
            logger.exception("Failed to load cache: %s", cache_path)
            raise

    @staticmethod
    def save(cache_path: Path, df: pd.DataFrame) -> None:
        """
        Save a DataFrame to the cache as CSV.

        Creates parent directories if they don't exist.

        Args:
            cache_path: Destination path.
            df:         DataFrame to persist.

        Raises:
            Exception: Re-raises any write error after logging.
        """
        logger.debug("Cache save: %s (%d rows)", cache_path, len(df))
        t0 = time.monotonic()
        temp_path: Path | None = None
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                prefix=f".{cache_path.name}.",
                suffix=".tmp",
                dir=cache_path.parent,
            )
            temp_path = Path(temp_name)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                df.to_csv(handle)
                handle.flush()
            # mkstemp creates the temp file 0600; restore the umask-derived mode
            # a normal open() (the prior df.to_csv path) produced, so cache files
            # keep their previous POSIX permissions. Effectively a no-op on Windows.
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(temp_path, 0o666 & ~umask)
            os.replace(temp_path, cache_path)
            logger.debug("Cache save complete in %.3fs", time.monotonic() - t0)
        except Exception:
            logger.exception("Failed to save cache: %s", cache_path)
            raise
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
