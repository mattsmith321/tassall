# Trades tab Start Date reads as first-of-period, not a duplicate period-end (#211)

**Type:** fix - the Trades tab `Start Date` no longer equals `End Date` for a single-period hold.
**Files:** `src/tassall/analytics/analytics.py`, `src/tassall/contracts.py`, `tests/analytics/test_analytics.py`, `docs/DECISIONS.md`, `docs/layers/presentation.md`
**Branch:** fix/trades-start-date-first-of-period  (this PR closes #211)
**Status:** GO v3 (approved for implementation)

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
- The `docs/DECISIONS.md` addendum and the `docs/layers/presentation.md` (and, if
  applicable, `docs/layers/analytics.md`) date-semantics wording.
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

**Superseded decision.** The 2026-08-18 `docs/DECISIONS.md` entry "Model Trades
uses held episodes and terminal decisions" records: "Episode dates use TASSALL's
period-end labels rather than PortfolioVisualizer's period-start convention." This
change narrowly reverses that for `start_date` only - it now renders the inclusive
first calendar day of the holding period (a period-start-style label), while
`end_date` keeps its period-end label. This is a genuine (if small) supersession of
a recorded date-semantics choice, so it requires a new `docs/DECISIONS.md` addendum
(appended newest-first; the old entry is never edited), narrowly scoped to the
`start_date` semantics and stating that `end_date`, episode segmentation, partial
detection, and returns are unchanged.

## Implementation
Single tier, one code change plus its contract doc, layer/decision docs, and tests:

1. `analytics.py` `_build_model_trades`: set
   `start_date=episode_index[0].date().replace(day=1)`.
2. `contracts.py`: reword the `ModelTrade` docstring for the new `start_date`
   semantics and the accepted `next_close` limitation.
3. `docs/DECISIONS.md`: append a new addendum (newest-first, do not edit the
   2026-08-18 "Model Trades" entry) recording the narrow `start_date` supersession
   (see Design -> Superseded decision).
4. `docs/layers/presentation.md`: update the Trade Log bullet (currently "one row
   per holding episode, with period-end dates", line ~114) to state the exact
   distinction - `start_date` renders the inclusive first calendar day of the
   holding period, `end_date` the last held period-end. Presentation code is
   unchanged (still a pure write-through); only the doc's description of rendered
   behavior changes.
5. `tests/analytics/test_analytics.py`: update the affected assertions (see Tests).

## Tests
Per `docs/AGENTS.md` -> Testing Conventions.

- **Update `test_live_window_segmentation_dates_and_returns`
  (`test_analytics.py:446-469`).** The fixture's first episode is the two-period
  SPY hold starting at the `2021-01-31` period-end. Change:
  - `assert report.trades[0].start_date == date(2021, 1, 31)` (line 464) to
    `assert report.trades[0].start_date == date(2021, 1, 1)`.
  - `end_date` assertion (line 465, `date(2021, 2, 28)`) stays unchanged.
- **Add a single-period regression case.** In the same fixture the second episode
  (`VEU`, duration 1, first held period `2021-03-31`) is the regression case - it
  is the trade that previously showed `start_date == end_date`. Add explicit
  assertions that pin both its new date span and that its unchanged fields did not
  move:
  - `report.trades[1].start_date == date(2021, 3, 1)`
  - `report.trades[1].end_date == date(2021, 3, 31)` (so `start_date != end_date`)
  - `report.trades[1].duration == 1`
  - `report.trades[1].model_return` ≈ `0.02` (the sole period return)
  - `report.trades[1].benchmark_return` ≈ `-0.02`
  - `report.trades[1].excess_return` ≈ `0.04` (`model_return - benchmark_return`)
  Use `np.isclose` for the return assertions, matching the existing test style.
- **Acceptance criteria:**
  - `start_date` equals the first day of the month of its first held period for
    every trade (trade 0 `2021-01-01`, trade 1 `2021-03-01`).
  - No single-period trade has `start_date == end_date` (the VEU regression case).
  - The fields this change must not touch are pinned unchanged by the assertions
    above and the existing ones: trade 0's `end_date` (`2021-02-28`), all three
    `duration` values (`[2, 1, 2]`), trade 0's model and benchmark returns, and the
    VEU episode's model, benchmark, and excess returns. (Scope the "unchanged"
    claim to these explicitly asserted fields rather than an unverifiable
    byte-for-byte guarantee.)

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
- `docs/DECISIONS.md`: new newest-first addendum recording the narrow `start_date`
  supersession of the 2026-08-18 "Model Trades" entry (see Design). The old entry
  is left intact.
- `docs/layers/presentation.md`: update the Trade Log bullet (line ~114) from
  "period-end dates" to the `start_date` first-calendar-day / `end_date`
  period-end distinction. Presentation *logic/code* is unchanged (still a pure
  write-through); the rendered `start_date` value changes only because Analytics
  now supplies it differently.
- `docs/layers/analytics.md`: if it documents `ModelTrade.start_date` as a
  period-end label, update it to the first-calendar-day-of-period semantics. If it
  does not mention the field, no change.
- `contracts.py` `ModelTrade` docstring: updated as part of the code change (above).

## Files
- `src/tassall/analytics/analytics.py` - `_build_model_trades` start_date derivation.
- `src/tassall/contracts.py` - `ModelTrade` docstring.
- `tests/analytics/test_analytics.py` - updated + added trade-date assertions.
- `docs/DECISIONS.md` - narrow-supersession addendum (newest-first).
- `docs/layers/presentation.md` - Trade Log date-semantics bullet.
- `docs/layers/analytics.md` - only if it currently states the old start_date
  semantics.

## Deferred
- The general (non-monthly) rule `(period-end immediately preceding the first held
  period) + 1 calendar day`, and sourcing the first trade's pre-live period-end
  (which warmup truncation drops from `period_returns`). This only matters if the
  Trades surface is later un-gated beyond monthly; the monthly `replace(day=1)`
  implementation does not need it. Deferred with the surface gate.
