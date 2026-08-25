"""
lbp.py — Lookback Period (LBP) indicator computation.

Implements weighted momentum scoring for a single universe.

## What this module does

For each lookback period (length + unit + weight) defined in the model:
  1. Compute `pct_change(periods)` on the price series appropriate for that unit
  2. Rank the result across tickers (for RANK mode)
  3. Accumulate weighted_perf and weighted_rank running sums

After all periods are accumulated:
  - PERF mode  → return weighted_perf as the lbp_score
  - RANK mode  → return weighted_rank after tie-breaking as the lbp_score

## Frequency handling (decided 2026-03)

The output of this module is always indexed at trading_frequency.
The resample strategy depends on source_frequency and indicator unit:

  native=ME, unit=M, trading=ME  → resample prices ME → pct_change(N) → done
  native=D,  unit=M, trading=ME  → canonical rows → resample BME → pct_change(N)
  native=D,  unit=M, trading=W   → pct_change(N*21) on canonical rows → resample W-FRI
  native=D,  unit=D, trading=ME  → pct_change(N days) on daily → resample ME
  native=D,  unit=D, trading=W   → pct_change(N days) on daily → resample W-FRI
  native=D,  unit=W, trading=W-X → canonical rows → resample W-X → pct_change(N)
                                     → relabel to last canonical row

The *21 approximation for D/M/W is the correct and intended behaviour for
sub-monthly rebalance on monthly-unit lookbacks (confirmed with PV author 2019).

## Ticker scope per universe (decided 2026-03)

Possession  : compute on risk_free + possession + offensive; output includes risk_free
              (Signal layer uses risk_free score as comparison threshold)
Offensive   : compute on risk_free + possession + offensive; output restricted to
              offensive tickers only (risk_free excluded from output)
Defensive   : compute on defensive tickers only

## PERF vs RANK (decided 2026-03)

Indicator layer produces a single lbp_score column per ticker whose meaning depends
on lbp_weighting. The Signal layer does not need to know which mode was used —
it reads lbp_score and applies idxmax (PERF) or idxmin (RANK).

## Tie-breaking (decided 2026-03)

Tie-breaking lives in this module (Indicator layer), not Signal layer.
It is part of producing the correct lbp_score for RANK mode, not a selection concern.
Tie-breaker: the raw rank from the first lookback period (× its weight) replaces
the tied weighted rank values. Only triggered when two or more tickers share the
same minimum (best) rank on a given date.
"""

from __future__ import annotations

import pandas as pd

from tassall.contracts import LbpConfig, Model, Universe

# Trading day approximation for one calendar month.
# Used only for D/M/W — monthly-unit lookbacks on daily prices
# where sub-monthly rebalance requires a trading-day approximation.
_TRADING_DAYS_PER_MONTH: int = 21

# Standard LBP score column name in IndicatorData MultiIndex
LBP_SCORE_COL: str = "lbp_score"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def _accumulate_weighted_scores(
    compute_prices: pd.DataFrame,
    config: LbpConfig,
    source_frequency: str,
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame | None, float]:
    """Accumulate weighted performance and rank scores for all LBP periods."""
    lengths = config.lengths
    units = config.units
    weights = config.weights
    weighting = config.weighting

    weighted_perf = pd.DataFrame(
        0.0, index=compute_prices.index, columns=compute_prices.columns
    )
    weighted_rank = pd.DataFrame(
        0.0, index=compute_prices.index, columns=compute_prices.columns
    )

    rank_tie_breaker: pd.DataFrame | None = None
    tie_breaker_weight: float = 0.0

    for i, (length, unit, weight) in enumerate(zip(lengths, units, weights)):
        weight_fraction = weight / 100.0

        # Compute pct_change on the appropriate price series for this period
        perf = _compute_period_perf(
            prices=compute_prices,
            length=length,
            unit=unit,
            source_frequency=source_frequency,
            trading_frequency=trading_frequency,
            trading_calendar=trading_calendar,
        )

        rank = perf.rank(axis=1, method="average", ascending=False)

        weighted_perf += perf * weight_fraction
        weighted_rank += rank * weight_fraction

        # Capture the first period's rank as potential tie-breaker (RANK mode only)
        if i == 0 and weighting == "RANK":
            rank_tie_breaker = rank
            tie_breaker_weight = weight_fraction

    return weighted_perf, weighted_rank, rank_tie_breaker, tie_breaker_weight


