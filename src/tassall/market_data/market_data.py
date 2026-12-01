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
from collections.abc import MutableMapping
from datetime import date, timedelta
from typing import AbstractSet

import pandas as pd
from dateutil.relativedelta import relativedelta

from tassall.contracts import (
    EXECUTION_MAX_NATIVE_GAP_DAYS,
    TRADE_EXECUTION_NEXT_CLOSE,
    TRADE_EXECUTION_SIGNAL_CLOSE,
    CoverageGap,
    Model,
    PriceData,
    TickerConfig,
    Universe,
)
from tassall.market_data.fetcher import CacheKey, Fetcher, WriteLock
from tassall.market_data.sources.base_source import BaseSource

logger = logging.getLogger(__name__)

MembershipKey = tuple[tuple[date, date | None], ...] | None
ConfigKey = tuple[
    str, str, "date | None", "date | None", MembershipKey, "ConfigKey | None"
]
RoleKey = tuple[ConfigKey, ...]
_CoverageRow = tuple[str, date, date, bool]
PriceDataKey = tuple[
    RoleKey,
    RoleKey,
    RoleKey,
    RoleKey,
    ConfigKey,
    ConfigKey,
    ConfigKey,
    date,
    date,
    int,
    str,
    str,
    tuple[str, ...],
    bool,
]


def _config_key(c: TickerConfig) -> ConfigKey:
    """Return the immutable recursive key for one ticker configuration."""
    return (
        c.ticker,
        c.source,
        c.valid_from,
        c.valid_to,
        c.membership,
        _config_key(c.backfill) if c.backfill is not None else None,
    )


def _role_key(configs: list[TickerConfig]) -> RoleKey:
    """Return an order-preserving key for one model ticker role."""
    return tuple(_config_key(c) for c in configs)


def _requires_clean_calendar(model: Model) -> bool:
    """Require clean dates for daily/weekly LBP or a sub-monthly loss screen."""
    if model.period_loss_threshold is not None and model.trading_frequency != "ME":
        return True
    taa_config = model.taa_config
    return taa_config is not None and any(
        {"D", "W"} & set(taa_config.lbp(universe).units) for universe in Universe
    )


def _model_has_membership(model: Model) -> bool:
    """Return whether a strategy-owned ticker carries membership windows."""
    return any(
        config.membership is not None
        for configs in (model.tickers, model.offensive_tickers)
        for config in configs
    )


def _pricedata_key(model: Model) -> PriceDataKey:
    """Return every model input that determines assembled PriceData."""
    return (
        _role_key(model.tickers),
        _role_key(model.possession_tickers),
        _role_key(model.offensive_tickers),
        _role_key(model.defensive_tickers),
        _config_key(model.risk_free_ticker),
        _config_key(model.benchmark_ticker),
        _config_key(model.inflation_ticker),
        model.start_date,
        model.end_date,
        model.warmup_days,
        model.trading_frequency,
        model.trade_execution,
        tuple(model.off_calendar_sources),
        # Preserves calendar-dependent raise vs full-index fallback on cache hits.
        _requires_clean_calendar(model),
    )


class DataCoverageError(ValueError):
    """
    Raised when a model-universe ticker has a significant internal data gap —
    a contiguous run of NaN rows within the simulation window that spans more
    than one full trading period (1.5× threshold).

    Trailing gaps do not raise; they are recorded as CoverageGap objects on
    PriceData.coverage_gaps for downstream warning/flagging. Leading-edge
    selectability is computed by Simulation from indicator scores.

    Caught per-model in Orchestrator.run_batch() — one model's coverage error
    does not abort the batch run.
    """


