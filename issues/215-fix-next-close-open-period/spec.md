# Book the current open period for next_close runs (#215)

**Type:** fix - `next_close` open-ended runs drop the current, still-open month and flag a spurious end-shortfall asterisk; book the open period marked-to-market instead.
**Files:** `src/tassall/simulation/simulation.py`, `docs/layers/simulation.md`, `tests/simulation/test_simulation.py`, `tests/test_integration.py`
**Branch:** fix/next-close-open-period  (this PR closes #215)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

An open-ended `next_close` run (no `end_date`, so it defaults to today) currently
drops the current, still-open month from the performance series and reports its
End Date one period short with a shortfall asterisk. On 2026-08-19,
`tassall TDM-Next-Close` reports `2026-07-31*` and shows no August figure, even
though real prices exist through 2026-08-18. `tassall TDM` (default
`signal_close`) books the partial August period and reports `2026-08-19` cleanly.

The user-facing expectation, corroborated by PortfolioVisualizer, is that a live
run 19 days into a month shows a value for the open month. PV keeps the current
open month in **both** execution modes and marks the open position to the latest
available close; the execution basis only changes the entry price of prior
rotations, never whether the current incomplete month is shown.

This change makes `next_close` book the current open period, marked to the latest
available signal-frame close (the same value `signal_close` uses), so:

- The open month shows a real return.
- The End Date reports the requested date (`2026-08-19`), matching `signal_close`.
- No shortfall, so no asterisk, and no spurious Excel highlighting.
- The #112 Trades tab renders the open August row automatically (no trades-view
  code change).

## Scope

**In scope**

- `simulation.py` `next_close` execution-price sampling and the trailing-tail
  clip: spare the current open (live-edge) period by marking it to the
  signal-close period price instead of clipping it.
- The consequent effective-window / `end_shortfall` behavior (resolves on its own
  once the open period books; no special-casing of the shortfall paths).
- Tests for the new booking behavior, including that genuine mid-history trailing
  gaps still clip and flag.
- `docs/layers/simulation.md` step 3a update.

**Out of scope**

- `signal_close`, which is already correct - unchanged.
- The execution basis for prior (completed) periods - the entry price of earlier
  rotations stays exactly as-is (strict next-close sampling).
- Genuine mid-history trailing-gap flagging - must be preserved, not weakened.
- The #112 Trades / open-position / current-signal analytics code - it derives
  from `period_returns` and already handles the open/partial case; verify only.
- Presentation layer (`excel.py` `format_effective_window`, highlighting) - no
  change needed; it keys off `end_shortfall`, which becomes False naturally.

## Design

### Current mechanism (the defect)

In `SimulationLayer.run()` (`simulation.py:166-181`), the `next_close` branch:

1. `_compute_execution_period_prices(prices, model)` builds a frame indexed by the
   monthly boundaries from `_compute_period_prices(prices.prices, freq)`. Each
   cell is sampled by `_execution_price_for_boundary` (`simulation.py:631`): the
   next genuine session close *after* that period's anchor. For the current open
   month the anchor is the last signal session (2026-08-18) and there is no
   session after it, so `execution_pos >= len(native)` returns `NaN`.
2. `_clip_unexecutable_tail` (`simulation.py:708`) computes `pct_change` on that
   frame and drops trailing periods whose required-set (nonzero-weight tickers +
   risk-free) lacks a valid execution return. The August `NaN` makes August
   unexecutable, so it is clipped and `execution_clipped` is `True`.
3. `end_shortfall = end_shortfall or execution_clipped` (`simulation.py:216`) and,
   independently, `_window_shortfalls` (`simulation.py:552`) flags it because the
   effective end month (July) < the requested end month (August). Either path
   alone produces the asterisk.

### The fix - mark the open live-edge period to the signal-close price

The one change of substance is in `_compute_execution_period_prices`: for the
**current open (live-edge) period only**, substitute the signal-close period
price for the boundary's sampled cell instead of leaving it `NaN`. Everything
downstream (`_clip_unexecutable_tail`, `_window_shortfalls`, the shortfall OR,
Presentation) then resolves correctly with no further special-casing.

**Predicate for "current open (live-edge) period" (resolves open question 1).**
A boundary is the current open period iff its period-end label lies strictly past
the last available signal session:

```
signal_end = prices.prices.index.max()          # e.g. 2026-08-18
boundary   = <a resample period-end label>       # e.g. 2026-08-31
is_open_period = pd.Timestamp(boundary) > signal_end
```

