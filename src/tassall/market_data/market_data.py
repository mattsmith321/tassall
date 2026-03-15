"""
market_data.py — MarketData: the Market Data layer's public interface.

Responsibilities:
  - Accept a Model, iterate all TickerConfig objects across all universes
  - Delegate per-ticker fetching to Fetcher (cache, source routing, splicing)
  - Window the full-history cache to [start_date - warmup, end_date]
  - Build the availability mask from TickerConfig.valid_from / valid_to
  - Compute daily returns
  - Assemble and return PriceData

This is the only class other layers interact with. Layers above this one
never touch Fetcher, CacheUtil, or individual sources.

Resampling to trading_frequency does NOT happen here.
That is the Indicator layer's responsibility.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from tassall.contracts import Model, PriceData, TickerConfig
from tassall.market_data.fetcher import Fetcher

logger = logging.getLogger(__name__)


class MarketData:
    """
    Market Data layer orchestrator.

    Args:
        fetcher:  A fully-constructed Fetcher instance (with registry,
                  cache_dir, and force_refresh already configured).
                  Constructed and injected by the orchestrator.
        registry: The source registry dict (source key → BaseSource instance).
                  Required so MarketData can read source_frequency per source
                  when populating PriceData.source_frequencies.
    """

    def __init__(self, fetcher: Fetcher, registry: dict | None = None) -> None:
        self._fetcher = fetcher
        self._registry = registry or {}

    def fetch(self, model: Model) -> PriceData:
        """
        Fetch all price data required for a model run.

        Steps:
          1. Collect all unique TickerConfig objects from all universes
             plus risk_free and benchmark.
          2. Fetch each via Fetcher (cache → source → splice).
          3. Window to [model.start_date - warmup, model.end_date].
          4. Build adj_close price matrix (date × ticker).
          5. Build availability mask from valid_from / valid_to.
          6. Compute daily returns from adj_close.
          7. Return PriceData.

        Args:
            model: Fully hydrated Model dataclass from the Model Store layer.

        Returns:
            PriceData with daily prices, returns, and availability mask
            covering the warmup window through model.end_date.
        """
        all_configs = self._collect_configs(model)
        logger.info(
            "MarketData: fetching %d unique tickers for model '%s'",
            len(all_configs),
            model.name,
        )

        # Fetch full history for each ticker (deduplicated by ticker+source key)
        raw_by_ticker: dict[str, pd.DataFrame] = {}
        for config in all_configs:
            ticker = config.ticker
            logger.info("MarketData: processing ticker %s", ticker)
            df = self._fetcher.fetch(config)
            raw_by_ticker[ticker] = df

        # Determine the windowed date range
        window_start = self._warmup_start(model)
        window_end = model.end_date
        logger.info(
            "MarketData: windowing to %s → %s (warmup start → end_date)",
            window_start,
            window_end,
        )

        # Build the adj_close price matrix, windowed
        prices = self._build_price_matrix(raw_by_ticker, window_start, window_end)

        # Build availability mask
        availability = self._build_availability_mask(prices, all_configs)

        # Compute daily returns
        returns = prices.pct_change()

        tickers = list(prices.columns)
        actual_start = prices.index.min().date() if not prices.empty else window_start
        actual_end = prices.index.max().date() if not prices.empty else window_end

        source_frequencies = self._build_source_frequencies(all_configs, tickers)

        return PriceData(
            prices=prices,
            returns=returns,
            availability=availability,
            date_range=(actual_start, actual_end),
            tickers=tickers,
            source_frequencies=source_frequencies,
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _collect_configs(self, model: Model) -> list[TickerConfig]:
        """
        Gather all unique TickerConfig objects from the model.

        Uniqueness is by (ticker, source) pair. If the same ticker
        appears in multiple universes with the same source, it is fetched
        once. If it appears with different sources, both are fetched
        (unusual, but not prevented).

        Includes possession, offensive, defensive universes, plus
        risk_free_ticker and benchmark_ticker.
        """
        all_configs = (
            model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
            + [model.risk_free_ticker, model.benchmark_ticker]
        )

        seen: set[tuple[str, str | None]] = set()
        unique: list[TickerConfig] = []
        for config in all_configs:
            key = (config.ticker, config.source)
            if key not in seen:
                seen.add(key)
                unique.append(config)

        return unique

    def _warmup_start(self, model: Model) -> date:
        """
        Compute the earliest date needed for indicator warm-up.

        model.warmup_periods is in units of trading_frequency bars and equals
        max(lbp_lengths). However, pct_change(N) requires N+1 price points to
        produce a valid value (points at t-N through t-0). So the fetch must
        go back (warmup_periods + 1) bars from model.start_date.

        The conversion from bars to a calendar date is frequency-aware:
          ME    → relativedelta(months=N)   — exact calendar months
          W-*   → timedelta(weeks=N)        — exact weeks
          D / B → timedelta(days=N)         — exact days

        Any unrecognised frequency falls back to timedelta(days=N*31) which
        is intentionally generous to avoid under-fetching.
        """
        from dateutil.relativedelta import relativedelta

        n = model.warmup_periods + 1  # +1: pct_change(N) needs N+1 price points
        freq = model.trading_frequency

        if freq == "ME":
            delta = relativedelta(months=n)
        elif freq.startswith("W"):
            delta = timedelta(weeks=n)
        elif freq in ("D", "B"):
            delta = timedelta(days=n)
        else:
            # Quarterly, custom, or future frequencies — over-fetch conservatively
            logger.warning(
                "MarketData: unrecognised trading_frequency '%s' — "
                "using %d × 31 days for warmup window",
                freq, n,
            )
            delta = timedelta(days=n * 31)

        return model.start_date - delta

    def _build_price_matrix(
        self,
        raw_by_ticker: dict[str, pd.DataFrame],
        window_start: date,
        window_end: date,
    ) -> pd.DataFrame:
        """
        Build a date × ticker adj_close DataFrame, windowed to [window_start, window_end].

        Rows with all-NaN (dates where nothing traded) are dropped.
        Individual NaN cells within the window are preserved — the
        availability mask downstream handles per-ticker eligibility.
        """
        adj_close_series: dict[str, pd.Series] = {}
        for ticker, df in raw_by_ticker.items():
            if "adj_close" not in df.columns:
                logger.warning(
                    "MarketData: ticker %s has no adj_close column — skipping",
                    ticker,
                )
                continue
            series = df["adj_close"]
            # Window to the requested range
            series = series[
                (series.index >= pd.Timestamp(window_start))
                & (series.index <= pd.Timestamp(window_end))
            ]
            adj_close_series[ticker] = series

        prices = pd.DataFrame(adj_close_series)
        prices.index.name = "date"
        prices = prices.dropna(how="all")  # drop rows where every ticker is NaN
        return prices

    def _build_source_frequencies(
        self,
        configs: list[TickerConfig],
        tickers: list[str],
    ) -> dict[str, str]:
        """
        Build a ticker → source_frequency mapping for all tickers in PriceData.

        Looks up each ticker's source in the registry and reads source_frequency.
        Falls back to "D" (daily) if the source is not in the registry — this
        covers mock/stub sources in tests that do not register their sources.

        Args:
            configs: All TickerConfig objects collected for this model run.
            tickers: The ticker symbols present in the assembled price matrix.

        Returns:
            dict mapping ticker symbol → "D" or "ME".
        """
        config_by_ticker = {c.ticker: c for c in configs}
        result: dict[str, str] = {}
        for ticker in tickers:
            config = config_by_ticker.get(ticker)
            if config is None:
                result[ticker] = "D"
                continue
            source = self._registry.get(config.source)
            if source is None:
                logger.debug(
                    "MarketData: source '%s' for ticker '%s' not in registry — "
                    "defaulting source_frequencies to 'D'",
                    config.source,
                    ticker,
                )
                result[ticker] = "D"
            else:
                result[ticker] = source.source_frequency
        return result

    def _build_availability_mask(
        self,
        prices: pd.DataFrame,
        configs: list[TickerConfig],
    ) -> pd.DataFrame:
        """
        Build a bool DataFrame (date × ticker) indicating ticker eligibility.

        A ticker is unavailable on a given date if:
          - Its adj_close is NaN on that date, OR
          - The date falls outside TickerConfig.valid_from / valid_to bounds.

        The valid_from / valid_to bounds model asset inception dates and
        ETF-replacement windows (e.g. don't use VFINX before SPY had 1 year
        of history).
        """
        # Start with non-NaN mask
        availability = prices.notna()

        config_by_ticker = {c.ticker: c for c in configs}
        for ticker in prices.columns:
            config = config_by_ticker.get(ticker)
            if config is None:
                continue

            if config.valid_from is not None:
                too_early = prices.index < pd.Timestamp(config.valid_from)
                availability.loc[too_early, ticker] = False
                logger.debug(
                    "Availability: %s masked before %s (%d rows)",
                    ticker,
                    config.valid_from,
                    too_early.sum(),
                )

            if config.valid_to is not None:
                too_late = prices.index > pd.Timestamp(config.valid_to)
                availability.loc[too_late, ticker] = False
                logger.debug(
                    "Availability: %s masked after %s (%d rows)",
                    ticker,
                    config.valid_to,
                    too_late.sum(),
                )

        return availability