class TradingCalendarError(ValueError):
    """Raised when daily-unit LBP has no safe calendar-defining ticker."""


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

    def __init__(
        self, fetcher: Fetcher, registry: dict[str, BaseSource] | None = None
    ) -> None:
        self._fetcher = fetcher
        self._registry = registry or {}
        self._pricedata_cache: dict[PriceDataKey, PriceData] = {}

    def reset_batch_cache(self) -> None:
        """Discard assembled PriceData memoized for the preceding batch."""
        self._pricedata_cache.clear()

    def set_write_coordination(
        self,
        write_lock: WriteLock | None,
        refreshed_keys: MutableMapping[CacheKey, bool] | None,
    ) -> None:
        """Inject batch-runtime cache coordination into the Fetcher."""
        self._fetcher.set_write_coordination(write_lock, refreshed_keys)

    def fetch(
        self,
        model: Model,
        *,
        _exclude_model_sources: bool = False,
        _emit_coverage: bool = True,
        _use_batch_cache: bool = True,
    ) -> PriceData:
        """
        Fetch all price data required for a model run.

        Steps:
          1. Collect all unique TickerConfig objects from all universes
             plus risk_free, benchmark, and inflation references.
          2. Fetch each via Fetcher (cache → source → splice).
          3. Window to the earlier of indicator warmup or one month before
             model.start_date, through model.end_date.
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
        all_configs = self._collect_configs(
            model,
            exclude_model_sources=_exclude_model_sources,
        )
        cache_key = _pricedata_key(model)
        cached = self._cached_price_data(cache_key, model, _use_batch_cache)
        if cached is not None:
            return cached

        logger.info(
            "MarketData: fetching %d unique tickers for model '%s'",
            len(all_configs),
            model.name,
        )

        # Fetch full history for each ticker (deduplicated by ticker+source key)
        raw_by_ticker: dict[str, pd.DataFrame] = {}
        inflation_key = (model.inflation_ticker.ticker, model.inflation_ticker.source)
        independently_required_keys = {
            (config.ticker, config.source)
            for config in (
                model.tickers
                + model.possession_tickers
                + model.offensive_tickers
                + model.defensive_tickers
                + [model.risk_free_ticker, model.benchmark_ticker]
            )
        }
        for config in all_configs:
            ticker = config.ticker
            logger.debug("MarketData: processing ticker %s", ticker)
            try:
                df = self._fetcher.fetch(config)
            except FileNotFoundError:
                config_key = (config.ticker, config.source)
                if (
                    config_key == inflation_key
                    and inflation_key not in independently_required_keys
                ):
                    logger.warning(
                        "Inflation data unavailable for %s|%s; nominal metrics "
                        "will continue and real metrics will be unavailable",
                        config.source,
                        config.ticker,
                    )
                    continue
                raise
            raw_by_ticker[ticker] = df

        # Determine the windowed date range
        window_start = min(
            self._warmup_start(model),
            model.start_date - relativedelta(months=1),
        )
        window_end = model.end_date
        logger.info(
            "MarketData: windowing to %s → %s (fetch window start → end_date)",
            window_start,
            window_end,
        )

        # Build the adj_close price matrix, windowed
        prices, source_tickers, observation_bounds, native_indices = (
            self._build_price_matrix(
                raw_by_ticker, all_configs, window_start, window_end
            )
        )
        trading_calendar = _build_trading_calendar(
            prices.index,
            native_indices,
            model,
        )

        execution_prices: pd.DataFrame | None = None
        native_observations: dict[str, pd.Series] = {}
        terminal_observations: dict[str, pd.Timestamp | None] = {}
        if model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE:
            horizon = model.end_date + timedelta(days=EXECUTION_MAX_NATIVE_GAP_DAYS)
            execution_prices, _, _, _ = self._build_price_matrix(
                raw_by_ticker,
                all_configs,
                window_start,
                horizon,
            )
            execution_prices = execution_prices.ffill()
            native_observations, terminal_observations = _build_execution_provenance(
                raw_by_ticker,
                all_configs,
                window_start,
                horizon,
                model.end_date,
            )

        # Build availability mask BEFORE ffill — NaNs are meaningful here
        availability = self._build_availability_mask(prices, all_configs)

        # Check data coverage BEFORE ffill for the same reason — genuine NaN
        # runs are the signal. Only interior calendar-mismatch rows were filled
        # selectively in _build_price_matrix, so remaining NaNs — including
        # leading/trailing foreign rows — are real gaps.
        # Trailing gaps → CoverageGap entries on PriceData.
        # Significant internal gaps → DataCoverageError (aborts this model run).
        coverage_gaps = _check_coverage(
            prices,
            model,
            emit_trailing=_emit_coverage,
            trading_calendar=trading_calendar,
        )
        coverage_gaps = _append_partial_last_row_gaps(
            coverage_gaps,
            availability,
            trading_calendar,
            all_configs,
            model,
            enabled=_emit_coverage,
        )

        # Now ffill for calendar-mismatch gaps (safe after mask + coverage)
        prices = prices.ffill()

        # Compute daily returns from ffilled prices
        returns = prices.pct_change()

        tickers = list(prices.columns)
        actual_start = prices.index.min().date() if not prices.empty else window_start
        actual_end = prices.index.max().date() if not prices.empty else window_end

        source_frequencies = self._build_source_frequencies(all_configs, tickers)

        price_data = PriceData(
            prices=prices,
            returns=returns,
            availability=availability,
            date_range=(actual_start, actual_end),
            tickers=tickers,
            source_frequencies=source_frequencies,
            trading_calendar=trading_calendar,
            observation_bounds=observation_bounds,
            coverage_gaps=coverage_gaps,
            source_tickers=source_tickers,
            execution_prices=execution_prices,
            native_observations=native_observations,
            terminal_observations=terminal_observations,
        )
        self._store_price_data(cache_key, price_data, _use_batch_cache)
        return price_data

    def fetch_composite(
        self,
        model: Model,
        synthetic_series: dict[str, pd.Series],
        source_frequencies: dict[str, str],
        live_indexes: dict[str, pd.DatetimeIndex],
    ) -> PriceData:
        """Fetch real columns and assemble MODEL synthetic columns atomically."""
        if model.trade_execution != TRADE_EXECUTION_SIGNAL_CLOSE:
            raise ValueError(
                "Composite Market Data assembly requires trade_execution='signal_close'"
            )
        cache_key = _pricedata_key(model)
        cached = self._pricedata_cache.get(cache_key)
        if cached is not None:
            logger.debug(
                "MarketData: reusing composite PriceData for model '%s'",
                model.name,
            )
            return cached

        real = self.fetch(
            model,
            _exclude_model_sources=True,
            _emit_coverage=False,
            _use_batch_cache=False,
        )
        clamped_series, clamped_live = _clamp_synthetic_inputs(
            synthetic_series,
            live_indexes,
            model.end_date,
        )

        synthetic_prices = pd.DataFrame(clamped_series)
        merged_index = real.prices.index.union(synthetic_prices.index).sort_values()
        prices = real.prices.reindex(merged_index)
        for name in synthetic_series:
            prices[name] = synthetic_prices[name].reindex(merged_index)

        availability = real.availability.reindex(merged_index, fill_value=False)
        for name, live_index in clamped_live.items():
            availability[name] = merged_index.isin(live_index)

        all_configs = self._collect_configs(model)
        ordered_columns = list(
            dict.fromkeys(
                config.ticker
                for config in all_configs
                if config.ticker in prices.columns
            )
        )
        prices = prices.reindex(columns=ordered_columns).ffill()
        availability = availability.reindex(
            index=merged_index,
            columns=ordered_columns,
            fill_value=False,
        ).astype(bool)
        returns = prices.pct_change()

        frequencies = dict(real.source_frequencies)
        frequencies.update(source_frequencies)
        observation_bounds = dict(real.observation_bounds)
        for name, live_index in clamped_live.items():
            if not live_index.empty:
                observation_bounds[name] = (live_index.min(), live_index.max())

        source_tickers = _merge_source_tickers(
            real.source_tickers,
            merged_index,
            ordered_columns,
            clamped_live,
        )
        coverage_gaps = _composite_coverage_gaps(
            prices,
            availability,
            observation_bounds,
            real.trading_calendar,
            model,
        )
        coverage_gaps = _append_partial_last_row_gaps(
            coverage_gaps,
            availability,
            real.trading_calendar,
            all_configs,
            model,
            exclude=set(clamped_live),
        )
        actual_start = prices.index.min().date()
        actual_end = prices.index.max().date()
        price_data = PriceData(
            prices=prices,
            returns=returns,
            availability=availability,
            date_range=(actual_start, actual_end),
            tickers=ordered_columns,
            source_frequencies={name: frequencies[name] for name in ordered_columns},
            trading_calendar=real.trading_calendar,
            observation_bounds=observation_bounds,
            coverage_gaps=coverage_gaps,
            source_tickers=source_tickers,
            execution_prices=real.execution_prices,
            native_observations=real.native_observations,
            terminal_observations=real.terminal_observations,
        )
        self._pricedata_cache[cache_key] = price_data
        return price_data

    def _cached_price_data(
        self,
        cache_key: PriceDataKey,
        model: Model,
        enabled: bool,
    ) -> PriceData | None:
        """Return one enabled batch-cache hit and log its reuse."""
        cached = self._pricedata_cache.get(cache_key) if enabled else None
        if cached is not None:
            logger.debug(
                "MarketData: reusing assembled PriceData for model '%s'", model.name
            )
        return cached

    def _store_price_data(
        self,
        cache_key: PriceDataKey,
        price_data: PriceData,
        enabled: bool,
    ) -> None:
        """Store a completed PriceData only when batch caching is enabled."""
        if enabled:
            self._pricedata_cache[cache_key] = price_data

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _collect_configs(
        self,
        model: Model,
        *,
        exclude_model_sources: bool = False,
    ) -> list[TickerConfig]:
        """
        Gather all unique TickerConfig objects from the model.

        Uniqueness is by (ticker, source) pair. If the same ticker
        appears in multiple universes with the same source, it is fetched
        once. If it appears with different sources, both are fetched
        (unusual, but not prevented).

        Includes possession, offensive, defensive universes, plus
        risk_free_ticker, benchmark_ticker, and inflation_ticker.
        """
        all_configs = (
            model.tickers  # ASSET and PORTFOLIO
            + model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
            + [
                model.risk_free_ticker,
                model.benchmark_ticker,
                model.inflation_ticker,
            ]
        )

        seen: set[tuple[str, str | None]] = set()
        unique: list[TickerConfig] = []
        for config in all_configs:
            if exclude_model_sources and config.source == "MODEL":
                continue
            key = (config.ticker, config.source)
            if key not in seen:
                seen.add(key)
                unique.append(config)

        return unique

    def _warmup_start(self, model: Model) -> date:
        """Return the unit-aware calendar-day warmup boundary."""
        return model.start_date - timedelta(days=model.warmup_days)

    def _build_price_matrix(
        self,
        raw_by_ticker: dict[str, pd.DataFrame],
        configs: list[TickerConfig],
        window_start: date,
        window_end: date,
    ) -> tuple[
        pd.DataFrame,
        pd.DataFrame | None,
        dict[str, tuple[pd.Timestamp, pd.Timestamp]],
        dict[str, pd.Index],
    ]:
        """
        Returns (prices, source_tickers, observation_bounds, native_indices).
        source_tickers is None if no backfill was detected
        (all ticker columns equal their canonical key).
        observation_bounds records the first/last genuine non-NaN native
        observation surviving each ticker's valid_from/valid_to bounds.
        """
        adj_close_series: dict[str, pd.Series] = {}
        source_ticker_series: dict[str, pd.Series] = {}
        observation_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]] = {}
        native_indices: dict[
            str, pd.Index
        ] = {}  # ticker → windowed date index, pre-join
        native_observed_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]] = {}
        config_by_ticker = {config.ticker: config for config in configs}

        for ticker, df in raw_by_ticker.items():
            if "adj_close" not in df.columns:
                logger.warning(
                    "MarketData: ticker '%s' has no 'adj_close' column — "
                    "excluded from price matrix",
                    ticker,
                )
                continue
            series = df["adj_close"]
            series = series[
                (series.index >= pd.Timestamp(window_start))
                & (series.index <= pd.Timestamp(window_end))
            ]
            adj_close_series[ticker] = series
            native_indices[ticker] = series.index  # capture before join

            observed = series.dropna().index
            if len(observed):
                native_observed_bounds[ticker] = (
                    pd.Timestamp(observed.min()),
                    pd.Timestamp(observed.max()),
                )

            bounds = _observation_bounds(series, config_by_ticker.get(ticker))
            if bounds is not None:
                observation_bounds[ticker] = bounds

            # Extract ticker column for backfill provenance
            if "ticker" in df.columns:
                ticker_col = df["ticker"].reindex(series.index)
                source_ticker_series[ticker] = ticker_col

        prices = pd.DataFrame(adj_close_series)
        prices.index.name = "date"
        prices = prices.dropna(how="all")

        # Forward-fill calendar-mismatch NaNs only.
        # After the outer join, some rows exist solely because a source like
        # FRED|DTB3 publishes on holidays that equity sources omit. On those
        # rows, equity tickers have NaN — not because data is missing but because
        # they don't trade on that date. Fill only those foreign-row NaNs; leave
        # genuine gaps on native trading days intact for the availability mask.
        _ffill_foreign_rows(prices, native_indices, native_observed_bounds)

        # Build source_tickers only if any ticker has backfill provenance
        source_tickers_df: pd.DataFrame | None = None
        if source_ticker_series:
            st = pd.DataFrame(source_ticker_series)
            st = st.reindex(prices.index)  # align to combined price index

            # Apply same foreign-row ffill as prices
            _ffill_foreign_rows(st, native_indices, native_observed_bounds)

            # Only keep if at least one ticker has rows from a different source ticker
            has_backfill = any(
                ((st[col] != col) & st[col].notna()).any() for col in st.columns
            )
            if has_backfill:
                source_tickers_df = st

        return prices, source_tickers_df, observation_bounds, native_indices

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
                result[ticker] = source.frequency_for(ticker)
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

            if config.membership is not None:
                availability.loc[
                    ~_membership_mask(prices.index, config.membership), ticker
                ] = False

        return availability


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------


def _genuine_series(
    frame: pd.DataFrame,
    config: TickerConfig | None,
) -> pd.Series:
    """Return non-NaN native prices inside the ticker's validity bounds."""
    if "adj_close" not in frame.columns:
        return pd.Series(dtype=float)
    series = frame["adj_close"].dropna()
    if config is not None and config.valid_from is not None:
        series = series[series.index >= pd.Timestamp(config.valid_from)]
    if config is not None and config.valid_to is not None:
        series = series[series.index <= pd.Timestamp(config.valid_to)]
    return series