Only this boundary (there is at most one - the final resample bucket) receives
the fallback. Every earlier boundary sits at `boundary <= signal_end` and keeps
strict next-close sampling, so a ticker that stopped reporting mid-history (a
genuine trailing gap) still returns `NaN`, still clips, and still flags. The
predicate is a pure property of the boundary vs the data edge; it does not
inspect whether `end_date` was open-ended, so it behaves identically for an
explicit `end_date` that lands in the current month.

**Which price the open period marks to (resolves open question 2).** Reuse the
signal-close period price for that one boundary - the value
`_compute_period_prices(prices.prices, freq)` already holds at that label, which
is the period's own last daily close (2026-08-18). Concretely, in
`_compute_execution_period_prices` compute the signal-close period frame once and,
for the open-period boundary, fill each ticker's cell from it rather than calling
`_execution_price_for_boundary`. The resulting open-period return is the latest
close over the position's next-close entry price from the prior boundary - a
mark-to-market of the open position.

**Safety valve (genuine dark held ticker).** If the held ticker is genuinely dark
in the open period, its signal-close period price is *also* `NaN`, so the fallback
supplies nothing, `_execution_period_is_valid` still fails for the required set,
and the period still clips and flags. The relaxation only books a period that has
a real latest close for every held ticker - it cannot fabricate a return.

**No look-ahead.** The mark is the signal-frame close (inside `prices.prices`, at
or before `end_date`); it does not read from `execution_prices` past the boundary
and does not extend `prices` past `end_date`. The CLAUDE.md execution-tail rule
holds - `execution_prices` / `native_observations` remain the only surface sampled
for completed periods, and the signal frame stays bounded by `end_date`.

### Why the shortfall paths need no special-casing

Once the open period books, `live_weights` keeps the `2026-08-31` row, so
`effective_end = 2026-08-31`. `_window_shortfalls` (ME): `(2026, 8) < (2026, 8)`
is `False`. `execution_clipped` is `False` because nothing trailing was clipped.
So `end_shortfall` is `False`, `format_effective_window` (`excel.py:833`) emits
the plain requested date `2026-08-19`, and no cell is highlighted - matching
`signal_close`. The `:216` OR and the `:552` comparison are left as they are;
they now simply see a fully covered window.

### Downstream: #112 Trades tab (resolves open question 3, verify-only)

`_compute_trades_report` (`analytics.py:337`) builds off
`result.period_returns.index`. Once the open period books, `live_index` extends to
`2026-08-31`; the existing open/partial logic (`analytics.py:350-356`) fires:
`episodes[-1][2][-1] == live_index[-1]`, `is_partial = model.end_date <
live_index[-1].date()` (True), so `is_open=True`, `is_partial=True`,
`as_of = prices.index[-1] = 2026-08-18`. The open August row renders exactly as
`signal_close` already produces it. No analytics or presentation code changes;
add a test that asserts the row appears for `next_close`.

### DECISIONS.md

The trailing-tail clip for `next_close` was introduced with the `trade_execution`
feature; this narrows it so it no longer swallows the current open period. Add a
`docs/DECISIONS.md` addendum (newest-first, no Status field, dated) recording that
`next_close` now books the live-edge open period marked-to-market rather than
clipping it, and why (parity with `signal_close` and PV; the clip was only ever
meant to drop genuinely unexecutable periods, not the not-yet-closed current one).
Do not edit prior entries.

## Implementation

Single tier - the change is localized to `_compute_execution_period_prices` plus
tests and docs.

1. In `_compute_execution_period_prices` (`simulation.py:655`): compute the
   signal-close period frame `_compute_period_prices(prices.prices, freq)` once
   (the `boundaries` index already comes from it - reuse the frame, not just its
   index). For the open-period boundary (`boundary > signal_end`), fill each
   ticker's cell from that signal-close frame; for all other boundaries, sample
   via `_execution_price_for_boundary` as today. Keep `signal_end` as the existing
   `pd.Timestamp(prices.prices.index.max())`.
2. Confirm no change is needed in `_clip_unexecutable_tail`,
   `_execution_period_is_valid`, `_window_shortfalls`, or the `:216` OR - they
   resolve correctly once the open cell is non-NaN. If a helper is added to keep
   `_compute_execution_period_prices` under the complexity gate, keep it
   module-level and testable.
