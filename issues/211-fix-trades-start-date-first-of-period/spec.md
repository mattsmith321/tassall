# Trades tab Start Date reads as first-of-period, not a duplicate period-end (#211)

**Type:** fix - the Trades tab `Start Date` no longer equals `End Date` for a single-period hold.
**Files:** `src/tassall/analytics/analytics.py`, `src/tassall/contracts.py`, `tests/analytics/test_analytics.py`
**Branch:** fix/trades-start-date-first-of-period  (this PR closes #211)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal
On the `--excel-results` **Trades** tab, a trade held for a single period currently
shows `Start Date == End Date` (both the period-end label), which misreads as a
one-day hold. Make `ModelTrade.start_date` the inclusive first calendar day of the
holding period so a single-period monthly trade reads `1971-01-01 -> 1971-01-31`
(a true one-month hold) and consecutive trades no longer share a boundary date.

## Scope
In scope:
- How Analytics derives `ModelTrade.start_date` in `_build_model_trades`.
- The `ModelTrade` docstring in `contracts.py` (semantics of `start_date`).
- The Analytics tests covering trade dates.

Out of scope:
- `end_date`, `duration`, and the compounded returns (all unchanged).
- The `trade_execution` execution basis (dates stay period-based, see Design).
- Presentation logic (`excel.py` writes the value through and does zero
  computation - unchanged).
- Any weekly / non-monthly generalization (deferred with the surface gate).

## Design
`ModelTrade` holds one holding episode - a maximal run of consecutive live-window
ME periods with the same held (possession, asset). Today, in
`_build_model_trades` (`analytics.py:417-427`):

```python
start_date=episode_index[0].date(),   # first held period-end
end_date=episode_index[-1].date(),    # last held period-end
```

Both are period-end labels, so a one-period episode has `start_date == end_date`.

**Change:** `start_date` becomes the inclusive first calendar day of the holding
period.

- `end_date` = last held period-end (`episode_index[-1].date()`) - unchanged.
- `start_date` = `episode_index[0].date().replace(day=1)` - the first day of the
  month of the first held period.

Because the surface is gated to monthly (`trading_frequency == "ME"`) in
`_compute_gated_trades_report` (`analytics.py:322-334`), `episode_index[0]` is
always a month-end timestamp, so `replace(day=1)` is exactly the first-of-month
and is provably identical to the general rule `(period-end immediately preceding
the first held period) + 1 calendar day`. No pre-live boundary needs sourcing.

Resulting rows (monthly):
- Trade #1 held January: `1971-01-01 -> 1971-01-31` (was `1971-01-31 -> 1971-01-31`).
- Trade #2 held Feb-Jun: `1971-02-01 -> 1971-06-30` (was `1971-02-28 -> 1971-06-30`).

Consecutive trades no longer share a date (trade N ends `01-31`, trade N+1 starts
`02-01`), so nothing reads as double-counting.

**Why period-based, not execution-based.** The trade log is a period-level holding
record (one row per run of ME periods), not a fill blotter. `start_date` is derived
from the period boundary and is deliberately independent of `trade_execution`, so
the same holding shows the same dates under `signal_close` and `next_close`, and
execution-price sampling stays a Simulation concern that never leaks into reporting
(per the CLAUDE.md `trade_execution` guardrail). Accepted, documented limitation:
under `next_close` the displayed `start_date` (first-of-period) precedes the actual
fill by a day or two - it is a period label, not the literal execution date.

**Layer placement.** The derivation is a computation and stays in Analytics
(`_build_model_trades`). Presentation is untouched and continues to do zero
computation - `_write_trade_row` (`excel.py:2480-2488`) writes the supplied
`start_date` through with `date_fmt`, and `set_column(5, 6, 12)` column widths are
unaffected.

**Contract change.** `ModelTrade.start_date` semantics shift from "period-end
label" to "inclusive first calendar day of the holding period" - a constructed
calendar date, not a trading day that appears in the price index. `end_date`
remains the last held period-end. Update the `ModelTrade` docstring
(`contracts.py:818-846`) accordingly; the current line "Dates are period-end
labels and duration is the period count" is now half-wrong and must be reworded to
distinguish `start_date` (first calendar day of the period) from `end_date` (last
held period-end).

No `docs/DECISIONS.md` entry is superseded; this is a presentation-semantics fix,
not an architectural change.

## Implementation
Single tier, one change plus its contract doc and tests:

1. `analytics.py` `_build_model_trades`: set
   `start_date=episode_index[0].date().replace(day=1)`.
2. `contracts.py`: reword the `ModelTrade` docstring for the new `start_date`
   semantics and the accepted `next_close` limitation.
3. `tests/analytics/test_analytics.py`: update the affected assertions (see Tests).

## Tests
Per `docs/AGENTS.md` -> Testing Conventions.

- **Update `test_live_window_segmentation_dates_and_returns`
  (`test_analytics.py:446-469`).** The fixture's first episode is the two-period
  SPY hold starting at the `2021-01-31` period-end. Change:
  - `assert report.trades[0].start_date == date(2021, 1, 31)` (line 464) to
    `assert report.trades[0].start_date == date(2021, 1, 1)`.
  - `end_date` assertion (line 465, `date(2021, 2, 28)`) stays unchanged.
- **Add a single-period assertion.** In the same fixture the second episode
  (`VEU`, duration 1, first held period `2021-03-31`) is the regression case.
  Add assertions that it reads `start_date == date(2021, 3, 1)` and
  `end_date == date(2021, 3, 31)` - i.e. `start_date != end_date` for a
  one-period hold. This is the specific defect the fix closes.
- **Acceptance criteria:**
  - Every `ModelTrade.start_date` equals the first day of the month of its first
    held period.
  - No single-period trade has `start_date == end_date`.
  - `end_date`, `duration`, and returns are byte-for-byte unchanged from before.

The Presentation fixtures in `tests/presentation/test_excel.py` (the hand-built
`ModelTrade` objects at lines 376-402) need no change: Presentation writes the
supplied `start_date` through unchanged, so those tests still pass. Optionally
their fixture `start_date` values could be set to first-of-month for realism, but
that is not required for correctness and is not part of this change.

## Constraints
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The change
  is a one-line edit inside an existing loop; complexity is unaffected.
- Full CI gate set clean before the branch lands (ruff format, ruff check,
  mypy src/, pytest, xenon, pip-audit).
- Do not touch `end_date`, `duration`, returns, Presentation logic, or the
  `trade_execution` execution basis.

## Docs
- `docs/layers/analytics.md`: if it documents `ModelTrade.start_date` as a
  period-end label, update it to the first-calendar-day-of-period semantics. If it
  does not mention the field, no change.
- `docs/layers/presentation.md`: no change (Presentation behavior is unchanged).
- `contracts.py` `ModelTrade` docstring: updated as part of the code change (above).
- No `docs/DECISIONS.md` addendum (not an architectural change).

## Files
- `src/tassall/analytics/analytics.py` - `_build_model_trades` start_date derivation.
- `src/tassall/contracts.py` - `ModelTrade` docstring.
- `tests/analytics/test_analytics.py` - updated + added trade-date assertions.
- `docs/layers/analytics.md` - only if it currently states the old start_date
  semantics.

## Deferred
- The general (non-monthly) rule `(period-end immediately preceding the first held
  period) + 1 calendar day`, and sourcing the first trade's pre-live period-end
  (which warmup truncation drops from `period_returns`). This only matters if the
  Trades surface is later un-gated beyond monthly; the monthly `replace(day=1)`
  implementation does not need it. Deferred with the surface gate.