def _membership_mask(
    index: pd.Index,
    windows: tuple[tuple[date, date | None], ...],
) -> pd.Series:
    """Return an index-aligned mask for inclusive membership windows."""
    mask = pd.Series(False, index=index, dtype=bool)
    for start, end in windows:
        active = index >= pd.Timestamp(start)
        if end is not None:
            active &= index <= pd.Timestamp(end)
        mask |= active
    return mask


def _chain_is_off_calendar(
    config: TickerConfig,
    exclusions: set[str],
) -> bool:
    """Return whether any declared chain segment is calendar-excluded."""
    segment: TickerConfig | None = config
    while segment is not None:
        if f"{segment.source}|{segment.ticker}" in exclusions:
            return True
        segment = segment.backfill
    return False


def _calendar_from_tickers(
    tickers: list[str],
    native_indices: dict[str, pd.Index],
    prices_index: pd.Index,
) -> pd.DatetimeIndex:
    """Return the sorted native-date union for the requested tickers."""
    calendar = pd.DatetimeIndex([])
    for ticker in tickers:
        native = native_indices.get(ticker)
        if native is not None:
            calendar = calendar.union(
                pd.DatetimeIndex(native).intersection(prices_index)
            )
    # Index.union already returns a sorted, de-duplicated DatetimeIndex.
    return calendar


