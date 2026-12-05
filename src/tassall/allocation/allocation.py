"""
allocation.py — Allocation layer entry point.

The Allocation layer is "Field Execution": it consumes DecisionData, applies the
single one-period lag that prevents look-ahead bias, and produces AllocationSeries —
the actual portfolio weights to be applied in each rebalance period.

## Responsibilities

  - Apply shift(1) to final_assets, both per-universe asset frames,
    final_possession, and the index (signal_period). This is the only layer that
    applies shift(1). This is a hard architectural invariant documented in
    ARCHITECTURE.md - do not move the shift elsewhere.
  - Distribute weight equally across filled slots (sum = 1.0 per non-NaN row).
  - Propagate warmup NaN rows unchanged — truncation is the Simulation layer's job.

## What this layer does NOT do

  - Resample. DecisionData is already indexed at trading_frequency.
  - Touch prices or returns.
  - Truncate warmup rows.
  - Define any dataclasses — all imports from tassall.contracts.

## AllocationSeries contract

  weights        — date × ticker DataFrame, float64. Columns = union of all
                   offensive + defensive + risk_free tickers. Sums to 1.0 per
                   non-NaN row. NaN rows for warmup periods.
  possession     — pd.Series, date → "offensive"|"defensive"|"cash"|NaN.
                   Derived from DecisionData.final_possession.shift(1).
  chosen_assets  — pd.DataFrame, date × slot. Column names carry forward
                   final_asset_1..N from DecisionData. Values are the shifted
                   asset selections (tickers or None/NaN).
  chosen_universe_assets - dict keyed "offensive"/"defensive". Each date ×
                           next_asset_1..N frame is shifted by one period.
  signal_period  — pd.Series, date → date. The DecisionData index date whose
                   recommendation drove this period's weights (i.e. index[t-1]).

## Patterns

  - AllocationLayer class with a single compute() method.
  - Internal helpers as module-level functions for testability.
  - DEBUG logging via logging.getLogger("tassall.allocation").
  - No dataclasses defined here — all imports from tassall.contracts.
  - List comprehensions rather than np.where for any mixed-type column construction
    (NumPy 2.x DTypePromotionError avoidance — see DECISIONS.md).
"""

from __future__ import annotations

import logging

import pandas as pd

from tassall.contracts import AllocationSeries, DecisionData, Model

logger = logging.getLogger("tassall.allocation")


# ===========================================================================
# Public entry point
# ===========================================================================


class AllocationLayer:
    """
    Converts DecisionData into portfolio weights with a one-period look-ahead lag.

    Consumes: DecisionData, Model
    Produces: AllocationSeries

    The shift(1) applied here is the single point of look-ahead bias prevention
    for the entire pipeline. weights[t] is always and provably driven by
    decisions[t-1].
    """

    def compute(self, decisions: DecisionData, model: Model) -> AllocationSeries:
        """
        Main entry point. Called by the Orchestrator after DecisionLayer.compute().

        Parameters
        ----------
        decisions : DecisionData
            Output of the Decision layer — final_assets, final_possession, and
            the decisions audit DataFrame, all indexed at trading_frequency dates.
        model : Model
            Hydrated model config. Used for ticker universe and risk_free_ticker.

        Returns
        -------
        AllocationSeries
        """
        logger.debug(
            "AllocationLayer.compute() starting - trading_frequency=%s, "
            "num_assets=%d, num_defensive_assets=%d",
            decisions.trading_frequency,
            model.num_assets,
            model.num_defensive_assets,
        )

        # Step 1 - shift(1) the decision outputs.
        # All shifts happen here and only here. The first row becomes NaN (warmup).
        chosen_assets = _shift_chosen_assets(decisions.final_assets)
        logger.debug("chosen_assets (shifted) head:\n%s", chosen_assets.head())

        chosen_universe_assets = _shift_universe_assets(decisions.universe_assets)
        logger.debug(
            "chosen_universe_assets (shifted) keys=%s",
            list(chosen_universe_assets),
        )

        possession = _shift_possession(decisions.final_possession)
        logger.debug("possession (shifted) head:\n%s", possession.head())

        signal_period = _build_signal_period(decisions.final_assets)
        logger.debug("signal_period head:\n%s", signal_period.head())

        # Step 2 — derive the fixed column set for weights.
        ticker_columns = _build_ticker_columns(model)
        logger.debug(
            "weights column set (%d tickers): %s", len(ticker_columns), ticker_columns
        )

        # Step 3 — build the weights DataFrame from the shifted chosen_assets.
        weights = _build_weights(chosen_assets, ticker_columns)
        logger.debug("weights (head):\n%s", weights.head())

        result = AllocationSeries(
            weights=weights,
            possession=possession,
            chosen_assets=chosen_assets,
            chosen_universe_assets=chosen_universe_assets,
            signal_period=signal_period,
        )

        logger.debug("AllocationLayer.compute() complete")
        return result


