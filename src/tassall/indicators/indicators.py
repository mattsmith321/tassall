"""
indicators.py — Indicator layer entry point.

Computes all configured indicators for all three universes and returns
a single IndicatorData contract object.

Currently supported indicators:
  - LBP (Lookback Period weighted momentum)

Future indicators (deferred):
  - DD (asset-level drawdown as ranking indicator — see DECISIONS.md)

## IndicatorData structure

IndicatorData.by_universe is a dict keyed by Universe enum value string
("possession", "offensive", "defensive"). Each value is a DataFrame with
a (ticker, indicator_name) MultiIndex on the columns axis, indexed at
trading_frequency dates.

Example column access:
    df = indicator_data.by_universe["offensive"]
    lbp_scores = df.xs("lbp_score", axis=1, level=1)   # all tickers
    spy_score  = df["SPY"]                              # all indicators for SPY

## Availability mask (decided 2026-03)

Indicators are computed first, then the availability mask from PriceData
is applied: any (date, ticker) cell where availability is False is set to NaN.
The Signal layer then respects NaN scores when ranking.

## source_frequency resolution

The Indicator layer resolves a single effective source_frequency from
PriceData.source_frequencies:
  - If all sources are "ME" → "ME"
  - If any source is "D"   → "D"
(Mixed "D"/"ME" models are blocked by the Orchestrator's compatibility
check before this layer is ever called.)

## Debug logging

Set the logger level to DEBUG to see head/tail of each intermediate DataFrame:
    import logging
    logging.getLogger("tassall.indicators").setLevel(logging.DEBUG)

Or run with --debug flag which the CLI passes through to the root logger.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from tassall.contracts import (
    PERIOD_RETURN_COL,
    IndicatorData,
    Model,
    PriceData,
    Universe,
)
from tassall.indicators.lbp import LBP_SCORE_COL, compute_lbp
from tassall.indicators.period_return import compute_period_return

logger = logging.getLogger(__name__)

# Number of head/tail rows shown in debug output
_DEBUG_ROWS = 3


def _debug_df(label: str, df: pd.DataFrame) -> None:
    """Log head and tail of a DataFrame at DEBUG level."""
    if not logger.isEnabledFor(logging.DEBUG):
        return
    rows, cols = df.shape
    logger.debug(
        "\n--- %s (%d rows × %d cols) ---\nHEAD:\n%s\nTAIL:\n%s",
        label,
        rows,
        cols,
        df.head(_DEBUG_ROWS).to_string(),
        df.tail(_DEBUG_ROWS).to_string(),
    )


class IndicatorLayer:
    """
    Computes indicators for all universes and returns IndicatorData.

    Consumes: PriceData, Model
    Produces: IndicatorData
    """

    def compute(self, prices: PriceData, model: Model) -> IndicatorData:
        """
        Compute all configured indicators for all three universes.

        Args:
            prices: PriceData from the Market Data layer (full window including warmup).
            model:  Fully hydrated Model.

        Returns:
            IndicatorData with by_universe keyed by universe string values,
            each DataFrame indexed at trading_frequency with MultiIndex columns
            (ticker, indicator_name).
        """
        source_frequency = self._resolve_source_frequency(prices)
        by_universe: dict[str, pd.DataFrame] = {}

        logger.debug(
            "[%s] IndicatorLayer.compute — source_frequency=%s, "
            "trading_frequency=%s, indicators=%s",
            model.name,
            source_frequency,
            model.trading_frequency,
            model.indicators,
        )
        _debug_df(f"[{model.name}] prices.prices (input)", prices.prices)

        membership_model = any(
            config.membership is not None
            for configs in (
                model.offensive_tickers,
                model.possession_tickers,
                model.defensive_tickers,
            )
            for config in configs
        )

        if "LBP" in model.indicators:
            _validate_lbp_indicators(model.indicators)

        for universe in Universe:
            frames: dict[str, pd.DataFrame] = {}

            if "LBP" in model.indicators:
                lbp_config = model.indicator_config(universe, "LBP")
                assert lbp_config is not None  # LBP models always carry a taa_config
                lbp_scores = compute_lbp(
                    prices=prices.prices,
                    config=lbp_config,
                    universe=universe,
                    model=model,
                    source_frequency=source_frequency,
                    trading_frequency=model.trading_frequency,
                    trading_calendar=prices.trading_calendar,
                )
                _debug_df(
                    f"[{model.name}] lbp_scores [{universe.value}] (pre-mask)",
                    lbp_scores,
                )

                # Apply availability mask: NaN out unavailable (date, ticker) cells
                lbp_scores = self._apply_availability(
                    lbp_scores,
                    prices.availability,
                    trading_calendar=prices.trading_calendar,
                    canonical_projection=membership_model,
                )
                _debug_df(
                    f"[{model.name}] lbp_scores [{universe.value}] (post-mask)",
                    lbp_scores,
                )
                frames[LBP_SCORE_COL] = lbp_scores
                self._add_screen_returns(
                    frames, prices, universe, model, membership_model
                )

            # Build MultiIndex columns: (ticker, indicator_name)
            df = self._build_multiindex_df(frames)
            _debug_df(f"[{model.name}] IndicatorData [{universe.value}]", df)
            by_universe[universe.value] = df

        return IndicatorData(
            by_universe=by_universe,
            trading_frequency=model.trading_frequency,
        )

    # ---------------------------------------------------------------------------
    # Internal helpers
    # ---------------------------------------------------------------------------

    @staticmethod
    def _resolve_source_frequency(prices: PriceData) -> str:
        """
        Return "ME" if all tickers are monthly-native, else "D".

        The Orchestrator's compatibility check ensures no mixed-frequency
        model reaches this point in an invalid configuration, so this
        is a safe simplification.
        """
        freqs = set(prices.source_frequencies.values())
        if freqs == {"ME"}:
            return "ME"
        return "D"

    @staticmethod
    def _apply_availability(
        scores: pd.DataFrame,
        availability: pd.DataFrame,
        *,
        trading_calendar: pd.DatetimeIndex | None = None,
        canonical_projection: bool = False,
    ) -> pd.DataFrame:
        """
        Set lbp_score to NaN for (date, ticker) cells where the ticker
        was not available on that date per the PriceData availability mask.

        Only tickers present in both scores and availability are masked.
        Tickers absent from availability (e.g. risk_free which may not
        be in all universe computations) are left untouched.
        """
        scores = scores.copy()
        canonical_rows: pd.DatetimeIndex | None = None
        has_row: np.ndarray | None = None
        if canonical_projection:
            assert trading_calendar is not None
            # One label -> last-canonical-row mapping, shared by every ticker.
            positions = trading_calendar.searchsorted(scores.index, side="right") - 1
            has_row = positions >= 0
            canonical_rows = trading_calendar[positions.clip(min=0)]
        for ticker in scores.columns:
            if ticker in availability.columns:
                # Reindex availability to match scores index (trading_frequency
                # dates). The astype(bool) is load-bearing: reindex upcasts a
                # bool series to object dtype when it introduces NaN, and `~`
                # on object-dtype Python bools yields -1/-2 integers (crashes
                # .loc, and is removed outright in Python 3.16).
                if canonical_projection:
                    assert canonical_rows is not None and has_row is not None
                    values = (
                        availability[ticker]
                        .reindex(canonical_rows)
                        .fillna(False)
                        .to_numpy(dtype=bool)
                    )
                    avail = pd.Series(values & has_row, index=scores.index)
                else:
                    avail = (
                        availability[ticker]
                        .reindex(scores.index, method="ffill")
                        .fillna(False)
                        .astype(bool)
                    )
                scores.loc[~avail, ticker] = float("nan")
        return scores

    def _add_screen_returns(
        self,
        frames: dict[str, pd.DataFrame],
        prices: PriceData,
        universe: Universe,
        model: Model,
        membership_model: bool,
    ) -> None:
        if universe != Universe.OFFENSIVE or model.period_loss_threshold is None:
            return
        returns = compute_period_return(
            prices.prices,
            [tc.ticker for tc in model.offensive_tickers],
            model.trading_frequency,
            prices.trading_calendar,
        )
        aligned = _align_returns_to_score_grid(returns, frames[LBP_SCORE_COL].index)
        frames[PERIOD_RETURN_COL] = self._apply_availability(
            aligned,
            prices.availability,
            trading_calendar=prices.trading_calendar,
            canonical_projection=membership_model,
        )

    @staticmethod
    def _build_multiindex_df(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Combine named frames on the original universe score grid."""
        if not frames:
            return pd.DataFrame()
        parts = []
        for ind_name, frame in frames.items():
            # Add indicator level to columns: ticker → (ticker, indicator_name)
            frame = frame.copy()
            frame.columns = pd.MultiIndex.from_tuples(
                [(col, ind_name) for col in frame.columns],
                names=["ticker", "indicator"],
            )
            parts.append(frame)

        return pd.concat(parts, axis=1).sort_index(axis=1)


def _align_returns_to_score_grid(
    returns: pd.DataFrame, score_index: pd.Index
) -> pd.DataFrame:
    """Put period returns on the offensive score grid.

    A score-grid label that is a real trading period keeps its own return,
    NaN included. A label with no trading period of its own (a holiday or
    weekend label, or a terminal label created by a foreign price row)
    carries scores repeated from the last real period, so it repeats that
    period's return too. Leaving it NaN would pass every candidate and let
    a leader that was just screened out be picked again on that row.
    """
    aligned = returns.reindex(score_index)
    no_period = ~score_index.isin(returns.index)
    if no_period.any():
        carried = returns.reindex(score_index, method="ffill")
        aligned.loc[no_period] = carried.loc[no_period]
    return aligned


def _validate_lbp_indicators(indicators: list[str]) -> None:
    for indicator in indicators:
        if indicator != "LBP":
            raise ValueError(f"Unknown indicator '{indicator}'. Supported: ['LBP']")
    if len(indicators) != 1:
        raise ValueError(
            f"Mismatch: 1 indicator frames but {len(indicators)} indicator names"
        )