def _select_scores(
    weighting: str,
    weighted_perf: pd.DataFrame,
    weighted_rank: pd.DataFrame,
    output_tickers: list[str],
    rank_tie_breaker: pd.DataFrame | None,
    tie_breaker_weight: float,
) -> pd.DataFrame:
    """Select PERF scores or tie-broken RANK scores before resampling."""
    if weighting == "PERF":
        scores = weighted_perf
    else:
        # Restrict to output tickers before tie-breaking.
        # Tie-breaking must operate only on the tickers that will be ranked,
        # not the full computation set (which may include risk_free for POSSESSION
        # and OFFENSIVE). This matches the original comment in xdm_strategy.py:
        # "Need to filter the columns to only include the universe tickers."
        filtered_rank = weighted_rank[
            [t for t in output_tickers if t in weighted_rank.columns]
        ].copy()
        assert rank_tie_breaker is not None, (
            "RANK mode requires at least one lookback period"
        )
        scores = _break_ranking_ties(
            filtered_rank, rank_tie_breaker, tie_breaker_weight
        )
    return scores


def compute_lbp(
    prices: pd.DataFrame,
    config: LbpConfig,
    universe: Universe,
    model: Model,
    source_frequency: str,
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """
    Compute the LBP indicator scores for a single universe.

    Args:
        prices:            date × ticker adj_close prices (full window, daily or ME).
                           Must include ALL tickers needed for this universe's
                           computation scope (see module docstring).
        config:            LbpConfig with lengths, units, weights, weighting.
        universe:          Which universe to compute for (used for ticker scope).
        model:             Model (used for ticker scope resolution only).
        source_frequency:  "D" or "ME" — the native frequency of the price data.
        trading_frequency: pandas offset alias (e.g. "ME").
        trading_calendar:  Canonical dates for daily-unit lookback counting
                           and monthly/weekly bucket values and anchors.

    Returns:
        DataFrame with a single-level column index of ticker names,
        indexed at trading_frequency dates.
        Column values are lbp_score floats — higher is better for PERF,
        lower is better for RANK.
    """
    if "W" in config.units and trading_calendar is None:
        raise ValueError("Weekly-unit LBP requires an explicit trading_calendar")

    weighting = config.weighting
    calendar = prices.index if trading_calendar is None else trading_calendar

    # Resolve ticker scope for this universe
    compute_tickers, output_tickers = _resolve_ticker_scope(model, universe)

    # Slice to only the tickers we need for computation
    compute_prices = prices[[t for t in compute_tickers if t in prices.columns]].copy()

    weighted_perf, weighted_rank, rank_tie_breaker, tie_breaker_weight = (
        _accumulate_weighted_scores(
            compute_prices,
            config,
            source_frequency,
            trading_frequency,
            calendar,
        )
    )

    # Select output path based on weighting
    scores = _select_scores(
        weighting,
        weighted_perf,
        weighted_rank,
        output_tickers,
        rank_tie_breaker,
        tie_breaker_weight,
    )

    # Calendar-dependent scores accumulate on the full input index so mixed units stay
    # aligned, but terminal buckets must be formed from canonical rows only.
    # Otherwise a foreign weekend row can create a spurious following W-FRI.
    if {"D", "W"} & set(config.units):
        scores = scores.reindex(calendar)

    # Resample scores to trading_frequency (may already be at the right frequency
    # if prices were pre-resampled, but resample("ME").last() on ME data is a no-op)
    scores = scores.resample(trading_frequency).last()

    # Return only output tickers
    output_cols = [t for t in output_tickers if t in scores.columns]
    return scores[output_cols]


# ---------------------------------------------------------------------------
# Period performance computation (frequency matrix)
# ---------------------------------------------------------------------------


def _compute_period_perf(
    prices: pd.DataFrame,
    length: int,
    unit: str,
    source_frequency: str,
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex | None = None,
) -> pd.DataFrame:
    """
    Compute pct_change for a single lookback period, handling the full
    frequency matrix of (native, unit, trading) combinations.

    CRITICAL: always returns a DataFrame with the SAME index as the input
    `prices` — never a resampled index. Resampling to trading_frequency is
    the caller's responsibility, done once after all periods are accumulated.
    This ensures mixed-unit LBPs (e.g. 30D + 12M) can be safely added
    together row-by-row without index misalignment.

    Frequency matrix (decided 2026-03; D/M/ME anchoring revised 2026-08, #203):
      ME / M  / ME  → pct_change(N) on ME-indexed prices     [trivial monthly]
      D  / M  / ME  → canonical rows → resample BME →        [reindex back to daily]
                       pct_change(N) → calendar-anchor buckets
      D  / M  / W   → pct_change(N * 21) on canonical rows   [*21 approximation]
      D  / D  / ME  → pct_change(N) on daily prices
      D  / D  / W   → pct_change(N) on daily prices
      D  / W  / W-X → canonical rows → resample W-X → pct_change(N)
                       → relabel buckets to last canonical row

    For the D/M/ME case: prices are first sub-selected to the trading calendar
    (falling back to the input index), resampled to BME buckets for the
    pct_change computation (true calendar-month returns, not approximate),
    and every bucket is relabeled to its last in-bucket canonical row (with a
    same-month guard dropping cross-month fallback buckets) before the result
    is reindexed back to the original daily index using forward-fill so it can
    be accumulated with daily-unit periods.
    """
    is_sub_monthly_trading = _is_sub_monthly(trading_frequency)

    if unit == "M":
        if source_frequency == "ME":
            return prices.pct_change(periods=length)  # exact, no round-trip
        elif is_sub_monthly_trading:
            # D/M/W: convert months to trading days and count them on canonical
            # trading-calendar rows, exactly like the daily-unit branch below.
            # Counting on the raw outer-joined index lets foreign rows shrink
            # the effective window (#232). The length * 21 convention itself is
            # correct for sub-monthly rebalance on monthly-unit lookbacks
            # (confirmed with PV author, 2019; empirically vs PV, 2026-08).
            calendar = prices.index if trading_calendar is None else trading_calendar
            clean = prices.reindex(calendar)
            periods = length * _TRADING_DAYS_PER_MONTH
            perf = clean.pct_change(periods=periods)
            return perf.reindex(prices.index, method="ffill")
        else:
            # D/M/ME: compute monthly returns from canonical trading-calendar rows,
            # then restore the original index for mixed-unit accumulation. BME keeps
            # ordinary weekend month-ends on the preceding business weekday, but it
            # is not exchange-aware: its label can still be a holiday or a future
            # date in an incomplete terminal month. Relabel every bucket to its last
            # canonical row so the value survives the final reindex.
            #
            # A foreign weekend month-end in the full outer-joined price index is
            # assigned to the following BME bucket. Clean calendars exclude it. In
            # the full-index fallback, the same-month guard below drops that
            # cross-month bucket instead of letting it overwrite the true month.
            calendar = prices.index if trading_calendar is None else trading_calendar
            clean_index = calendar.intersection(prices.index)
            clean = prices.reindex(clean_index)
            monthly_prices = clean.resample("BME").last()
            monthly_perf = monthly_prices.pct_change(periods=length)

            bucket_anchors = (
                pd.Series(clean.index, index=clean.index)
                .resample("BME")
                .last()
                .dropna()
            )
            anchor_dates = pd.DatetimeIndex(bucket_anchors.array)
            same_month = (bucket_anchors.index.year == anchor_dates.year) & (
                bucket_anchors.index.month == anchor_dates.month
            )
            valid_buckets = bucket_anchors.index[same_month]
            monthly_perf = monthly_perf.loc[valid_buckets]
            monthly_perf.index = anchor_dates[same_month]
            # Reindex to original index, forward-filling monthly values to daily dates.
            return monthly_perf.reindex(prices.index, method="ffill")

    elif unit == "D":
        # D/D/ME and D/D/W: count only canonical genuine trading days,
        # then restore the input index for mixed-unit accumulation.
        calendar = prices.index if trading_calendar is None else trading_calendar
        clean = prices.reindex(calendar)
        perf = clean.pct_change(periods=length)
        return perf.reindex(prices.index, method="ffill")

    elif unit == "W":
        if trading_calendar is None:
            raise ValueError("Weekly-unit LBP requires an explicit trading_calendar")
        clean_index = trading_calendar.intersection(prices.index)
        clean = prices.reindex(clean_index)
        weekly_prices = clean.resample(trading_frequency).last()
        weekly_perf = weekly_prices.pct_change(periods=length)

        bucket_anchors = (
            pd.Series(clean.index, index=clean.index)
            .resample(trading_frequency)
            .last()
            .dropna()
        )
        weekly_perf = weekly_perf.loc[bucket_anchors.index]
        weekly_perf.index = pd.DatetimeIndex(bucket_anchors.array)
        return weekly_perf.reindex(prices.index, method="ffill")

    else:
        raise ValueError(
            f"Unknown LBP unit: '{unit}'. Supported units: 'M', 'D', and 'W'."
        )


def _is_sub_monthly(trading_frequency: str) -> bool:
    """Return True if trading_frequency is finer than monthly."""
    _SUB_MONTHLY = frozenset(
        {
            "D",
            "B",
            "W",
            "W-MON",
            "W-TUE",
            "W-WED",
            "W-THU",
            "W-FRI",
        }
    )
    return trading_frequency in _SUB_MONTHLY


# ---------------------------------------------------------------------------
# Ticker scope resolution
# ---------------------------------------------------------------------------


def _resolve_ticker_scope(
    model: Model,
    universe: Universe,
) -> tuple[list[str], list[str]]:
    """
    Return (compute_tickers, output_tickers) for the given universe.

    compute_tickers: the full set of tickers needed for pct_change computation
                     (may be wider than output — includes risk_free for context)
    output_tickers:  the tickers that appear in the returned score DataFrame

    Rules (decided 2026-03, confirmed against xdm_strategy.py):
      POSSESSION  compute = risk_free + possession + offensive
                  output  = risk_free + (possession or offensive)
      OFFENSIVE   compute = risk_free + possession + offensive
                  output  = offensive only
      DEFENSIVE   compute = defensive
                  output  = defensive

    The risk_free ticker is included in POSSESSION output because the Signal
    layer uses its lbp_score as the absolute momentum comparison threshold.
    It is excluded from OFFENSIVE and DEFENSIVE output since it is not ranked
    in those universes.
    """
    rf = model.risk_free_ticker.ticker
    poss = [tc.ticker for tc in model.possession_tickers]
    off = [tc.ticker for tc in model.offensive_tickers]
    defn = [tc.ticker for tc in model.defensive_tickers]

    if universe == Universe.POSSESSION:
        compute = list(dict.fromkeys([rf] + poss + off))  # deduplicated, ordered
        output = list(dict.fromkeys([rf] + (poss if poss else off)))
    elif universe == Universe.OFFENSIVE:
        compute = list(dict.fromkeys([rf] + poss + off))
        output = off
    elif universe == Universe.DEFENSIVE:
        compute = defn
        output = defn
    else:
        raise ValueError(f"Unknown universe: {universe}")

    return compute, output


# ---------------------------------------------------------------------------
# Tie-breaking (RANK mode only)
# ---------------------------------------------------------------------------


def _break_ranking_ties(
    rankings: pd.DataFrame,
    tie_breaker: pd.DataFrame,
    tie_breaker_weight: float,
) -> pd.DataFrame:
    """
    Resolve ties in a weighted-rank DataFrame.

    A tie exists on a given date when two or more tickers share the same
    minimum (best) weighted rank value.  For those tickers on those dates,
    replace their weighted rank with their raw rank from the first lookback
    period (× its weight).

    This is a direct translation of break_ranking_ties() from xdm_strategy.py,
    kept in the Indicator layer because it is part of producing the correct
    lbp_score, not a selection decision.

    Args:
        rankings:           date × ticker weighted rank DataFrame (output tickers only)
        tie_breaker:        raw rank from the first lookback period (full compute set)
        tie_breaker_weight: weight of the first lookback period (as a fraction, not %)

    Returns:
        rankings DataFrame with tied values replaced by first-period rank scores.
        Modified in place and returned (caller already has a .copy()).
    """
    rank_values = rankings.to_numpy()
    min_rank = rankings.min(axis=1).to_numpy()

    # Boolean mask: True where a ticker is tied for best rank on this date
    ties = rank_values == min_rank[:, None]
    tie_counts = ties.sum(axis=1)
    need_breaking = tie_counts > 1

    if not need_breaking.any():
        return rankings

    for ticker in rankings.columns:
        if ticker not in tie_breaker.columns:
            continue
        # Rows where this ticker is tied for first AND tie-breaking is needed
        tie_condition = need_breaking & (rankings[ticker] == min_rank)
        if tie_condition.any():
            rankings.loc[tie_condition, ticker] = (
                tie_breaker.loc[tie_condition, ticker] * tie_breaker_weight
            )

    return rankings