def _is_safe_calendar_ticker(
    config: TickerConfig,
    exclusions: set[str],
    off_calendar: set[str],
) -> bool:
    """Return whether a ticker is safe to use as a calendar fallback."""
    return config.ticker not in off_calendar and not _chain_is_off_calendar(
        config, exclusions
    )


def _build_trading_calendar(
    prices_index: pd.Index,
    native_indices: dict[str, pd.Index],
    model: Model,
) -> pd.DatetimeIndex:
    """Build the canonical trading calendar when one is determinable."""
    full_index = pd.DatetimeIndex(prices_index)
    exclusions = set(model.off_calendar_sources)
    references = {
        model.risk_free_ticker.ticker,
        model.inflation_ticker.ticker,
    }
    definers = (
        model.offensive_tickers + model.defensive_tickers + model.possession_tickers
    )
    off_calendar = {
        config.ticker
        for config in definers
        if _chain_is_off_calendar(config, exclusions)
    }
    surviving = list(
        dict.fromkeys(
            config.ticker
            for config in definers
            if config.ticker not in references and config.ticker not in off_calendar
        )
    )
    calendar = _calendar_from_tickers(surviving, native_indices, prices_index)
    if len(calendar):
        return calendar

    benchmark = model.benchmark_ticker
    if _is_safe_calendar_ticker(benchmark, exclusions, off_calendar):
        fallback = _calendar_from_tickers(
            [benchmark.ticker], native_indices, prices_index
        )
        if len(fallback):
            return fallback

    if _requires_clean_calendar(model):
        raise TradingCalendarError(
            f"Model '{model.name}': no clean trading calendar could be determined "
            "for calendar-dependent indicators; add a clean-calendar asset or adjust "
            "off_calendar_sources"
        )
    return full_index


def _build_execution_provenance(
    raw_by_ticker: dict[str, pd.DataFrame],
    configs: list[TickerConfig],
    window_start: date,
    horizon: date,
    end_date: date,
) -> tuple[dict[str, pd.Series], dict[str, pd.Timestamp | None]]:
    """Build bounded native series and full-history terminal proof metadata."""
    config_by_ticker = {config.ticker: config for config in configs}
    bounded: dict[str, pd.Series] = {}
    terminal: dict[str, pd.Timestamp | None] = {}
    start_ts = pd.Timestamp(window_start)
    horizon_ts = pd.Timestamp(horizon)
    end_ts = pd.Timestamp(end_date)

    for ticker, frame in raw_by_ticker.items():
        genuine = _genuine_series(frame, config_by_ticker.get(ticker))
        bounded[ticker] = genuine[
            (genuine.index >= start_ts) & (genuine.index <= horizon_ts)
        ].copy()
        post_end = genuine[genuine.index > end_ts]
        terminal[ticker] = (
            pd.Timestamp(post_end.index[0]) if not post_end.empty else None
        )

    return bounded, terminal