# ===========================================================================
# Internal helpers — module-level functions for testability
# ===========================================================================


def _shift_chosen_assets(final_assets: pd.DataFrame) -> pd.DataFrame:
    """
    Apply shift(1) to the final_assets DataFrame.

    Returns a DataFrame with the same index and columns as final_assets.
    The first row is NaN (no prior period to shift from). This is intentional
    and consistent with warmup row propagation across all layers.

    Column names (final_asset_1..N) are preserved without rename — the values
    are identical ticker strings shifted forward one period.

    Parameters
    ----------
    final_assets : pd.DataFrame
        DecisionData.final_assets — date × final_asset_1..N, dtype=object.

    Returns
    -------
    pd.DataFrame, same shape as final_assets, dtype=object.
    """
    return final_assets.shift(1)


def _shift_universe_assets(
    universe_assets: dict[str, pd.DataFrame],
) -> dict[str, pd.DataFrame]:
    """Apply shift(1) independently to every per-universe asset frame."""
    return {universe: assets.shift(1) for universe, assets in universe_assets.items()}


def _shift_possession(final_possession: pd.Series) -> pd.Series:
    """
    Apply shift(1) to the final_possession Series.

    Returns a Series with the same index. The first value is NaN.
    Values are "offensive" | "defensive" | NaN (warmup).

    When TIMEOUT is eventually implemented in the Decision layer, it will
    emit "cash" in final_possession. That value shifts forward here unchanged —
    no translation needed in this layer.

    Parameters
    ----------
    final_possession : pd.Series
        DecisionData.final_possession — date → "offensive"|"defensive"|NaN.

    Returns
    -------
    pd.Series, same index, dtype=object.
    """
    return final_possession.shift(1)


def _build_signal_period(final_assets: pd.DataFrame) -> pd.Series:
    """
    Build the signal_period audit Series.

    signal_period[t] is the DecisionData index date whose recommendation
    drove weights[t], i.e. the date of decisions[t-1] after shift(1).

    Implementation: convert the index to a Series of dates, then shift(1).
    The first value is NaT (no prior period). The name is set to "signal_period"
    for clarity in Excel debug output.

    Parameters
    ----------
    final_assets : pd.DataFrame
        Used only for its index (the trading_frequency date sequence).

    Returns
    -------
    pd.Series, date → date (or NaT for the first row), name="signal_period".
    """
    index_as_series = final_assets.index.to_series()
    return index_as_series.shift(1).rename("signal_period")


def _build_ticker_columns(model: Model) -> list[str]:
    """
    Derive the fixed column set for the weights DataFrame.

    The column set is the union of:
      - All offensive tickers
      - All defensive tickers
      - The risk_free_ticker (for future cash/TIMEOUT rows)

    The benchmark ticker is excluded — it is never held.

    Order: offensive tickers (in config order), then defensive tickers
    (in config order), then risk_free_ticker. Deduplication preserves
    first-occurrence order.

    Parameters
    ----------
    model : Model
        Hydrated model config.

    Returns
    -------
    list[str] — ordered, deduplicated ticker strings.
    """
    seen: dict[str, None] = {}

    for tc in model.offensive_tickers:
        seen.setdefault(tc.ticker, None)

    for tc in model.defensive_tickers:
        seen.setdefault(tc.ticker, None)

    seen.setdefault(model.risk_free_ticker.ticker, None)

    return list(seen)


