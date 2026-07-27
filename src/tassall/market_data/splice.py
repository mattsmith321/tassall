"""
splice.py — Backfill chain splice logic for the Market Data layer.

Splicing combines a primary ticker's price series with a backfill ticker's
series to extend history further back in time. The primary series is
authoritative; the backfill only fills the left tail (dates before the
primary series begins).

The adj_close values in the backfill series are scaled by an adjustment
ratio at the splice point so that the two series form a continuous,
ratio-adjusted chain — the same technique used by data vendors for
dividend and split adjustments.

This module is internal to the market_data layer.
Callers: Fetcher only.
"""

from __future__ import annotations

import logging

import pandas as pd

logger = logging.getLogger(__name__)


def snap_month_end_to_business_day(df: pd.DataFrame) -> pd.DataFrame:
    """
    Relabel monthly calendar month-end dates to each month's last business day.

    Business days use the weekend-only definition from ``resample("BME")``.
    """
    bme = pd.offsets.BMonthEnd()
    out = df.copy()
    out.index = pd.DatetimeIndex(
        [bme.rollback(date) for date in df.index],
        name=df.index.name,
    )
    return out


def splice(
    primary: pd.DataFrame, backfill: pd.DataFrame, column: str = "adj_close"
) -> pd.DataFrame:
    """
    Splice a backfill series into a primary series to extend history.

    The primary series is always authoritative for its own date range.
    The backfill fills only dates strictly before primary.index.min().

    If there is an overlap between the two series, the first overlapping
    date is used as the splice point. The backfill's adj_close values are
    scaled by the ratio:

        ratio = primary[splice_point, column] / backfill[splice_point, column]

    so that the joined series is continuous in ratio-adjusted terms.

    If there is no overlap (gap between backfill end and primary start),
    the two series are concatenated as-is. A log warning is emitted
    because a gap means the ratio adjustment cannot be anchored.

    Args:
        primary:  Normalized daily DataFrame for the primary ticker.
                  Must have a DatetimeIndex and an adj_close column.
        backfill: Normalized daily DataFrame for the backfill ticker.
                  Same schema as primary.
        column:   Column to use for ratio computation. Default "adj_close".

    Returns:
        A single DataFrame containing the full history: the ratio-adjusted
        backfill tail prepended to the primary series.
    """
    if primary.empty:
        return backfill
    if backfill.empty:
        return primary

    overlap = backfill.index.intersection(primary.index)

    if overlap.empty:
        logger.warning(
            "Splice: no overlap between primary (starts %s) and backfill (ends %s). "
            "Concatenating without ratio adjustment.",
            primary.index.min().date(),
            backfill.index.max().date(),
        )
    else:
        splice_point = overlap[0]
        primary_val = primary.loc[splice_point, column]
        backfill_val = backfill.loc[splice_point, column]

        if backfill_val == 0:
            logger.warning(
                "Splice: backfill %s value is 0 at splice point %s — skipping ratio adjustment.",
                column,
                splice_point.date(),
            )
        else:
            ratio = primary_val / backfill_val
            logger.debug(
                "Splice: ratio=%.6f at splice point %s (primary=%.4f, backfill=%.4f)",
                ratio,
                splice_point.date(),
                primary_val,
                backfill_val,
            )
            backfill = backfill.copy()
            backfill[column] = backfill[column] * ratio

    # Keep only the backfill tail (dates strictly before primary starts)
    backfill_tail = backfill[backfill.index < primary.index.min()]

    spliced = pd.concat([backfill_tail, primary]).sort_index()
    return spliced