3. Update `docs/layers/simulation.md` step 3a and add the `docs/DECISIONS.md`
   addendum on close.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Add to
`tests/simulation/test_simulation.py` unless noted.

1. **Open live-edge period books, not clipped.** `next_close`, monthly, signal
   data ending mid-month (last session before the month-end boundary). Assert the
   final `period_returns` row is the open-month boundary, `effective_end` equals
   that boundary, `end_shortfall is False`, and the open-month model return equals
   the mark-to-market value (latest close over the prior boundary's next-close
   entry).
2. **Genuine mid-history trailing gap still clips and flags.** A held ticker whose
   native series ends several complete periods before `signal_end`. Assert the
   tail is clipped, `effective_end` is the last executable period, and
   `end_shortfall is True` - the relaxation must not swallow this.
3. **Dark held ticker in the open period still clips.** Open-period boundary
   `> signal_end` but the held ticker has no signal-close price in it. Assert it
   still clips and flags (safety valve).
4. **Parity vs signal_close on the open month.** Same model/data under
   `signal_close` and `next_close`: assert both include the open-month boundary
   and report the same effective window (the open-month return may differ by
   entry basis; the *window* and shortfall flags must match).
5. **Completed-end run unchanged (regression).** `next_close` with an explicit
   `end_date` on a completed month (e.g. `2026-06-30`) still books through that
   month with no asterisk and no behavior change - the predicate does not perturb
   the non-live-edge path.
6. **#112 Trades open row for next_close** (in the trades-report test module,
   wherever `_compute_trades_report` is covered): with the open period booked, the
   final trade is `is_open`, `is_partial`, and carries `as_of` = last signal
   session. No trades-view code changed; this pins the derived behavior.
7. **Integration** (`tests/test_integration.py`): extend the existing
   `effective_end` / `end_shortfall` next_close integration coverage to include an
   open-live-edge case asserting the open period books with `end_shortfall False`.

Acceptance:
- `tassall TDM-Next-Close` on an open-ended run reports the current month as its
  End Date with no asterisk, and the run summary / Excel results show the open
  month.
- `tassall TDM-Next-Close --set end_date=2026-06-30` is unchanged.
- The open-month number is validated against PortfolioVisualizer's open-trade
  asset performance for the reference TDM model; minor divergence from PV's exact
  cumulative figure is acceptable (prior-trade entry basis differs), but the
  open-month asset performance should be sane and directionally correct.
- Full suite green; CI gate set clean.

## Constraints

- **Layer boundaries.** The change lives entirely in the Simulation layer.
  Resampling stays owned by the Indicator layer's `trading_frequency`; Presentation
  does zero computation; the fix does not touch the Allocation `shift(1)` or move
  warmup truncation.
- **Execution-tail rule (CLAUDE.md).** `prices` stays bounded by `end_date`; the
  open-period mark is read from the signal frame, never from `execution_prices`
  past the boundary. Do not extend `prices` past `end_date`.
- **xenon complexity gate:** max-absolute B, cyclomatic complexity <= 10. Extract
  a module-level helper if `_compute_execution_period_prices` would exceed it.
- **No em-dashes** in prose/logs/comments (plain hyphens).
- Registry keys, contract shape (`BacktestResult` fields), and the shortfall
  frequency-granularity convention are unchanged.

## Docs

- `docs/layers/simulation.md` - update step 3a to describe that the `next_close`
  trailing-tail clip spares the current open (live-edge) period, marking it to the
  signal-close period price; genuine trailing gaps still clip and set
  `end_shortfall`.
- `docs/DECISIONS.md` - newest-first dated addendum (see Design); do not edit
  prior entries.
- Guardrail refresh at close per `/close-issue`.

## Files

- `src/tassall/simulation/simulation.py` - `_compute_execution_period_prices`
  (open-period fallback); a small module-level helper if needed for the gate.
- `docs/layers/simulation.md` - step 3a.
- `docs/DECISIONS.md` - addendum (on close).
- `tests/simulation/test_simulation.py` - cases 1-6.
- `tests/test_integration.py` - case 7.

## Deferred

- Any change to the entry-price basis of completed `next_close` periods (stays
  strict next-close).
- Any `signal_close` change.
- Reconciling TASSALL's cumulative balance to PV's exact figure (entry-basis
  differences are expected and out of scope; only the open-month behavior is
  validated here).