def _build_weights(
    chosen_assets: pd.DataFrame,
    ticker_columns: list[str],
) -> pd.DataFrame:
    """
    Build the weights DataFrame from the shifted chosen_assets.

    For each row:
      - If all slots are NaN/None (warmup row) → all weight columns are NaN.
      - Otherwise → each filled ticker slot receives equal weight
        (1.0 / number_of_filled_slots). Unfilled slots (None/NaN) receive
        no weight. The row sums to exactly 1.0.
      - A ticker occupying k slots accumulates k/n weight (slots add, they
        do not overwrite) — the sums-to-1.0 invariant holds even if a
        future Decision override produces duplicate slots.

    Loaded and overridden models have distinct tickers per role (#337).
    The k/n rule also covers directly constructed slots.

    Analytics' `_canonicalize_holdings` (analytics.py) mirrors this k/n rule
    for the Trades surface; a change to the weighting here must change there
    too, or the trade log reports weights the simulation did not hold.

    The weights DataFrame has a fixed column set (ticker_columns) regardless
    of which tickers are held in any given period. Tickers not held in a period
    receive 0.0 (if the row is non-warmup) or NaN (if the row is warmup).

    Implementation uses list comprehensions rather than np.where to avoid
    NumPy 2.x DTypePromotionError when mixing float NaN with string values.

    Parameters
    ----------
    chosen_assets : pd.DataFrame
        Shifted final_assets — date × final_asset_1..N, dtype=object.
        Values are ticker strings, None, or NaN (for warmup rows).
    ticker_columns : list[str]
        Ordered, deduplicated list of all possible tickers. Defines the
        fixed column set of the returned DataFrame.

    Returns
    -------
    pd.DataFrame — date × ticker, dtype=float64. Sums to 1.0 per non-NaN row.
    """
    index = chosen_assets.index
    n_cols = len(ticker_columns)
    col_index = {ticker: i for i, ticker in enumerate(ticker_columns)}

    rows: list[list[float]] = []

    for _, row in chosen_assets.iterrows():
        # Collect the filled (non-null) tickers for this period.
        # Use a list comprehension to stay in pure Python — no np.where.
        filled = [v for v in row.tolist() if v is not None and not _is_nan(v)]

        if not filled:
            # Warmup row or all slots empty — emit NaN across all columns.
            rows.append([float("nan")] * n_cols)
            continue

        # Equal weight across filled slots.
        weight = 1.0 / len(filled)
        weight_row: list[float] = [0.0] * n_cols

        for ticker in filled:
            if ticker in col_index:
                # += not = : a ticker in multiple slots accumulates weight,
                # keeping the row sum at exactly 1.0.
                weight_row[col_index[ticker]] += weight
            else:
                # Ticker not in the fixed column set — should not happen if
                # the model is self-consistent. Log a warning and skip
                # (weight is lost, row will not sum to 1.0 — surfacing the
                # upstream issue).
                logger.warning(
                    "Ticker %r in chosen_assets is not in the weights column set. "
                    "Check that model.offensive_tickers and model.defensive_tickers "
                    "are consistent with the Decision layer output.",
                    ticker,
                )

        rows.append(weight_row)

    return pd.DataFrame(rows, index=index, columns=ticker_columns, dtype=float)


def _is_nan(value: object) -> bool:
    """
    Return True if value is a float NaN. Safe for non-numeric types.

    Used instead of pd.isna() in list comprehensions to avoid importing
    pandas into the inner loop and to be explicit about intent.
    """
    try:
        return value != value  # NaN is the only value not equal to itself
    except Exception:
        return False
