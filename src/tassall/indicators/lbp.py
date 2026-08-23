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
  native=D,  unit=M, trading=ME  → resample prices ME → pct_change(N) → done
  native=D,  unit=M, trading=W   → pct_change(N*21 days) on daily → resample W-FRI
  native=D,  unit=D, trading=ME  → pct_change(N days) on daily → resample ME
  native=D,  unit=D, trading=W   → pct_change(N days) on daily → resample W-FRI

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
        trading_calendar:  Canonical dates for daily-unit lookback counting.

    Returns:
        DataFrame with a single-level column index of ticker names,
        indexed at trading_frequency dates.
        Column values are lbp_score floats — higher is better for PERF,
        lower is better for RANK.
    """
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

    # Daily-unit scores accumulate on the full input index so mixed units stay
    # aligned, but terminal buckets must be formed from canonical rows only.
    # Otherwise a foreign weekend row can create a spurious following W-FRI.
    if "D" in config.units:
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

    Frequency matrix (decided 2026-03):
      ME / M  / ME  → pct_change(N) on ME-indexed prices     [trivial monthly]
      D  / M  / ME  → pct_change(N) on internally-resampled  [reindex back to daily]
                       ME prices, then reindexed to daily
      D  / M  / W   → pct_change(N * 21) on daily prices     [*21 approximation]
      D  / D  / ME  → pct_change(N) on daily prices
      D  / D  / W   → pct_change(N) on daily prices

    For the D/M/ME case: prices are resampled to ME for the pct_change
    computation (so we get true calendar-month returns, not approximate),
    then the result is reindexed back to the original daily index using
    forward-fill so it can be accumulated with daily-unit periods.
    """
    is_sub_monthly_trading = _is_sub_monthly(trading_frequency)

    if unit == "M":
        if source_frequency == "ME":
            return prices.pct_change(periods=length)  # exact, no round-trip
        elif is_sub_monthly_trading:
            # D/M/W: convert months to trading days, compute on daily prices.
            # This is the correct and intended approach for sub-monthly rebalance
            # on monthly-unit lookbacks (confirmed with PV author, 2019).
            periods = length * _TRADING_DAYS_PER_MONTH
            return prices.pct_change(periods=periods)
        else:
            # ME/M/ME and D/M/ME:
            # Resample to one price per calendar month, compute N-month returns,
            # then reindex back to the original daily index so this result can be
            # accumulated with daily-unit periods in the same weighted LBP sum.
            # The caller's final resample("ME").last() selects the month-end value,
            # so the output of THIS function is always ultimately indexed at calendar
            # month-ends regardless of what intermediate dates we use here.
            #
            # WHY "BME" (last business weekday of month) NOT "ME" (last calendar
            # day):
            #
            # Trading tickers do not have rows for weekends. When a calendar
            # month-end falls on a weekend - e.g. 2009-10-31 (Saturday) - that
            # date is not a trading date.
            #
            # resample("ME").last() produces output indexed at calendar month-ends,
            # correctly capturing the last trading day's PRICE VALUE (resample
            # includes all days up to and including the anchor, so Oct 30 Friday
            # is the last row in the Oct bucket, and its price is taken). However,
            # the INDEX DATE is 2009-10-31 - a date that does not exist in
            # prices.index.
            #
            # When pct_change() is applied and the result is reindexed back to
            # prices.index via ffill, Oct 31 cannot be matched, so the ffill
            # propagates the PREVIOUS month's (September's) return value across
            # every trading day in October. The caller's final resample("ME").last()
            # then reads October's last trading day (Oct 30) - which still holds
            # September's return. The LBP score for October is one month stale.
            #
            # This silent off-by-one affects weekend month-ends. The wrong Gate 1
            # decisions that result can cause large performance divergence between
            # daily-source and monthly-source models running identical logic.
            #
            # resample("BME").last() fixes the ordinary weekend case by anchoring
            # at the preceding business weekday. It does not use an exchange
            # calendar, so a BME anchor can still be absent when that weekday is
            # an exchange holiday. It is also in the future for an incomplete
            # terminal month. In either terminal case, pct_change already contains
            # the correct partial or true-close value, but the future/absent label
            # cannot survive the reindex back to the input dates.
            #
            # prices.index is an outer-joined, multi-source index and can also
            # contain foreign calendar month-end rows after the month's BME
            # weekday. Pandas assigns such a row to the NEXT BME bucket. Therefore
            # the terminal relabel requires BOTH a later anchor and the same year
            # and month as the last input date. The month guard rejects that
            # spurious next-month bucket. Only the terminal bucket is corrected;
            # absent anchors on interior buckets are tracked separately in #203.
            monthly_prices = prices.resample("BME").last()
            monthly_perf = monthly_prices.pct_change(periods=length)
            if len(prices.index):
                last_date = prices.index[-1]
                anchor = monthly_perf.index[-1]
                same_month = (anchor.year, anchor.month) == (
                    last_date.year,
                    last_date.month,
                )
                if anchor > last_date and same_month:
                    monthly_perf = monthly_perf.rename(index={anchor: last_date})
            # Reindex to original index, forward-filling monthly values to daily dates.
            return monthly_perf.reindex(prices.index, method="ffill")

    elif unit == "D":
        # D/D/ME and D/D/W: count only canonical genuine trading days,
        # then restore the input index for mixed-unit accumulation.
        calendar = prices.index if trading_calendar is None else trading_calendar
        clean = prices.reindex(calendar)
        perf = clean.pct_change(periods=length)
        return perf.reindex(prices.index, method="ffill")

    else:
        raise ValueError(
            f"Unknown LBP unit: '{unit}'. Supported units: 'M' (monthly), 'D' (daily)."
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