def _observation_bounds(
    series: pd.Series, config: "TickerConfig | None"
) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """
    First/last genuine non-NaN native observation surviving valid_from/valid_to.

    Returns None when no genuine observation survives windowing and the
    ticker's validity bounds (the caller then omits the ticker entirely).
    """
    observed_index = pd.DatetimeIndex(series.dropna().index)
    if config is not None and config.valid_from is not None:
        observed_index = observed_index[
            observed_index >= pd.Timestamp(config.valid_from)
        ]
    if config is not None and config.valid_to is not None:
        observed_index = observed_index[observed_index <= pd.Timestamp(config.valid_to)]
    if observed_index.empty:
        return None
    return pd.Timestamp(observed_index[0]), pd.Timestamp(observed_index[-1])


def _ffill_foreign_rows(
    frame: pd.DataFrame,
    native_indices: dict[str, pd.Index],
    native_observed_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]],
) -> None:
    """Forward-fill interior calendar-mismatch rows in place for each ticker.

    A row is *foreign* to a ticker when it is not one of the ticker's native
    rows (`native_indices`). Only foreign rows inside the ticker's non-NaN
    native span (`native_observed_bounds` — first/last non-NaN observation,
    NOT validity-trimmed; validity is enforced solely by the availability
    mask) are filled. Leading foreign rows already stay NaN (nothing precedes
    them); trailing foreign rows are left NaN so absence of data is not
    fabricated into flat periods. A ticker with no non-NaN observation fills
    nothing. (issue #106)
    """
    for ticker, native_idx in native_indices.items():
        if ticker not in frame.columns:
            continue
        bounds = native_observed_bounds.get(ticker)
        if bounds is None:
            continue  # no non-NaN observation → leave every foreign row NaN
        first_obs, last_obs = bounds
        interior = (frame.index >= first_obs) & (frame.index <= last_obs)
        foreign_mask = ~frame.index.isin(native_idx) & interior
        if foreign_mask.any():
            frame.loc[foreign_mask, ticker] = frame[ticker].ffill().loc[foreign_mask]


def _period_days_for_freq(freq: str) -> int:
    """Return the conservative calendar-day length of one trading period."""
    if freq == "ME":
        return 31
    elif freq.startswith("W"):
        return 7
    elif freq in ("D", "B"):
        return 1
    else:
        return 31


def _after_window_end(d: date, freq: str, end_date: date) -> bool:
    """Return whether d represents a period before the window end."""
    if freq == "ME":
        return (d.year, d.month) < (end_date.year, end_date.month)
    if freq.startswith("W"):
        return d.isocalendar()[:2] < end_date.isocalendar()[:2]
    return d < end_date


def _scan_internal_gaps(
    windowed: pd.Series,
    first_valid: date,
    last_valid: date,
    ticker: str,
    internal_threshold_days: int,
    period_days: int,
    freq: str,
) -> None:
    """Raise when a significant internal NaN run exists."""
    # Internal gaps — scan NaN runs between first_valid and last_valid
    inner = windowed[
        (windowed.index >= pd.Timestamp(first_valid))
        & (windowed.index <= pd.Timestamp(last_valid))
    ]
    is_nan = inner.isna()
    if not is_nan.any():
        return

    # Identify contiguous NaN runs using groupby of consecutive booleans
    nan_groups = (is_nan != is_nan.shift()).cumsum()
    for _, grp in inner.groupby(nan_groups):
        if not grp.isna().all():
            continue
        gap_start_ts = grp.index[0]
        gap_end_ts = grp.index[-1]
        gap_calendar_days = (gap_end_ts - gap_start_ts).days + 1
        if gap_calendar_days > internal_threshold_days:
            raise DataCoverageError(
                f"Ticker '{ticker}' has a significant internal data gap "
                f"from {gap_start_ts.date()} to {gap_end_ts.date()} "
                f"({gap_calendar_days} calendar days, threshold={internal_threshold_days}). "
                f"This exceeds 1.5 × one trading period ({period_days} days) for "
                f"trading_frequency='{freq}'. Refresh or repair the data source."
            )


def _emit_trailing_gaps(
    coverage_rows: list[_CoverageRow],
    model: Model,
    freq: str,
    *,
    horizon_override: date | None = None,
) -> list[CoverageGap]:
    """Build trailing-gap records against the run's coverage horizon."""
    valid_ends = [data_end for _, _, data_end, has_data in coverage_rows if has_data]
    if model.open_run:
        horizon = horizon_override or (max(valid_ends) if valid_ends else None)
    else:
        horizon = model.end_date

    gaps: list[CoverageGap] = []
    for ticker, data_start, data_end, has_data in coverage_rows:
        if not has_data:
            gaps.append(
                CoverageGap(
                    ticker=ticker,
                    gap_type="trailing",
                    data_start=data_start,
                    data_end=data_end,
                    window_start=model.start_date,
                    window_end=model.end_date,
                )
            )
        elif horizon is not None and _after_window_end(data_end, freq, horizon):
            gaps.append(
                CoverageGap(
                    ticker=ticker,
                    gap_type="trailing",
                    data_start=data_start,
                    data_end=data_end,
                    window_start=model.start_date,
                    window_end=horizon,
                )
            )
            logger.debug(
                "_check_coverage: %s trailing gap - data ends %s, horizon ends %s",
                ticker,
                data_end,
                horizon,
            )
    return gaps


