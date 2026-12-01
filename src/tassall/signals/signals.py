"""
Signal Layer — TASSALL
"The Playbook": consumes IndicatorData and Model, applies Dual Momentum rules
mechanically to produce SignalData.

Answers three questions per rebalance period:
  1. POSSESSION  — offensive or defensive stance? (Gate 1 absolute momentum check)
  2. OFFENSIVE   — if offensive, which top-T asset(s)?
  3. DEFENSIVE   — if defensive, which top-TD asset(s)?

All output represents end-of-period recommendations for the NEXT period.
No shift(1) here — that is the Allocation layer's responsibility.
No Gate 2 rf-vs-asset check for offensive selection — that is the Decision layer's
responsibility.
"""

from __future__ import annotations

import logging
from collections.abc import Hashable
from datetime import date
from typing import cast

import numpy as np
import pandas as pd

from tassall.contracts import (
    PERIOD_RETURN_COL,
    IndicatorData,
    Model,
    SignalData,
    Universe,
)

logger = logging.getLogger("tassall.signals")

# ---------------------------------------------------------------------------
# Universe string constants — matches contracts / ARCHITECTURE terminology
# ---------------------------------------------------------------------------
_UNIVERSE_POSSESSION = "possession"
_UNIVERSE_OFFENSIVE = "offensive"
_UNIVERSE_DEFENSIVE = "defensive"

_POSSESSION_OFFENSIVE = "offensive"
_POSSESSION_DEFENSIVE = "defensive"

_LBP_WEIGHT_PERF = "PERF"
_LBP_WEIGHT_RANK = "RANK"


# ===========================================================================
# Public entry point
# ===========================================================================


