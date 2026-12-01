"""
decisions.py — Decision layer entry point.

The Decision layer is the "Sideline": it consumes SignalData and either
confirms or overrides the Signal layer's mechanical recommendations based
on real-world field conditions (drawdown thresholds, Gate 2 checks, etc.).

## Current implementation

A configured period-loss screen selects the best eligible offensive assets
and records substitutions. Membership models also fall back to available
defensive selections when an offensive-possession row has no offensive pick.

## What is deferred

The following are explicitly deferred pending a decision-flags design session:
  - Gate 2 check (individual offensive asset vs. risk-free lbp_score)
  - Asset-level drawdown threshold
  - Model-level drawdown threshold (TIMEOUT)
  - AUDIBLE and TURNOVER transition-period overrides
  - Other PUNT fallbacks (Gate 2 fail / all assets DD-disqualified)
  - "Decision flags" parameter design in Model

See docs/decisions/2026-03.md entry [2026-03] Decision Layer — Pass-Through.

## DecisionData contract

DecisionData.decisions  — date × {signal_reason, final_reason, overridden,
                           override_cause} DataFrame, one row per rebalance period.
DecisionData.final_assets — date × slot DataFrame, mirrors SignalData offensive/
                            defensive selections at max sleeve width based on
                            confirmed possession.
DecisionData.universe_assets - dict keyed "offensive"/"defensive", carrying
                               each sleeve's unshifted next_asset frames.
DecisionData.final_possession — pd.Series, date → "offensive"|"defensive"|NaN.
DecisionData.trading_frequency — carried forward from SignalData.

## Patterns

- DecisionLayer class with a single compute() method
- Internal helpers as module-level functions for testability
- DEBUG logging via logging.getLogger("tassall.decisions")
- No dataclasses defined here — all imports from tassall.contracts
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from tassall.contracts import DecisionData, DecisionReason, Model, SignalData

logger = logging.getLogger("tassall.decisions")

# Column names in DecisionData.decisions DataFrame
_COL_SIGNAL_REASON = "signal_reason"
_COL_FINAL_REASON = "final_reason"
_COL_OVERRIDDEN = "overridden"
_COL_OVERRIDE_CAUSE = "override_cause"

# Possession string values — mirror Signal layer constants
_POSSESSION_OFFENSIVE = "offensive"
_POSSESSION_DEFENSIVE = "defensive"
_PERIOD_LOSS_TOLERANCE = 1e-9
_NO_ELIGIBLE_OFFENSIVE = "no_eligible_offensive"


# ===========================================================================
# Public entry point
# ===========================================================================


class DecisionLayer:
    """
    Confirms or overrides Signal recommendations based on field conditions.

    Consumes: SignalData, Model
    Produces: DecisionData

    Applies the configured offensive screen and membership fallback.
    """

    def compute(self, signals: SignalData, model: Model) -> DecisionData:
        """
        Main entry point.  Called by the Orchestrator after SignalLayer.compute().

        Parameters
        ----------
        signals : SignalData
            Output of the Signal layer — by_universe DataFrames indexed at
            trading_frequency dates.
        model : Model
            Hydrated model config.

        Returns
        -------
        DecisionData
        """
        logger.debug(
            "DecisionLayer.compute() starting - trading_frequency=%s, "
            "num_assets=%d, num_defensive_assets=%d",
            signals.trading_frequency,
            model.num_assets,
            model.num_defensive_assets,
        )

        possession_series = _extract_possession(signals)
        logger.debug("Possession series head:\n%s", possession_series.head())

        possession_series, fallback = _apply_empty_offensive_fallback(
            signals, possession_series, model
        )
        decisions_df = _build_decisions_df(possession_series, fallback)
        logger.debug("Decisions DataFrame head:\n%s", decisions_df.head())

        offensive = signals.by_universe[_POSSESSION_OFFENSIVE].copy()
        screen = None
        if model.period_loss_threshold is not None:
            offensive, screen = _screen_offensive(
                signals, offensive, model.period_loss_threshold
            )
            screen = _align_screen(screen, possession_series.index)
            _audit_substitutions(
                decisions_df, possession_series, screen, model.period_loss_threshold
            )
        final_assets_df = _build_final_assets(
            signals, possession_series, model, offensive
        )
        logger.debug("Final assets head:\n%s", final_assets_df.head())

        universe_assets = {
            _POSSESSION_OFFENSIVE: offensive,
            _POSSESSION_DEFENSIVE: signals.by_universe[_POSSESSION_DEFENSIVE].copy(),
        }

        result = DecisionData(
            decisions=decisions_df,
            offensive_screen=screen,
            final_assets=final_assets_df,
            universe_assets=universe_assets,
            final_possession=possession_series,
            trading_frequency=signals.trading_frequency,
        )

        logger.debug("DecisionLayer.compute() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _extract_possession(signals: SignalData) -> pd.Series:
    """
    Extract the next_possession Series from SignalData.

    Returns a Series with values "offensive" | "defensive" | NaN,
    indexed at trading_frequency dates.
    """
    poss_df = signals.by_universe["possession"]
    return poss_df["next_possession"].copy()


def _build_decisions_df(
    possession_series: pd.Series,
    fallback: pd.Series | None = None,
) -> pd.DataFrame:
    """
    Build the decisions audit DataFrame.

    Pass-through implementation: every non-NaN period is BEST_ASSET,
    overridden=False, override_cause=None.  NaN periods (warmup / no data)
    propagate as NaN across all reason columns.

    Parameters
    ----------
    possession_series : pd.Series
        "offensive" | "defensive" | NaN, indexed at trading_frequency dates.

    Returns
    -------
    pd.DataFrame with columns:
        signal_reason  — DecisionReason value (or NaN for warmup rows)
        final_reason   — DecisionReason value (or NaN for warmup rows)
        overridden     — bool (False for all pass-through rows)
        override_cause — str | None (None for all pass-through rows)
    """
    index = possession_series.index
    is_nan = possession_series.isna().tolist()

    # Build each column as a plain Python list to avoid NumPy 2.x DTypePromotionError.
    # np.where cannot reconcile float (NaN) with str/bool/None in a single call.
    # Object-dtype Series constructed from Python lists hold all types cleanly.
    best_asset = DecisionReason.BEST_ASSET.value

    fallback_values = (
        [False] * len(index)
        if fallback is None
        else fallback.reindex(index).fillna(False).tolist()
    )
    rows = [
        _decision_audit_values(nan, bool(used), best_asset)
        for nan, used in zip(is_nan, fallback_values, strict=True)
    ]
    columns = zip(*rows, strict=True) if rows else ((), (), (), ())
    reason_col, final_col, overridden_col, cause_col = map(list, columns)

    decisions = pd.DataFrame(
        {
            _COL_SIGNAL_REASON: pd.Series(reason_col, index=index, dtype=object),
            _COL_FINAL_REASON: pd.Series(final_col, index=index, dtype=object),
            _COL_OVERRIDDEN: pd.Series(overridden_col, index=index, dtype=object),
            _COL_OVERRIDE_CAUSE: pd.Series(cause_col, index=index, dtype=object),
        },
    )

    return decisions


def _decision_audit_values(
    is_nan: bool, fallback: bool, best_asset: str
) -> tuple[object, object, object, object]:
    """Return one DecisionData audit row."""
    if is_nan:
        missing = float("nan")
        return missing, missing, missing, missing
    if fallback:
        return best_asset, DecisionReason.PUNT.value, True, _NO_ELIGIBLE_OFFENSIVE
    return best_asset, best_asset, False, None


def _model_has_membership(model: Model) -> bool:
    """Return whether any TAA universe ticker carries membership windows."""
    return any(
        config.membership is not None
        for configs in (
            model.offensive_tickers,
            model.possession_tickers,
            model.defensive_tickers,
        )
        for config in configs
    )


def _apply_empty_offensive_fallback(
    signals: SignalData,
    possession: pd.Series,
    model: Model,
) -> tuple[pd.Series, pd.Series]:
    """Flip offensive rows with no offensive pick to an available defense.

    Scoped to membership models only: a membership-free model keeps its
    historical behavior (an empty offensive selection stays an empty
    holding), preserving validated shelf-model results.
    """
    if not _model_has_membership(model):
        return possession, pd.Series(False, index=possession.index)
    offensive_slots = [f"next_asset_{index + 1}" for index in range(model.num_assets)]
    defensive_slots = [
        f"next_asset_{index + 1}" for index in range(model.num_defensive_assets)
    ]
    offensive = signals.by_universe[_POSSESSION_OFFENSIVE].reindex(possession.index)
    defensive = signals.by_universe[_POSSESSION_DEFENSIVE].reindex(possession.index)
    fallback = (
        possession.eq(_POSSESSION_OFFENSIVE)
        & offensive.reindex(columns=offensive_slots).isna().all(axis=1)
        & defensive.reindex(columns=defensive_slots).notna().any(axis=1)
    )
    result = possession.copy()
    result.loc[fallback] = _POSSESSION_DEFENSIVE
    dates = fallback.index[fallback]
    if len(dates):
        logger.warning(
            "Decision fallback: %d period(s) had no eligible offensive asset, "
            "%s to %s.",
            len(dates),
            dates[0].date(),
            dates[-1].date(),
        )
    return result, fallback


def _ranked_failures(
    names: NDArray[Any], returns: pd.DataFrame, threshold: int
) -> NDArray[np.bool_]:
    # Missing names get a dedicated NaN column, including when returns is empty.
    positions = returns.columns.get_indexer(names.ravel()).reshape(names.shape)
    values = np.column_stack(
        (returns.to_numpy(dtype=float), np.full(len(returns), np.nan))
    )
    ranked = np.take_along_axis(values, positions, axis=1)
    return ranked <= -(threshold / 100.0) + _PERIOD_LOSS_TOLERANCE


def _joined_names(names: NDArray[Any], mask: NDArray[np.bool_]) -> list[str]:
    return [" ".join(row[selected]) for row, selected in zip(names, mask, strict=True)]


def _screen_offensive(
    signals: SignalData, original: pd.DataFrame, threshold: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    ranking = signals.offensive_ranking
    returns = signals.offensive_period_returns
    if ranking is None or returns is None:
        raise ValueError("Offensive screen requires rankings and period returns")

    names = ranking.to_numpy(dtype=object)
    valid = ranking.notna().to_numpy(dtype=bool)
    failed = _ranked_failures(names, returns.reindex(ranking.index), threshold)
    # Stable order within each class: eligible, failed, empty.
    classes = np.where(valid, failed.astype(int), 2)
    order = np.argsort(classes, axis=1, kind="stable")[:, : original.shape[1]]
    picked = np.take_along_axis(names, order, axis=1)
    slots = np.full(original.shape, None, dtype=object)
    slots[:, : order.shape[1]] = picked
    screened = pd.DataFrame(
        slots, index=original.index, columns=original.columns, dtype=object
    )

    held = np.zeros(names.shape, dtype=bool)
    np.put_along_axis(held, order, True, axis=1)
    eligible_held = held & valid & ~failed
    precedes_eligible = np.logical_or.accumulate(eligible_held[:, ::-1], axis=1)[
        :, ::-1
    ]
    audit = pd.concat(
        [
            original.set_axis(
                [f"signal_asset_{i + 1}" for i in range(original.shape[1])], axis=1
            ),
            screened.set_axis(
                [f"screened_asset_{i + 1}" for i in range(original.shape[1])], axis=1
            ),
        ],
        axis=1,
    )
    audit["screened_out"] = _joined_names(names, failed & ~held & precedes_eligible)
    audit["failed_held"] = _joined_names(names, failed & held & valid)
    return screened, audit.astype(object)


def _align_screen(screen: pd.DataFrame, index: pd.Index) -> pd.DataFrame:
    aligned = screen.reindex(index).astype(object)
    aligned = aligned.where(aligned.notna(), None)
    for column in ("screened_out", "failed_held"):
        aligned[column] = aligned[column].fillna("").astype(object)
    return aligned


def _audit_substitutions(
    decisions: pd.DataFrame, possession: pd.Series, screen: pd.DataFrame, threshold: int
) -> None:
    changed = possession.eq(_POSSESSION_OFFENSIVE) & screen["screened_out"].ne("")
    dates = decisions.index[changed]
    if len(dates):
        decisions.loc[changed, _COL_FINAL_REASON] = DecisionReason.SUBSTITUTION.value
        decisions.loc[changed, _COL_OVERRIDDEN] = True
        decisions.loc[changed, _COL_OVERRIDE_CAUSE] = "period_loss_screen"
        logger.info(
            "Decision substitution: %d period(s) held a lower-ranked offensive asset "
            "(period_loss_threshold=%d), %s to %s.",
            len(dates),
            threshold,
            dates[0].date(),
            dates[-1].date(),
        )


def _build_final_assets(
    signals: SignalData,
    possession_series: pd.Series,
    model: Model,
    offensive: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    Build the final_assets DataFrame by mirroring Signal selections.

    For each period:
      - If possession is "offensive" → copy the offensive signal slots
      - If possession is "defensive" → copy the defensive signal slots
      - If possession is NaN (warmup / no data) → all slots NaN

    Column names: final_asset_1 .. final_asset_max_asset_slots

    Parameters
    ----------
    signals          : SignalData
    possession_series: pd.Series of confirmed possession values
    model            : Model (used for both sleeve cardinalities)

    Returns
    -------
    pd.DataFrame, date × final_asset_1..max_asset_slots
    """
    offensive_slot_cols = [f"next_asset_{i + 1}" for i in range(model.num_assets)]
    defensive_slot_cols = [
        f"next_asset_{i + 1}" for i in range(model.num_defensive_assets)
    ]
    output_cols = [f"final_asset_{i + 1}" for i in range(model.max_asset_slots)]

    off_df = signals.by_universe["offensive"] if offensive is None else offensive
    def_df = signals.by_universe["defensive"]

    index = possession_series.index

    off_mask = (
        possession_series.eq(_POSSESSION_OFFENSIVE).fillna(False).to_numpy(dtype=bool)
    )
    def_mask = (
        possession_series.eq(_POSSESSION_DEFENSIVE).fillna(False).to_numpy(dtype=bool)
    )

    result = pd.DataFrame(
        np.full((len(index), len(output_cols)), None, dtype=object),
        index=index,
        columns=output_cols,
    )

    off_present = off_mask & index.isin(off_df.index)
    result.loc[off_present, output_cols[: model.num_assets]] = off_df.loc[
        index[off_present], offensive_slot_cols
    ].to_numpy()

    def_present = def_mask & index.isin(def_df.index)
    result.loc[def_present, output_cols[: model.num_defensive_assets]] = def_df.loc[
        index[def_present], defensive_slot_cols
    ].to_numpy()

    unexpected = possession_series.notna().to_numpy() & ~off_mask & ~def_mask
    if unexpected.any():
        unexpected_pairs = list(
            zip(index[unexpected], possession_series.iloc[unexpected], strict=True)
        )
        logger.warning(
            "Unexpected possession value(s) by date - treating as NaN: %s.",
            unexpected_pairs,
        )

    return result