def _canonical_membership_segments(
    windows: tuple[tuple[date, date | None], ...],
    model: Model,
    trading_calendar: pd.DatetimeIndex,
) -> list[tuple[date, date, bool]]:
    """Intersect membership windows with the run and canonicalize boundaries."""
    segments: list[tuple[date, date, bool]] = []
    for start, end in windows:
        literal_start = max(start, model.start_date)
        literal_end = min(end or model.end_date, model.end_date)
        rows = trading_calendar[
            (trading_calendar >= pd.Timestamp(literal_start))
            & (trading_calendar <= pd.Timestamp(literal_end))
        ]
        if len(rows):
            segments.append((rows[0].date(), rows[-1].date(), end is None))
    return segments


def _coverage_frontier(
    prices: pd.DataFrame,
    model: Model,
    configs: dict[str, TickerConfig],
    trading_calendar: pd.DatetimeIndex,
) -> date | None:
    """Return the open-run frontier across effective checked segments."""
    if not model.open_run:
        return model.end_date
    ends: list[date] = []
    for ticker in _checked_role_tickers(model):
        if ticker not in prices.columns:
            continue
        ends.extend(
            _effective_valid_ends(
                prices[ticker], configs.get(ticker), model, trading_calendar
            )
        )
    return max(ends) if ends else None


def _effective_valid_ends(
    series: pd.Series,
    config: TickerConfig | None,
    model: Model,
    trading_calendar: pd.DatetimeIndex,
) -> list[date]:
    """Return last valid dates from a ticker's effective coverage segments."""
    if config is not None and config.membership is not None:
        segments = _canonical_membership_segments(
            config.membership, model, trading_calendar
        )
        valid = [
            series.loc[pd.Timestamp(start) : pd.Timestamp(end)].dropna()
            for start, end, _ in segments
        ]
        return [frame.index[-1].date() for frame in valid if not frame.empty]
    valid = series.loc[
        pd.Timestamp(model.start_date) : pd.Timestamp(model.end_date)
    ].dropna()
    return [] if valid.empty else [valid.index[-1].date()]


def _check_membership_coverage(
    series: pd.Series,
    ticker: str,
    windows: tuple[tuple[date, date | None], ...],
    model: Model,
    trading_calendar: pd.DatetimeIndex,
    internal_threshold_days: int,
    period_days: int,
    open_horizon: date | None,
    emit_trailing: bool,
) -> list[CoverageGap]:
    """Validate and report coverage independently for each membership segment."""
    gaps: list[CoverageGap] = []
    for start, end, is_open in _canonical_membership_segments(
        windows, model, trading_calendar
    ):
        windowed = series.loc[pd.Timestamp(start) : pd.Timestamp(end)]
        valid = windowed.dropna()
        if valid.empty:
            if emit_trailing:
                gaps.append(CoverageGap(ticker, "trailing", start, start, start, end))
            continue
        first_valid = valid.index[0].date()
        last_valid = valid.index[-1].date()
        _scan_internal_gaps(
            windowed,
            first_valid,
            last_valid,
            ticker,
            internal_threshold_days,
            period_days,
            model.trading_frequency,
        )
        horizon = open_horizon if model.open_run and is_open else end
        if (
            emit_trailing
            and horizon is not None
            and _after_window_end(last_valid, model.trading_frequency, horizon)
        ):
            gaps.append(
                CoverageGap(
                    ticker,
                    "trailing",
                    first_valid,
                    last_valid,
                    start,
                    horizon,
                    membership_explained=not is_open,
                )
            )
    return gaps


def _checked_role_tickers(model: "Model") -> list[str]:
    """Coverage-checked role union in configured first-occurrence order.

    Model.tickers is the ASSET/PORTFOLIO traded list; the three universe
    lists cover TAA strategies. All four must be checked (GSG bugfix
    2026-07-19 - ASSET models previously escaped coverage checking).
    Benchmark, risk-free, and inflation reference roles are excluded.
    """
    return list(
        dict.fromkeys(
            config.ticker
            for config in (
                model.tickers
                + model.possession_tickers
                + model.offensive_tickers
                + model.defensive_tickers
            )
        )
    )


def _partial_candidates(
    availability: pd.DataFrame,
    configs: list[TickerConfig],
    model: Model,
    anchor: pd.Timestamp,
    exclude: AbstractSet[str],
) -> list[str]:
    """Return config-active checked tickers in first-occurrence order."""
    config_by_ticker = {config.ticker: config for config in configs}
    candidates: list[str] = []
    for ticker in _checked_role_tickers(model):
        if ticker not in availability.columns or ticker in exclude:
            continue
        if not _config_active_at(config_by_ticker.get(ticker), anchor.date()):
            continue
        candidates.append(ticker)
    return candidates


def _config_active_at(config: TickerConfig | None, anchor: date) -> bool:
    """Return whether validity and membership allow a ticker at one date."""
    if config is None:
        return True
    if config.valid_to is not None and config.valid_to < anchor:
        return False
    if config.valid_from is not None and config.valid_from > anchor:
        return False
    if config.membership is None:
        return True
    return any(
        start <= anchor and (end is None or anchor <= end)
        for start, end in config.membership
    )


def _partial_gap_bounds(
    bounded: pd.DataFrame, ticker: str, window_start: date
) -> tuple[date, date]:
    """Return in-bounds availability dates or the explicit empty fallback."""
    available = bounded.index[bounded[ticker]]
    if available.empty:
        return window_start, window_start
    return available[0].date(), available[-1].date()