class SignalLayer:
    """Applies Dual Momentum signal rules to IndicatorData, producing SignalData."""

    def compute(self, indicators: IndicatorData, model: Model) -> SignalData:
        """
        Main entry point.  Called by the Orchestrator after IndicatorLayer.compute().

        Parameters
        ----------
        indicators : IndicatorData
            Output of the Indicator layer — by_universe DataFrames indexed at
            trading_frequency dates, MultiIndex columns (ticker, indicator_name).
        model : Model
            Hydrated model config.

        Returns
        -------
        SignalData
        """
        logger.debug("SignalLayer.compute() starting")

        possession_df, possession_winners = _compute_possession_signal(
            indicators, model
        )
        logger.debug("Possession signal:\n%s", possession_df.head())
        logger.debug("Possession signal tail:\n%s", possession_df.tail())

        offensive_df, ranking, returns = _compute_offensive_signal(indicators, model)
        logger.debug("Offensive signal:\n%s", offensive_df.head())
        logger.debug("Offensive signal tail:\n%s", offensive_df.tail())

        defensive_df = _compute_asset_signal(indicators, model, _UNIVERSE_DEFENSIVE)
        logger.debug("Defensive signal:\n%s", defensive_df.head())
        logger.debug("Defensive signal tail:\n%s", defensive_df.tail())

        by_universe = {
            _UNIVERSE_POSSESSION: possession_df,
            _UNIVERSE_OFFENSIVE: offensive_df,
            _UNIVERSE_DEFENSIVE: defensive_df,
        }

        result = SignalData(
            by_universe=by_universe,
            trading_frequency=indicators.trading_frequency,
            possession_winners=possession_winners,
            offensive_ranking=ranking,
            offensive_period_returns=returns,
        )

        logger.debug("SignalLayer.compute() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _extract_scores(universe_df: pd.DataFrame) -> pd.DataFrame:
    """
    Extract the flat (date × ticker) scores DataFrame from an IndicatorData
    universe DataFrame that has MultiIndex columns (ticker, indicator_name).

    Returns a DataFrame with simple ticker column names and the same index.
    """
    return universe_df.xs("lbp_score", axis=1, level="indicator")


def _missing_tickers(scores: pd.DataFrame, tickers: list[str]) -> list[str]:
    """Return requested tickers absent from the score columns."""
    return [t for t in tickers if t not in scores.columns]


def _absolute_possession_winners(
    beats_rf: pd.DataFrame,
    rf_scores: pd.DataFrame,
    all_nan_mask: pd.Series,
    index: pd.Index,
) -> pd.DataFrame:
    """Build the deduplicated ABSOLUTE winner frame with rf-role precedence."""
    rf_ticker = str(rf_scores.columns[0])
    winner_columns = list(
        dict.fromkeys([rf_ticker, *(str(column) for column in beats_rf.columns)])
    )
    winners = pd.DataFrame(False, index=index, columns=winner_columns, dtype=bool)
    for ticker in winner_columns:
        if ticker == rf_ticker:
            continue
        ticker_columns = beats_rf.columns.astype(str) == ticker
        winners[ticker] = beats_rf.loc[:, ticker_columns].any(axis=1)

    any_beats = beats_rf.any(axis=1)
    rf_nan_mask = rf_scores.isna().all(axis=1)
    winners[rf_ticker] = ~any_beats & ~all_nan_mask & ~rf_nan_mask
    winners.loc[all_nan_mask | rf_nan_mask, :] = False
    return winners


def _compute_possession_signal(
    indicators: IndicatorData, model: Model
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Gate 1: determine offensive vs. defensive stance for each rebalance period.

    ABSOLUTE mode (default):
      - Compare each possession asset's lbp_score against the risk-free lbp_score.
      - PERF: any asset_score > rf_score → "offensive"
      - RANK: any asset_score < rf_score → "offensive"  (lower rank = better)

    BREADTH mode (BAA/VAA):
      - Count possession assets with score > 0 (positive momentum).
      - If count >= possession_breadth_threshold → "offensive", else → "defensive".
      - Risk-free score is NOT used in this comparison.

    All assets fail check → "defensive". All-NaN row → NaN, warning logged.

    The possession assets are model.possession_tickers if non-empty,
    otherwise model.offensive_tickers (derived-possession case).

    Note: Gate 2 (individual offensive asset vs. rf check) is the Decision
    layer's responsibility and is NOT performed here.
    """
    # Possession signals run only for TAA strategies, which always carry a
    # taa_config (guaranteed by strategy dispatch).
    assert model.taa_config is not None

    possession_universe_df = indicators.by_universe[_UNIVERSE_POSSESSION]
    scores = _extract_scores(possession_universe_df)

    rf_ticker = model.risk_free_ticker.ticker

    if model.possession_tickers:
        asset_tickers = [tc.ticker for tc in model.possession_tickers]
    else:
        asset_tickers = [tc.ticker for tc in model.offensive_tickers]

    if model.taa_config.possession_mode == "BREADTH":
        missing = _missing_tickers(scores, asset_tickers)
        if missing:
            raise ValueError(
                f"Possession signal (BREADTH): tickers missing from "
                f"IndicatorData: {missing}"
            )
        asset_scores = scores[asset_tickers]
        result_series, winners = _possession_breadth_comparison(
            asset_scores,
            threshold=model.taa_config.possession_breadth_threshold,
            index=scores.index,
            start_date=model.start_date,
        )
    else:
        # ABSOLUTE mode — existing behavior
        missing = _missing_tickers(scores, asset_tickers + [rf_ticker])
        if missing:
            raise ValueError(
                f"Possession signal: expected tickers missing from IndicatorData: {missing}"
            )
        asset_scores = scores[asset_tickers]
        rf_scores = scores[[rf_ticker]]
        result_series, winners = _possession_comparison(
            asset_scores,
            rf_scores,
            model.taa_config.lbp(Universe.POSSESSION).weighting,
            scores.index,
            model.start_date,
        )

    return pd.DataFrame({"next_possession": result_series}, index=scores.index), winners


def _possession_comparison(
    asset_scores: pd.DataFrame,
    rf_scores: pd.DataFrame,
    weighting: str,
    index: pd.Index,
    start_date: date = date.min,
) -> tuple[pd.Series, pd.DataFrame]:
    """
    Core vectorised possession comparison. Returns the stance Series and a
    boolean per-ticker winners frame, both indexed like `index`.

    Separated from _compute_possession_signal for testability.

    Parameters
    ----------
    start_date : date
        Model start date (model.start_date). All-NaN rows before this date
        are warmup rows — logged at DEBUG. All-NaN rows on or after this
        date are live-period data gaps — logged at WARNING.
    """
    if weighting == _LBP_WEIGHT_PERF:
        beats_rf = asset_scores.gt(rf_scores.values)  # True where asset > rf
    elif weighting == _LBP_WEIGHT_RANK:
        beats_rf = asset_scores.lt(
            rf_scores.values
        )  # True where asset < rf (lower=better)
    else:
        raise ValueError(f"Unknown lbp_weighting: {weighting!r}")

    # any() treats NaN as False — unavailable tickers don't count as beating rf
    any_beats = beats_rf.any(axis=1)

    # Detect all-NaN rows: every asset AND rf is NaN on this date
    all_nan_mask = asset_scores.isna().all(axis=1) & rf_scores.isna().all(axis=1)

    # Build result with pandas/object dtype — avoids NumPy 2.x DTypePromotionError
    # that occurs when np.where tries to reconcile float (NaN) and str in one call.
    result = pd.Series(
        np.where(any_beats, _POSSESSION_OFFENSIVE, _POSSESSION_DEFENSIVE),
        index=index,
        name="next_possession",
        dtype=object,
    )

    # Overwrite all-NaN rows with NaN after construction — object dtype holds both.
    nan_dates = index[all_nan_mask]
    if len(nan_dates) > 0:
        result.loc[nan_dates] = np.nan
        warmup_nan = [d for d in nan_dates if d.date() < start_date]
        live_nan = [d for d in nan_dates if d.date() >= start_date]
        if warmup_nan:
            logger.debug(
                "Possession signal: %d warmup row(s) have no data (expected), "
                "%s to %s.",
                len(warmup_nan),
                warmup_nan[0].date(),
                warmup_nan[-1].date(),
            )
        if live_nan:
            logger.warning(
                "Possession signal: %d live-period row(s) had no data "
                "(all NaN scores), %s to %s.",
                len(live_nan),
                live_nan[0].date(),
                live_nan[-1].date(),
            )

    # The rf role takes precedence if it is also listed as a possession asset.
    # Missing-rf rows keep the conservative defensive stance but have no
    # faithful comparison winner to highlight.
    winners = _absolute_possession_winners(beats_rf, rf_scores, all_nan_mask, index)

    return result, winners


def _possession_breadth_comparison(
    asset_scores: pd.DataFrame,
    threshold: int,
    index: pd.Index,
    start_date: date = date.min,
) -> tuple[pd.Series, pd.DataFrame]:
    """
    BREADTH mode possession comparison.

    Counts how many possession assets have score > 0 (positive momentum).
    If count >= threshold → "offensive", else → "defensive".

    NaN scores do not count as positive (excluded from count).
    All-NaN row → NaN (conservative; warmup vs live-period gap logged).
    """

    def _row_to_possession(row: pd.Series, row_date: Hashable) -> str | float:
        valid = row.dropna()
        if valid.empty:
            if pd.Timestamp(row_date).date() >= start_date:
                logger.warning(
                    "Possession (BREADTH): all-NaN row at %s — no signal "
                    "produced for this period (NaN)",
                    row_date,
                )
            else:
                logger.debug("Possession (BREADTH): warmup NaN row at %s", row_date)
            return float("nan")

        n_positive = int((valid > 0).sum())
        return (
            _POSSESSION_OFFENSIVE if n_positive >= threshold else _POSSESSION_DEFENSIVE
        )

    result = pd.Series(
        [_row_to_possession(row, dt) for dt, row in asset_scores.iterrows()],
        index=index,
        dtype=object,
    )

    winner_columns = list(dict.fromkeys(str(column) for column in asset_scores.columns))
    positive = asset_scores.gt(0)
    winners = pd.DataFrame(False, index=index, columns=winner_columns, dtype=bool)
    offensive_mask = result.eq(_POSSESSION_OFFENSIVE)
    for ticker in winner_columns:
        ticker_columns = positive.columns.astype(str) == ticker
        winners[ticker] = positive.loc[:, ticker_columns].any(axis=1) & offensive_mask

    return result, winners


def _compute_offensive_signal(
    indicators: IndicatorData, model: Model
) -> tuple[pd.DataFrame, pd.DataFrame | None, pd.DataFrame | None]:
    if getattr(model, "period_loss_threshold", None) is None:
        return _compute_asset_signal(indicators, model, _UNIVERSE_OFFENSIVE), None, None
    frame = indicators.by_universe[_UNIVERSE_OFFENSIVE]
    if PERIOD_RETURN_COL not in frame.columns.get_level_values("indicator"):
        raise ValueError(
            "Offensive indicators require period_return when the screen is active"
        )
    scores = _extract_scores(frame)
    width = len(scores.columns)
    ranked = _rank_asset_scores(
        scores, model, _UNIVERSE_OFFENSIVE, max(model.num_assets, width)
    )
    ranking = ranked.iloc[:, :width].copy()
    ranking.columns = [f"rank_{i + 1}" for i in range(width)]
    returns = frame.xs(PERIOD_RETURN_COL, axis=1, level="indicator")
    return (
        ranked.iloc[:, : model.num_assets],
        ranking,
        returns.loc[:, ~returns.columns.duplicated()],
    )


def _compute_asset_signal(
    indicators: IndicatorData,
    model: Model,
    universe: str,
) -> pd.DataFrame:
    """
    Rank-based asset selection for offensive or defensive universe.

    Produces next_asset slots using model.num_assets for the offensive universe
    and model.num_defensive_assets for the defensive universe. Slots are NaN
    when fewer than the configured number of non-NaN tickers exist for that date.

    PERF mode: highest score wins (idxmax direction).
    RANK mode: lowest score wins (idxmin direction).

    All-NaN rows: all slots NaN, warning logged.
    """
    universe_df = indicators.by_universe[universe]
    scores = _extract_scores(universe_df)

    n = (
        model.num_assets
        if universe == _UNIVERSE_OFFENSIVE
        else model.num_defensive_assets
    )

    return _rank_asset_scores(scores, model, universe, n)


def _rank_asset_scores(
    scores: pd.DataFrame, model: Model, universe: str, n: int
) -> pd.DataFrame:
    assert model.taa_config is not None  # asset signals run only for TAA models
    weighting = model.taa_config.lbp(Universe(universe)).weighting
    # Build column names: next_asset_1, next_asset_2, ...
    slot_cols = [f"next_asset_{i + 1}" for i in range(n)]

    selected = _select_top_n(scores, weighting, n, universe, model.start_date)

    out = pd.DataFrame(selected, columns=slot_cols, index=scores.index)
    return out


def _select_top_n(
    scores: pd.DataFrame,
    weighting: str,
    n: int,
    universe_label: str,
    start_date: date = date.min,
) -> list[list[str | None]]:
    """
    For each row in `scores`, return the top-N ticker names sorted by score.
    NaN tickers are excluded before ranking.  Unfilled slots are None.

    Returns a list of lists (one inner list per date, length n).

    Parameters
    ----------
    scores      : date × ticker DataFrame of lbp_scores (may contain NaN)
    weighting   : "PERF" or "RANK"
    n           : number of slots to fill
    universe_label : used only for warning messages
    """
    if weighting not in (_LBP_WEIGHT_PERF, _LBP_WEIGHT_RANK):
        raise ValueError(f"Unknown lbp_weighting: {weighting!r}")

    ascending = weighting == _LBP_WEIGHT_RANK  # RANK: lower = better → sort ascending
    cols = scores.columns.to_numpy()
    arr = scores.to_numpy(dtype=float)
    row_count, column_count = arr.shape

    signed = arr if ascending else -arr
    order = np.argsort(signed, axis=1, kind="stable")
    valid_counts = (~np.isnan(arr)).sum(axis=1)

    selected = np.full((row_count, n), None, dtype=object)
    take = min(n, column_count)
    if take > 0:
        top_idx = order[:, :take]
        names = cols[top_idx]
        valid_slot = np.arange(take)[None, :] < valid_counts[:, None]
        selected[:, :take] = np.where(valid_slot, names, None)

    all_nan = valid_counts == 0
    gap_dates = scores.index[all_nan]
    warmup_gaps = [ts.date() for ts in gap_dates if ts.date() < start_date]
    live_gaps = [ts.date() for ts in gap_dates if ts.date() >= start_date]

    if warmup_gaps:
        logger.debug(
            "%s signal: %d warmup row(s) had no data (expected), %s to %s.",
            universe_label,
            len(warmup_gaps),
            warmup_gaps[0],
            warmup_gaps[-1],
        )
    if live_gaps:
        logger.warning(
            "%s signal: %d live-period row(s) had all tickers NaN "
            "(no signal produced), %s to %s.",
            universe_label,
            len(live_gaps),
            live_gaps[0],
            live_gaps[-1],
        )

    return cast(list[list[str | None]], selected.tolist())
