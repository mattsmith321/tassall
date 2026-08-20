# Book the current open period for next_close runs (#215)

**Type:** fix - `next_close` open-ended runs drop the current, still-open month and flag a spurious end-shortfall asterisk; book the open period marked-to-market instead.
**Files:** `src/tassall/simulation/simulation.py`, `docs/layers/simulation.md`, `docs/DECISIONS.md`, `tests/simulation/test_simulation.py`, `tests/analytics/test_analytics.py`, `tests/test_integration.py`, `tests/market_data/test_market_data.py` (full list in the Files section below)
**Branch:** fix/next-close-open-period  (this PR closes #215)
**Status:** draft v3 (review #2 folded); awaiting re-review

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
  clip: spare the current open (live-edge) period - the final boundary whose
  strict next-close sample fails because no successor session exists - by marking
  it to the signal-close period price instead of clipping it. Applied uniformly
  across all trading frequencies (`ME`, `W-*`, `D`, `B`); no frequency carve-out.
- The consequent effective-window / `end_shortfall` behavior (resolves on its own
  once the open period books; no special-casing of the shortfall paths).
- Tests for the new booking behavior, including that genuine mid-history trailing
  gaps still clip and flag, and that a completed requested month whose label is a
  non-session date keeps the strict next-close basis.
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

**Predicate for "current open (live-edge) period" (resolves open question 1;
corrected in review #1, finding 1).** The trigger is NOT "the boundary label is
later than `signal_end`." `resample("ME").last()` (and `W-*`) labels a bucket at
the calendar period-end even when that date is not a trading session, so
`boundary > signal_end` is true for almost every monthly bucket - including a
**completed** requested month whose genuine next close sits in the execution tail.
Example: signal data through Friday 2026-05-29 gives boundary `2026-05-31`; with
`end_date == 2026-05-31` that month is complete and the execution surface contains
the real next close on `2026-06-01`. A label-vs-`signal_end` test would wrongly
substitute the `2026-05-29` signal close and corrupt a completed period's
execution basis (violating Scope, the completed-end regression test, and the
acceptance criterion). `W-*` has the identical problem when the week-end label is
a market holiday.

The correct trigger has **two conditions that must both hold** (this is the
review #2, finding 1 correction). The naive "no successor session" branch alone
is necessary but NOT sufficient: it also fires for a ticker whose history
genuinely exhausts inside the final *completed* period, which must stay strict and
clip.

*Condition A - the run is at the true live edge.* `PriceData.terminal_observations`
(`contracts.py:312-313`, 347-349) records, per ticker, the first genuine session
after `Model.end_date` in full fetched history, and `None` is the explicit
exhaustion marker (built by `_build_execution_provenance`,
`market_data.py:561-586`). The run reaches the live edge iff **no ticker has any
session after `end_date`**:

```
is_live_edge = all(v is None for v in prices.terminal_observations.values())
```

An open-ended run (`end_date` defaults to today) has nothing past today, so every
value is `None` -> `is_live_edge` is `True`. A completed-past window where any
ticker still has data after `end_date` yields at least one non-`None` value ->
`is_live_edge` is `False`.

*Condition B - the ticker's final-boundary strict sample fails because no session
follows.* `_execution_price_for_boundary` (`simulation.py:631`) returns `NaN` for
three distinct reasons; only the first is a no-successor edge:

- `execution_pos >= len(native)` (line 646-647) - no session exists after the
  anchor in this ticker's native series.
- `execution_date not in execution_prices.index` or the value is `NaN`
  (line 649-651) - a session exists but has no execution price. Genuine gap; keep
  clipping.
- `anchor_pos < 0` (line 641-642) - no signal session at/before the boundary
  (leading edge); irrelevant to the trailing case.

So: **mark a ticker's final-boundary cell to the signal-close price only when
`is_live_edge` is `True` AND that ticker's strict sample fails via the
`execution_pos >= len(native)` branch.** The fallback touches at most the single
final bucket, per ticker.

Why both are needed - Codex's counterexample (finding 1): a held asset with genuine
observations through Friday 2026-05-29 and *no later history at all*,
`end_date == 2026-05-31` (a completed month), and a healthy risk-free ticker whose
`2026-06-01` successor exists. The asset's `2026-05-31` boundary fails via
`execution_pos >= len(native)` (condition B true), and its prior `2026-04-30`
sample has a valid early-May successor, so a naive branch-only trigger would book
May on the fallback basis - wrong: May is a completed, genuinely-unexecutable-tail
period that must clip and flag. Condition A rejects it: the risk-free ticker's
`terminal_observations` is `2026-06-01` (non-`None`), so `is_live_edge` is `False`
and no substitution occurs; the asset's `NaN` stands and the tail clips as before.

The plain completed-month case (`end_date == 2026-05-31`, healthy tickers with a
`2026-06-01` successor) is doubly safe: condition A is `False`, and even reaching
condition B the strict sample finds `2026-06-01`. Only a run whose window reaches
the true data edge substitutes.

**Frequency-agnostic; uniform across ME / W-* / D / B (resolves open question 2's
D/B fork, finding 2).** The two-condition trigger is a property of the data edge
(`terminal_observations`) and the per-ticker successor, not of the label geometry,
so it selects the terminal bucket for every frequency and rejects a completed
per-ticker exhaustion for every frequency. TASSALL ships monthly (`ME`) today;
**weekly (`W-*`) models are a near-term addition**, so W-* parity is a real
requirement, not hypothetical. `D` and `B` get the same treatment for free: at a
live edge the terminal daily/business bucket marks to its own signal-close, and
because the prior bucket's strict next-close is that same close, the terminal
daily row books ~0% (you entered at today's close and it is still today's close -
internally consistent, harmless); a completed daily bucket whose ticker genuinely
exhausts on that date has `is_live_edge` `False` (other tickers continue) and
stays strict. No frequency is carved out.

**Which price the open period marks to (resolves open question 2).** Reuse the
signal-close period price for that one boundary - the value
`_compute_period_prices(prices.prices, freq)` already holds at that label, which
is the period's own last daily close (2026-08-18). Concretely, in
`_compute_execution_period_prices` compute the signal-close period frame once and,
when `is_live_edge` holds, for a ticker whose final-boundary strict sample fails
via the "no successor session" branch, fill that ticker's cell from the
signal-close frame instead of leaving it `NaN`. The resulting open-period return
is the latest close over the
position's next-close entry price from the prior boundary - a mark-to-market of
the open position.

**Where the gap-clip safety actually comes from (corrected in review #1,
finding 3).** The v1 rationale ("a dark held ticker has a NaN signal-close price")
was wrong: Market Data applies a general `prices.ffill()` (`market_data.py:259-263`)
after recording `availability`, so a dark ticker carries a stale forward-filled
signal-close price, not `NaN`. The real safety is that the fallback rewrites **only
the final boundary's** endpoint; the open-period return still needs the **prior**
boundary's strict next-close as its other endpoint. A held ticker that went dark
has no genuine session after the preceding boundary, so its prior strict endpoint
is `NaN`, the `pct_change` is `NaN`, `_execution_period_is_valid` fails for the
required set, and the period still clips and flags. Independently, the dead-zone
clip (step 3b) still removes an entirely dark traded universe on `availability`,
not returns. The relaxation cannot fabricate a return from a stale ffill because
it never touches the prior endpoint.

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
   index). Compute `is_live_edge = all(v is None for v in
   prices.terminal_observations.values())` once. Sample every boundary via
   `_execution_price_for_boundary` as today; **only when `is_live_edge`**, for the
   **final** boundary, where a ticker's strict sample fails via the "no successor
   session" branch (`execution_pos >= len(native)`), substitute that ticker's
   signal-close value. Distinguish that branch from the missing-price branch - the
   cleanest route is to have `_execution_price_for_boundary` (or a sibling helper)
   report *why* it returned `NaN` (e.g. a small enum / sentinel), so the caller
   substitutes only on "no successor session" and never on a genuine missing-price
   gap. Do not key off `boundary > signal_end` or any label-geometry test, and do
   not substitute on the branch alone without the `is_live_edge` gate (see Design,
   findings 1 across both review rounds).
2. `is_live_edge` lives inside `_compute_execution_period_prices`, which is
   invoked only on the `next_close` branch (`simulation.py:173`) and requires
   `prices.execution_prices` (raises otherwise). In `next_close` mode
   `terminal_observations` is always populated, so `all(...)` is meaningful there;
   it is never consulted for `signal_close` (that branch never enters this
   function), so the empty-dict `all([]) == True` degenerate case is inert. State
   this guard in a comment rather than relying on it implicitly.
3. Confirm no change is needed in `_clip_unexecutable_tail`,
   `_execution_period_is_valid`, `_window_shortfalls`, or the `:216` OR - they
   resolve correctly once the open cell is non-NaN. If a helper is added to keep
   `_compute_execution_period_prices` under the complexity gate, keep it
   module-level and testable.
4. Update `docs/layers/simulation.md` step 3a and add the `docs/DECISIONS.md`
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
3. **Dark held ticker in the open period still clips (real ffill shape, finding
   3).** Build the case through the production `PriceData` shape - a held ticker
   that goes dark before the final boundary, with Market Data's `prices.ffill()`
   applied so its signal-close price is a stale forward-fill, NOT an injected
   `NaN` cell. Assert the tail still clips and `end_shortfall is True`, and prove
   the mechanism: the required-set return is invalid because the ticker's *prior*
   boundary strict endpoint is `NaN` (no genuine successor session), not because
   the final mark is `NaN`. Injecting a NaN fallback cell would not exercise the
   real safety path.
4. **Parity vs signal_close on the open month.** Same model/data under
   `signal_close` and `next_close`: assert both include the open-month boundary
   and report the same effective window (the open-month return may differ by
   entry basis; the *window* and shortfall flags must match).
5. **Completed requested month with a non-session label stays strict (finding
   1/6).** The regression that actually guards the corrected predicate: a
   `next_close` run whose `end_date` is a completed period-end that is NOT a
   trading session (e.g. month-end on a weekend/holiday such as `2026-05-31`),
   with a genuine strict next session available in the execution tail
   (`2026-06-01`). Assert the final period books on the **strict next-close**
   basis (the `2026-06-01` execution price), NOT the `2026-05-29` signal close,
   and no asterisk - i.e. the fallback does not fire. Add a `W-*` analogue where
   the week-end label is a market holiday. Also keep a plain weekday-month-end
   completed run (e.g. `2026-06-30`) as an unchanged-behavior smoke check.
6. **Completed-period late per-ticker exhaustion still clips (the review #2
   finding 1/4 guard - the case draft v2 got wrong).** A `next_close` run where the
   HELD ticker has genuine data *through the final requested period* and no later
   history anywhere (its `terminal_observations` is `None`), its *prior* boundary
   has a valid strict successor, AND another ticker (the risk-free) has a genuine
   session after `end_date` (its `terminal_observations` is non-`None`, so
   `is_live_edge` is `False`). Example: held asset through Friday `2026-05-29`, no
   later history; `end_date == 2026-05-31`; risk-free with a `2026-06-01`
   successor. Assert the final (`2026-05-31`) period is CLIPPED and
   `end_shortfall is True` - the fallback must NOT fire because `is_live_edge` is
   `False`, even though the held ticker's final-boundary sample fails via
   `execution_pos >= len(native)`. Add the `W-*` and `D`/`B` analogues of this
   late-exhaustion case. Pair each with a healthy live-edge counterpart (all
   `terminal_observations` `None`) that DOES book, so the implementation must
   consult `is_live_edge` rather than merely recognize the helper branch.
7. **D/B terminal period books uniformly at a live edge (finding 2).** A `D` or `B`
   `next_close` run reaching the data edge (all `terminal_observations` `None`):
   assert the terminal daily/business bucket is retained (not clipped),
   `end_shortfall is False`, and the terminal row books ~0% (mark == prior
   next-close == the terminal session's own close).
8. **#112 Trades open row for next_close** (`tests/analytics/test_analytics.py`,
   where `_compute_trades_report` is covered): with the open period booked, the
   final trade is `is_open`, `is_partial`, and carries `as_of` = last signal
   session. No trades-view code changed; this pins the derived behavior.
9. **Simulation integration** (`tests/test_integration.py`): extend the existing
   `effective_end` / `end_shortfall` next_close integration coverage to include an
   open-live-edge case asserting the open period books with `end_shortfall False`.
10. **Market Data ffill interaction** (`tests/market_data/test_market_data.py`,
   finding 3): pin that a dark trailing ticker is forward-filled in
   `PriceData.prices` while `availability` records the gap, so the Simulation
   safety path in test 3 rests on the real production shape rather than an
   assumption about NaNs.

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
- **xenon complexity gate:** max-absolute B, cyclomatic complexity <= 10.
  `_compute_execution_period_prices` is currently rank B (CC 6); the added
  final-boundary branch keeps it under the CC <= 10 gate, but recheck after
  implementation and extract a module-level helper if it tips over. If the
  NaN-reason distinction lands in `_execution_price_for_boundary`, recheck that
  function too.
- **No em-dashes** in prose/logs/comments (plain hyphens).
- Registry keys, contract shape (`BacktestResult` / `PriceData` fields), and the
  shortfall frequency-granularity convention are unchanged. The change consumes
  the existing `PriceData.terminal_observations`; it does not add contract fields.
- **NaN-reason plumbing:** distinguish the sampler's three NaN reasons with a
  module-level enum or sentinel in `simulation.py`, NOT a private dataclass -
  all dataclasses live in `contracts.py` (finding 5), and this is layer-internal
  detail that does not belong in the contract.

## Docs

- `docs/layers/simulation.md` - update step 3a to describe that the `next_close`
  trailing-tail clip spares the current open (live-edge) period - gated on
  `is_live_edge` (all `terminal_observations` `None`) plus the no-successor sample
  branch - marking it to the signal-close period price; genuine mid-history gaps
  AND completed-period per-ticker exhaustions still clip and set `end_shortfall`.
- `docs/DECISIONS.md` - newest-first dated addendum (see Design); do not edit
  prior entries.
- Guardrail refresh at close per `/close-issue`.

## Files

- `src/tassall/simulation/simulation.py` - `_compute_execution_period_prices`
  (final-boundary fallback); `_execution_price_for_boundary` (or a sibling) to
  report the NaN reason so the caller distinguishes "no successor session" from a
  missing-price gap; a small module-level helper if needed for the gate.
- `docs/layers/simulation.md` - step 3a.
- `docs/DECISIONS.md` - addendum (on close).
- `tests/simulation/test_simulation.py` - cases 1-7.
- `tests/analytics/test_analytics.py` - case 8.
- `tests/test_integration.py` - case 9.
- `tests/market_data/test_market_data.py` - case 10.

## Deferred

- Any change to the entry-price basis of completed `next_close` periods (stays
  strict next-close).
- Any `signal_close` change.
- Reconciling TASSALL's cumulative balance to PV's exact figure (entry-basis
  differences are expected and out of scope; only the open-month behavior is
  validated here).