def _last_canonical_row(
    trading_calendar: pd.DatetimeIndex, index: pd.Index
) -> pd.Timestamp | None:
    """Return the latest trading-calendar row present in index, if any.

    Walks the calendar from its end so the common case (the last canonical
    row is in the frame) resolves in one membership check instead of a full
    index intersection.
    """
    for ts in reversed(trading_calendar):
        if ts in index:
            return pd.Timestamp(ts)
    return None


def _detect_partial_last_row(
    availability: pd.DataFrame,
    trading_calendar: pd.DatetimeIndex,
    configs: list[TickerConfig],
    model: Model,
    exclude: AbstractSet[str] = frozenset(),
    trailing_tickers: AbstractSet[str] = frozenset(),
) -> list[CoverageGap]:
    """Return gaps for checked tickers missing from a split canonical last row."""
    anchor = _last_canonical_row(trading_calendar, availability.index)
    if anchor is None:
        return []
    candidates = _partial_candidates(availability, configs, model, anchor, exclude)
    anchor_row = availability.loc[anchor]
    fresh: list[str] = []
    stale: list[str] = []
    for ticker in candidates:
        (fresh if bool(anchor_row[ticker]) else stale).append(ticker)
    if not fresh or not stale:
        return []
    # Slice only after the split confirms a partial field — the common clean
    # fetch must not pay for a discarded frame.
    bounded = availability.loc[pd.Timestamp(model.start_date) : anchor]

    gaps: list[CoverageGap] = []
    for ticker in stale:
        if ticker in trailing_tickers:
            continue
        data_start, data_end = _partial_gap_bounds(bounded, ticker, model.start_date)
        gaps.append(
            CoverageGap(
                ticker=ticker,
                gap_type="partial",
                data_start=data_start,
                data_end=data_end,
                window_start=model.start_date,
                window_end=anchor.date(),
            )
        )
    return gaps


def _append_partial_last_row_gaps(
    coverage_gaps: list[CoverageGap],
    availability: pd.DataFrame,
    trading_calendar: pd.DatetimeIndex,
    configs: list[TickerConfig],
    model: Model,
    *,
    enabled: bool = True,
    exclude: AbstractSet[str] = frozenset(),
) -> list[CoverageGap]:
    """Append partial gaps after trailing detection when emission is enabled."""
    if not enabled:
        return coverage_gaps
    anchor = _last_canonical_row(trading_calendar, availability.index)
    trailing_tickers = {
        gap.ticker
        for gap in coverage_gaps
        if gap.gap_type == "trailing"
        and anchor is not None
        and gap.window_end >= anchor.date()
    }
    return coverage_gaps + _detect_partial_last_row(
        availability,
        trading_calendar,
        configs,
        model,
        exclude=exclude,
        trailing_tickers=trailing_tickers,
    )


def _coverage_inputs(
    prices: pd.DataFrame,
    model: "Model",
    trading_calendar: pd.DatetimeIndex | None,
    emit_trailing: bool,
) -> tuple[dict[str, TickerConfig], pd.DatetimeIndex, date | None]:
    """Assemble the config map, canonical calendar, and open-run frontier.

    The frontier feeds only trailing-gap emission; its per-ticker window
    scans are skipped entirely on the emit_trailing=False pre-pass.
    """
    configs = {
        config.ticker: config
        for config in (
            model.tickers
            + model.possession_tickers
            + model.offensive_tickers
            + model.defensive_tickers
        )
    }
    calendar = (
        pd.DatetimeIndex(prices.index) if trading_calendar is None else trading_calendar
    )
    open_horizon = (
        _coverage_frontier(prices, model, configs, calendar) if emit_trailing else None
    )
    return configs, calendar, open_horizon


def _check_coverage(
    prices: pd.DataFrame,
    model: "Model",
    *,
    emit_trailing: bool = True,
    trading_calendar: pd.DatetimeIndex | None = None,
) -> "list[CoverageGap]":
    """
    Check data coverage for model-universe tickers within [model.start_date, model.end_date].

    Two coverage conditions are detected:
      trailing  — last non-NaN row is before window_end
      internal  — a contiguous NaN run between first and last non-NaN rows whose
                  length exceeds 1.5 × the trading period in calendar days.
                  Internal gaps of this size raise DataCoverageError immediately.

    Only model-universe tickers (tickers + possession + offensive + defensive)
    are checked. Benchmark and risk-free tickers are excluded. A ticker with
    no valid rows inside the window emits a trailing gap.

    Args:
        prices: The windowed price matrix (full warmup window — not clipped to
                [start_date, end_date]).  Clipping to the simulation window is
                done internally.
        model:  The Model dataclass supplying start_date, end_date, trading_frequency,
                and universe ticker lists.

    Returns:
        List of CoverageGap for trailing gaps found. Empty = clean.

    Raises:
        DataCoverageError: if a significant internal gap is detected for any
                           model-universe ticker.
    """
    import math

    window_start = pd.Timestamp(model.start_date)
    window_end = pd.Timestamp(model.end_date)

    universe_tickers = _checked_role_tickers(model)

    # Internal-gap threshold: 1.5 × one trading period in calendar days.
    # For monthly models (ME) one period ≈ 30.5 days → threshold ≈ 46 days.
    # For daily models (D/B) one period = 1 day → threshold ≈ 2 days.
    # For weekly models (W-*) one period = 7 days → threshold ≈ 11 days.
    freq = model.trading_frequency
    period_days = _period_days_for_freq(freq)
    internal_threshold_days = math.ceil(period_days * 1.5)

    coverage_rows: list[_CoverageRow] = []
    membership_gaps: list[CoverageGap] = []
    configs, calendar, open_horizon = _coverage_inputs(
        prices, model, trading_calendar, emit_trailing
    )

    for ticker in sorted(universe_tickers):
        if ticker not in prices.columns:
            continue

        # Clip to simulation window
        series = prices[ticker]
        config = configs.get(ticker)
        if config is not None and config.membership is not None:
            membership_gaps.extend(
                _check_membership_coverage(
                    series,
                    ticker,
                    config.membership,
                    model,
                    calendar,
                    internal_threshold_days,
                    period_days,
                    open_horizon,
                    emit_trailing,
                )
            )
            continue
        windowed = series[(series.index >= window_start) & (series.index <= window_end)]

        valid = windowed.dropna()
        if valid.empty:
            # No valid rows inside the window: collect the trailing price gap.
            # Use the ticker's actual data range when it has rows outside the window (e.g.
            # warmup-only data for an asset delisted before start_date);
            # fall back to window bounds for an entirely NaN column.
            valid_full = series.dropna()
            if valid_full.empty:
                ds, de = model.start_date, model.start_date
            else:
                ds = valid_full.index[0].date()
                de = valid_full.index[-1].date()
            coverage_rows.append((ticker, ds, de, False))
            logger.debug(
                "_check_coverage: %s has no valid rows in window %s..%s "
                "(data range: %s..%s)",
                ticker,
                model.start_date,
                model.end_date,
                ds,
                de,
            )
            continue

        first_valid = valid.index[0].date()
        last_valid = valid.index[-1].date()

        _scan_internal_gaps(
            windowed,
            first_valid,
            last_valid,
            ticker,
            internal_threshold_days,
            period_days,
            freq,
        )
        coverage_rows.append((ticker, first_valid, last_valid, True))

    if not emit_trailing:
        return []
    return (
        _emit_trailing_gaps(
            coverage_rows,
            model,
            freq,
            horizon_override=open_horizon,
        )
        + membership_gaps
    )


def _clamp_terminal_synthetic(
    series: pd.Series,
    live_index: pd.DatetimeIndex,
    end_date: date,
) -> tuple[pd.Series, pd.DatetimeIndex]:
    """Move the one partial terminal bucket observation onto end_date."""
    end = pd.Timestamp(end_date)
    post_end = series.index[series.index > end]
    if post_end.empty:
        return series.copy(), live_index.copy()
    terminal = post_end[-1]
    adjusted = series.loc[series.index <= end].copy()
    adjusted.loc[end] = series.loc[terminal]
    adjusted = adjusted.sort_index()
    adjusted_live = live_index[live_index <= end]
    if terminal in live_index:
        adjusted_live = (
            adjusted_live.append(pd.DatetimeIndex([end])).unique().sort_values()
        )
    return adjusted, pd.DatetimeIndex(adjusted_live)


def _clamp_synthetic_inputs(
    synthetic_series: dict[str, pd.Series],
    live_indexes: dict[str, pd.DatetimeIndex],
    end_date: date,
) -> tuple[dict[str, pd.Series], dict[str, pd.DatetimeIndex]]:
    """Clamp every synthetic input and retain its adjusted genuine-live index."""
    clamped_series: dict[str, pd.Series] = {}
    clamped_live: dict[str, pd.DatetimeIndex] = {}
    for name, series in synthetic_series.items():
        adjusted, live_index = _clamp_terminal_synthetic(
            series,
            live_indexes[name],
            end_date,
        )
        clamped_series[name] = adjusted
        clamped_live[name] = live_index
    return clamped_series, clamped_live


def _merge_source_tickers(
    source_tickers: pd.DataFrame | None,
    index: pd.DatetimeIndex,
    columns: list[str],
    live_indexes: dict[str, pd.DatetimeIndex],
) -> pd.DataFrame | None:
    """Extend optional real splice provenance across synthetic columns."""
    if source_tickers is None:
        return None
    merged = source_tickers.reindex(index=index, columns=columns)
    for name, live_index in live_indexes.items():
        # reindex materializes the new synthetic columns as all-NaN float64;
        # label values need an object column or pandas rejects the assignment.
        column = pd.Series(float("nan"), index=index, dtype=object)
        column[index.isin(live_index)] = name
        merged[name] = column
    return merged


def _composite_coverage_gaps(
    prices: pd.DataFrame,
    availability: pd.DataFrame,
    observation_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]],
    trading_calendar: pd.DatetimeIndex,
    model: Model,
) -> list[CoverageGap]:
    """Return outer-seam coverage while honoring membership segments."""
    if _model_has_membership(model):
        return _check_coverage(
            prices.where(availability), model, trading_calendar=trading_calendar
        )
    rows = _composite_coverage_rows(model, availability, observation_bounds)
    return _emit_trailing_gaps(rows, model, model.trading_frequency)


def _composite_coverage_rows(
    model: Model,
    availability: pd.DataFrame,
    observation_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]],
) -> list[_CoverageRow]:
    """Build composite trailing-coverage inputs in checked-role order."""
    start = pd.Timestamp(model.start_date)
    end = pd.Timestamp(model.end_date)
    rows: list[_CoverageRow] = []
    for ticker in _checked_role_tickers(model):
        if ticker not in availability.columns:
            continue
        live = availability.loc[
            (availability.index >= start) & (availability.index <= end), ticker
        ]
        valid_index = live.index[live]
        if not valid_index.empty:
            rows.append((ticker, valid_index[0].date(), valid_index[-1].date(), True))
            continue
        bounds = observation_bounds.get(ticker)
        if bounds is None:
            data_start = model.start_date
            data_end = model.start_date
        else:
            data_start = bounds[0].date()
            data_end = bounds[1].date()
        rows.append((ticker, data_start, data_end, False))
    return rows
