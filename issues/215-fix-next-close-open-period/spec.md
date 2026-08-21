# Book the current open period for next_close runs (#215)

**Type:** fix - `next_close` runs whose window reaches the present drop the current, still-open period and flag a spurious end-shortfall asterisk; book that period marked-to-market instead.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `src/tassall/simulation/simulation.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/excel.py`, `docs/layers/simulation.md`, `docs/DECISIONS.md`, and tests (full list in the Files section).
**Branch:** fix/next-close-open-period  (this PR closes #215)
**Status:** GO v6 (approved for implementation, review #6 2026-08-20)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

A `next_close` run whose requested window reaches the present drops the current,
still-open period from the performance series and flags its End Date one period
short with a shortfall asterisk. On 2026-08-19, `tassall TDM-Next-Close` (no
`end_date` set, so it defaults to today) reports `2026-07-31*` and shows no August
figure, even though real prices exist through 2026-08-18. `tassall TDM` (default
`signal_close`) books the partial August period and reports cleanly.

The user-facing expectation, corroborated by PortfolioVisualizer, is that a live
run shows a value for the current open period, marked to the latest available
close. This change books that period for `next_close` so the open month shows a
real return, the End Date is reported honestly with no spurious asterisk, and the
#112 Trades tab renders the open row.

The run is "open" (its terminal period is still in progress) whenever the requested
`end_date` reaches the present or the future. That covers two shapes the user
runs:

- **Open-ended** (`end_date` blank -> defaults to today): the terminal period is
  the current month.
- **Explicit future `end_date`** (e.g. a script that runs all year with
  `--set "end_date=2026-12-31"`): the run should use whatever data actually
  exists, book through the live data edge, and not flag the not-yet-reached future
  as an End-Date shortfall.

A genuinely historical run (`end_date` in the past) is a backtest and keeps
today's behavior: its unexecutable trailing tail clips and flags.

**Deferred to #216 (split out).** A future-`end_date` run still emits Market Data
`DATA GAP` warnings and yellow Excel coverage highlighting, which are computed
against `model.end_date` on a path independent of the End-Date shortfall. Cleaning
those up (an open-run coverage horizon that stops at the data edge) is tracked in
#216 and is OUT of scope here. This issue delivers correct booking and an honest,
undecorated End Date for future runs; the interim state is that a future run books
right but still logs those warnings / highlights until #216 lands.

## Scope

**In scope**

- A resolved `Model.open_run` flag (`end_date >= today`) - the request-provenance
  discriminator for "the terminal period is the current open one" (see Design for
  why this cannot be derived from price data). Set in config resolution against the
  reference `today` that is already threaded through the pipeline, finalized after
  any `--set end_date=` override, and **protected from direct override** (reject
  `--set open_run=...`).
- `simulation.py` `next_close` execution-price sampling: when `open_run`, mark the
  terminal open period to the signal-close price instead of clipping it. Uniform
  across all trading frequencies (`ME`, `W-*`, `D`, `B`).
- The end-shortfall / reporting behavior for `open_run`: suppress ONLY the
  not-yet-reached-future window component of the end-shortfall (a genuine execution
  clip still flags); report the honest effective end.
- `analytics.py` Trades: compute terminal-period partialness against the live/
  as-of edge for `open_run` (the existing `model.end_date < live_index[-1]` test
  is wrong for a future `end_date`).
- Tests, `docs/layers/simulation.md` step 3a, and a `docs/DECISIONS.md` addendum.

**Out of scope**

- `signal_close` mark-to-market behavior, which already books the open period -
  unchanged. (It does share the `open_run` reporting gate and the analytics
  partialness change, which must preserve its current output; see Design.)
- The execution basis for prior (completed) periods - the entry price of earlier
  rotations stays strict next-close.
- Genuine trailing-gap flagging for historical runs - preserved, not weakened.
- **Future-run coverage diagnostics** - the `DATA GAP` warnings and yellow Excel
  highlighting for a future `end_date` are deferred to #216 (Market Data coverage
  horizon). Not touched here.
- The `blank end_date -> today` default itself - kept as-is; `open_run` is derived
  from the resolved date, it does not change the default.

## Design

### Current mechanism (the defect)

In `SimulationLayer.run()` (`simulation.py:166-181`), the `next_close` branch
samples each period boundary's execution price one genuine session *after* the
period anchor (`_execution_price_for_boundary`, `simulation.py:631`). For the
current open period the anchor is the last signal session and no session follows,
so the sample is `NaN`, `_clip_unexecutable_tail` (`simulation.py:708`) drops the
period, and both shortfall paths (`execution_clipped` OR at `simulation.py:216`,
and the month comparison in `_window_shortfalls`, `simulation.py:552`) flag it.

### Why "open period" cannot be derived from the price data (review arc, finding 1)

Three review rounds established that no property of the fetched price data
separates a healthy live edge from a completed historical period where every
series simply ended. Two runs with byte-for-byte identical data:

- Live, open-ended: data through 2026-05-29, `end_date` defaults to today,
  nothing after.
- Historical: `end_date == 2026-05-31` (past), every ticker genuinely ends
  2026-05-29, nothing after.

Both have the same prices, the same `availability`, and the same
`terminal_observations` (all `None`, since `None` only means "no observation
after `end_date`", carrying no wall-clock provenance - `contracts.py:312-313`,
`347-349`). Any data-derived gate (including the `terminal_observations`
aggregation in draft v3) marks both or clips both. The only thing that differs is
whether the request reached the present. So the discriminator must be **request
provenance**, not data inference. This also drops the `terminal_observations`
gate entirely, mooting review #3's findings 3 (non-execution tickers in the
aggregation) and 5 (empty-dict fail-closed).

### The discriminator: `Model.open_run = (resolved end_date >= today)`

At config resolution the Model Store knows both the resolved `end_date` (blank
already defaulted to today via `_parse_date`, `model_store.py:1077-1099`) and its
injectable reference `today` (`self._today`, `model_store.py:168`). Define:

```
open_run = model.end_date >= today
```

- **Blank** `end_date` -> today -> `today >= today` -> `open_run = True`.
- **Explicit future** `end_date` (e.g. `2026-12-31`) -> `> today` ->
  `open_run = True`.
- **Explicit past** `end_date` -> `< today` -> `open_run = False` (historical
  backtest; clip the unexecutable tail as today).

This is deterministic (a captured reference `today`, injectable in tests), needs
no wall-clock in the Simulation layer, and matches the true semantics: an
`open_run` is exactly a run whose terminal period is still open. It also resolves
review #3's counterexample - the historical all-exhausted run is
`end_date < today -> open_run False -> clips`, while the live run is `True`; same
data, correctly different answers, because the difference is provenance.

`open_run` is a *resolved/derived* Model field (like `end_date` itself once the
blank default is applied), not an INI field. The reference `today` is already
captured once in the Orchestrator and threaded into `ModelStore` and spawned
workers (`orchestrator.py:124-138`, 161-187), so no second wall-clock read is
needed. `open_run` is finalized against that same `today`, after any `--set
end_date=` override, so it always reflects the final requested `end_date` (see
Implementation for the single-finalizer requirement), and it is protected from
direct `--set open_run=` override.

### The fix - mark the terminal open period to the signal-close price

In `_compute_execution_period_prices`, when `model.open_run` holds, substitute the
signal-close period price for a ticker's **final** boundary cell whenever that
ticker's strict sample fails specifically because no session follows the anchor.
`_execution_price_for_boundary` returns `NaN` for three distinct reasons; only the
first is the open edge:

- `execution_pos >= len(native)` (line 646-647) - no session exists after the
  anchor. THIS is the open-edge case.
- `execution_date not in execution_prices.index` or value `NaN` (line 649-651) - a
  session exists but has no execution price. Genuine gap; keep clipping.
- `anchor_pos < 0` (line 641-642) - leading edge; irrelevant to the trailing case.

So: **mark a ticker's final-boundary cell only when `model.open_run` AND its strict
sample failed via `execution_pos >= len(native)`.** Distinguish that branch from
the missing-price branch (see Implementation - a module-level enum/sentinel).
Only the final boundary can hit the no-successor branch (every earlier boundary
has a later session), so the fallback touches at most one bucket per ticker.

**Which price.** Reuse the signal-close period frame
`_compute_period_prices(prices.prices, freq)` - the period's own last daily close
(2026-08-18). The open-period return is that latest close over the prior
boundary's strict next-close entry - a mark-to-market of the open position. The
mark is inside the signal frame (at or before `end_date`); it never reads the
execution tail past the boundary, so the CLAUDE.md execution-tail / look-ahead
rule holds.

**Uniform across ME / W-* / D / B.** The trigger is provenance plus the
no-successor branch, not label geometry, so it selects the terminal bucket for
every frequency. TASSALL ships monthly (`ME`) today; **weekly (`W-*`) models are a
near-term addition**, so W-* parity is a real requirement. `D`/`B` get the same
treatment: at an open edge the terminal daily/business bucket marks to its own
signal-close, and because the prior bucket's strict next-close is that same close,
the terminal daily row books ~0% (internally consistent, harmless).

**Where the gap-clip safety comes from (review #1, finding 3).** The fallback
rewrites ONLY the final boundary's endpoint. A held ticker that genuinely went
dark has no genuine session after the *preceding* boundary, so its prior strict
endpoint is `NaN`, the `pct_change` is `NaN`, `_execution_period_is_valid` fails
for the required set, and the period still clips - even for an `open_run`, and even
though Market Data's general `prices.ffill()` (`market_data.py:259-263`) leaves a
stale (non-`NaN`) signal-close price. Independently, the dead-zone clip (step 3b)
removes an entirely dark traded universe on `availability`. The relaxation cannot
fabricate a return from a stale ffill because it never touches the prior endpoint.

### Reporting / shortfall behavior for `open_run`

The end-shortfall today combines two independent inputs
(`simulation.py:213-216`): the calendar-**window** comparison (`_window_shortfalls`,
effective end vs requested end) and **`execution_clipped`** (a real trailing clip).
Only the window component may be relaxed for an `open_run`; a genuine execution
clip must still flag (review #4, finding 3 - otherwise the dark-tail case in test 5
would be silently hidden). So the result flag becomes, conceptually:

```
end_shortfall = execution_clipped or (window_end_shortfall and not model.open_run)
```

- Blank `open_run`, terminal period booked, nothing clipped: `execution_clipped`
  False, window gap False (effective end is the requested month) -> `end_shortfall`
  False.
- Future `open_run` (`end_date == 2026-12-31`, data through August): window gap
  True (Aug < Dec) but `open_run` True -> that component is suppressed;
  `execution_clipped` False -> `end_shortfall` False. The not-yet-reached future
  is not a deficiency.
- `open_run` with a genuine dark-tail clip: `execution_clipped` True ->
  `end_shortfall` True even though `open_run`. The real gap still flags.
- Historical (`open_run` False): unchanged.

**End Date string (review #4, finding 7 - pinned, not deferred).**
`format_effective_window` (`excel.py:833`) is the single source for the displayed
dates (it feeds the per-run workbook and `_build_summary_record` ->
stdout/batch). Pin:

- If `result.end_shortfall` is True (genuine clip, including under `open_run`):
  decorate the effective end with `*`, exactly as today.
- Else if `model.open_run`: show `min(model.end_date, effective_end)` undecorated.
  This gives `signal_close` parity for a blank run (`model.end_date` = today is <=
  the effective month-end, so it shows today, matching current `signal_close`
  output) and honesty for a future run (effective data edge is < the far-future
  request, so it shows the data edge, e.g. `2026-08-31`).
- Else (historical, fully covered): show `model.end_date` undecorated, as today.

The start-side flag and its decoration are unaffected in all cases.

### Downstream: #112 Trades tab (needs an Analytics change - review #4, finding 4)

`_compute_trades_report` (`analytics.py:337`) builds off `result.period_returns.index`.
Once the terminal period books, `live_index` extends to it and the open-episode
guard (`analytics.py:350`) fires. But the existing partialness test is
`is_partial = model.end_date < live_index[-1].date()` (`analytics.py:351`), which
is **False for a future `end_date`** (`2026-12-31 < 2026-08-31` is False), so the
row would come out `is_partial=False`, `as_of=None` - wrong. Partialness must key
off the live/as-of edge, not the requested end.

`is_partial` and `open_run` are DIFFERENT concepts (review #5, finding 1). The
existing predicate is period-relative: a historical intra-period end (e.g.
`end_date == 2021-05-14` against the `2021-05-31` ME label) is partial with
`as_of == 2021-05-14`, even though its `open_run` is `False`. Replacing it with
`model.open_run` would regress that (`test_partial_uses_model_end_date_not_last_daily_close`)
and would also diverge at an exact-boundary today. So **keep the period-relative
predicate and add a narrowly-additive, mode-aware disjunct** only for the
next_close mark-to-market open period:

```
period_partial = model.end_date < live_index[-1].date()          # existing, both modes
open_partial = (
    model.open_run
    and model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE
    and result.price_data.prices.index[-1].date() <= live_index[-1].date()
)
is_partial = period_partial or open_partial
# as_of unchanged: prices.index[-1].date() if is_partial else None
```

The three-part `open_partial` guard is what makes it correct and non-regressive:

- `trade_execution == next_close` - `signal_close` keeps EXACTLY its current
  period-relative behavior, including exact-boundary-today = non-partial (a
  `signal_close` month-end period is fully realized). No `signal_close` regression.
- the data-edge check `prices.index[-1] <= live_index[-1]` - distinguishes the
  marked open period (last signal session lies within the terminal period) from a
  terminal period left by a dark-tail CLIP under `open_run` (the last signal
  session is AFTER the clipped strict period's label, so `open_partial` is False
  and that fully-realized period is correctly non-partial).
- `open_run` - future/blank next_close mark-to-market cases become partial.

Case check: historical intra-period signal_close (2021-05-14) -> `period_partial`
True (preserved); future next_close (2026-12-31, data edge Aug, label Aug) ->
`period_partial` False, `open_partial` True (fixes finding 4); exact-boundary-today
next_close (today == the ME label, data edge == label) -> `open_partial` True
(next-close not yet executed -> partial); exact-boundary-today signal_close ->
both False (non-partial); dark-tail-clipped open_run next_close (terminal = a
strict earlier period) -> both False (non-partial). Regression-test the 2021-05-14
signal_close case and both exact-boundary-today modes.

### DECISIONS.md

Add a newest-first dated addendum: `next_close` now books the terminal open period
(marked-to-market) for `open_run` runs (`end_date >= today`, i.e. open-ended or
future), instead of clipping it; historical runs still clip their unexecutable
tail. Record why the discriminator is request provenance (`open_run`) rather than
a data-derived live-edge test (the price data cannot distinguish a live edge from
simultaneous historical exhaustion). Do not edit prior entries.

## Implementation

1. **`contracts.py`** - add `open_run: bool = False` to `Model` (resolved/derived
   field; documented as "the requested window reaches the present/future -
   `end_date >= today`"). All dataclasses stay in `contracts.py`.
2. **Single finalizer for `open_run` (review #4, finding 2).** Compute it from the
   FINAL resolved `end_date` (after the blank->today default AND any `--set
   end_date=` override) against the one reference `today` already threaded through
   the pipeline (`orchestrator.py:124-138`, 161-187; do not call `date.today()`
   again). Add one shared helper (e.g. `_finalize_open_run(model, today) ->
   model'`) that sets `open_run = model.end_date >= today`, and apply it at initial
   load AND on the model returned by EVERY `_apply_overrides` return path -
   there are three (`orchestrator.py:1254-1257`, 1280-1287, 1289-1297), all wrapped
   by `_validate_trade_execution_override`, so composing the finalizer there covers
   all branches. Computing only at load, or ad hoc in one branch, would desync.
3. **Protect `open_run` from override (review #4, finding 2).** `_partition_overrides`
   (`orchestrator.py:1166-1183`) currently treats every dataclass field, including
   `open_run`, as an overridable flat field, so `--set open_run=false` would defeat
   the invariant. Exclude `open_run` (a derived field) from the accepted flat set
   and raise a clear error if it appears in `--set`. Add a test.
4. **`simulation.py` `_compute_execution_period_prices` (`:655`)** - compute the
   signal-close period frame once (reuse it, the `boundaries` index already comes
   from it). Sample every boundary strictly; when `model.open_run`, for the final
   boundary, substitute a ticker's signal-close value where its strict sample
   failed via the "no successor session" branch. Distinguish that branch from the
   missing-price branch with a module-level enum/sentinel returned by
   `_execution_price_for_boundary` (or a sibling) - NOT a private dataclass
   (contracts.py owns dataclasses). Do not use any label-geometry or
   `terminal_observations` test.
5. **End-shortfall (review #4, finding 3)** - in the Simulation `end_shortfall`
   computation (`simulation.py:213-216`), suppress ONLY the window component for an
   `open_run`: `end_shortfall = execution_clipped or (window_end_shortfall and not
   model.open_run)`. Do NOT unconditionally zero it - a genuine `execution_clipped`
   must still flag. Leave the start-shortfall path unchanged.
6. **End Date string (review #4, finding 7)** - in `format_effective_window`
   (`excel.py:833`): if `end_shortfall` decorate the effective end as today; else if
   `open_run` show `min(model.end_date, effective_end)` undecorated; else show
   `model.end_date` undecorated. This is the single source feeding the per-run
   workbook and `_build_summary_record` (`orchestrator.py:1300-1342`), so stdout and
   batch inherit it.
7. **`analytics.py` Trades partialness (review #4 finding 4; corrected review #5
   finding 1)** - in `_compute_trades_report` (`analytics.py:350-356`), KEEP the
   period-relative `period_partial = model.end_date < live_index[-1].date()` and
   OR-in the mode-aware disjunct `open_partial = model.open_run and
   model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE and
   result.price_data.prices.index[-1].date() <= live_index[-1].date()`. Leave
   `as_of` as `prices.index[-1].date() if is_partial else None`. Do NOT replace the
   predicate with `model.open_run` (that regresses `signal_close`). Import
   `TRADE_EXECUTION_NEXT_CLOSE` from `tassall.contracts`.
8. Confirm no change is needed in `_clip_unexecutable_tail`,
   `_execution_period_is_valid`, or the dead-zone clip - they resolve once the open
   cell is non-`NaN`. Keep any added helper module-level and testable.
9. Update `docs/layers/simulation.md` step 3a and add the `docs/DECISIONS.md`
   addendum on close.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Simulation cases use an injectable
reference `today` so `open_run` is deterministic.

1. **Open-ended run books the terminal period.** `next_close`, monthly, blank
   `end_date` (defaults to the injected today), signal data ending mid-month.
   Assert the terminal `period_returns` row is the current-month boundary,
   `end_shortfall is False`, no asterisk, and the return equals the mark-to-market
   value (latest close over the prior boundary's strict next-close entry).
2. **Future `end_date` books the data edge, no asterisk.** `next_close`,
   `end_date` set months in the future, data through a mid-run edge. Assert the
   run books through the data-edge period, `end_shortfall is False`, and the
   reported End Date is the effective data-edge date (undecorated), NOT the far-
   future request. This is the user's "run a script all year" case.
3. **Historical run still clips (open_run False).** `next_close`, explicit past
   `end_date`, held ticker genuinely exhausted through the final requested period
   with a valid prior strict endpoint (the review #2/#3 counterexample: asset
   through 2026-05-29, `end_date == 2026-05-31`, in the past relative to the
   injected today). Assert the final period is CLIPPED and `end_shortfall is True`
   - `open_run` is `False`, so no mark-to-market, even though the strict sample
   failed via `execution_pos >= len(native)`. Include an all-tickers-exhausted
   variant (every series ends 2026-05-29) to lock finding 1 - it must still clip.
4. **`--set end_date=` override updates `open_run`.** Two runs of the same model:
   `--set end_date=<past>` clips (historical); `--set end_date=<future>` books the
   open period. Proves `open_run` reflects the override, not a stale blank-time
   value.
5. **Dark held ticker in an open_run still clips (real ffill shape, finding 3).**
   `open_run` True, but a held ticker went dark before the terminal boundary, built
   through the production `PriceData` shape (ffilled, stale - NOT an injected
   `NaN`). Assert it clips and `end_shortfall is True` because the ticker's *prior*
   boundary strict endpoint is `NaN`; proves the safety rests on the prior
   endpoint, not the final mark.
6. **Parity vs signal_close on the open period.** Same model/data under
   `signal_close` and `next_close` with `open_run` True: both include the terminal
   period and report the same (undecorated) effective window; the open-period
   return may differ by entry basis.
7. **D/B terminal period books uniformly (open_run True).** A `D`/`B` `next_close`
   `open_run`: terminal bucket retained, `end_shortfall is False`, terminal row
   ~0%.
8. **W-* open_run books the terminal week; W-* historical exhaustion clips.** The
   weekly analogues of 1 and 3, since weekly models are imminent.
9. **#112 Trades partialness - additive, mode-aware rule (findings 4 + 1)**
   (`tests/analytics/test_analytics.py`): with the terminal period booked, the
   final `next_close` trade is `is_open`, `is_partial`, `as_of` = last signal
   session for BOTH a blank-today request AND a future `end_date`. Regression the
   preserved cases: (a) the existing historical intra-period `signal_close` case
   (`end_date` mid-period, e.g. 2021-05-14) stays `is_partial=True`,
   `as_of=2021-05-14` unchanged; (b) exact-boundary-today `signal_close` (today ==
   the ME label) is non-partial; (c) exact-boundary-today `next_close` is partial;
   (d) a dark-tail-clipped `open_run` `next_close` whose terminal booked period is
   an earlier strict period is non-partial (`is_partial` False, `as_of` None). Set
   `open_run` and `trade_execution` explicitly in these focused Analytics fixtures
   (do not rely on `Model` defaults) so each conjunct of the rule is exercised
   (review #6 finding 4).
10. **`open_run` override protection (finding 2)** (orchestrator override tests):
    `--set open_run=false` (or `=true`) is rejected with a clear error, and does not
    silently pass through.
11. **Presentation / summary reporting (finding 6)** (`tests/presentation/test_excel.py`,
    plus the `_build_summary_record` coverage): `format_effective_window` /
    summary-record output for (a) a healthy future `open_run` -> undecorated
    effective edge, no `*`; (b) a genuine `open_run` execution clip -> effective end
    decorated with `*`; (c) a blank `open_run` -> `signal_close`-parity date; (d)
    historical and start-side behavior unchanged.
12. **Model Store / resolution** (`tests/model_store/test_model_store.py` and/or
    the orchestrator override test): `open_run` is `True` for blank and future
    `end_date`, `False` for past, computed against the injected reference `today`
    and after `--set end_date=` override resolution (the finalizer runs on every
    override branch).
13. **Integration** (`tests/test_integration.py`): extend the next_close
    `effective_end` / `end_shortfall` coverage with an open_run case (booked, no
    asterisk) and a historical case (clipped, flagged).

Acceptance:
- `tassall TDM-Next-Close` (open-ended) reports the current month as its End Date
  with no asterisk and shows the open month in the summary / Excel results.
- `tassall TDM-Next-Close --set "end_date=2026-12-31"` books through the actual
  data edge, no End-Date asterisk, End Date = data edge. (Coverage-gap warnings /
  yellow highlighting for the not-yet-reached span remain until #216 - documented
  interim state, not asserted against here.)
- A blank `open_run` reports the `min(end_date, effective_end)` date, matching
  `signal_close` (e.g. today), and a future `open_run` reports the effective edge.
- `tassall TDM-Next-Close --set "end_date=<past completed month>"` is unchanged
  (historical: clips an unexecutable tail, decorates as today).
- The open-period number is validated against PortfolioVisualizer's open-trade
  asset performance for the reference TDM model; minor divergence from PV's exact
  cumulative figure is acceptable (prior-trade entry basis differs).
- Full suite green; CI gate set clean.

## Constraints

- **Contract change (deliberate).** Adding `Model.open_run` is an intentional
  contract addition in `contracts.py` (all dataclasses live there); it is a
  resolved/derived field, not an INI field, and does not alter `PriceData` or
  `BacktestResult` shapes. Note it in the field docstring.
- **Layer boundaries.** The mark lives in Simulation; `open_run` is resolved in
  Model Store / Orchestrator (request provenance), NOT recomputed from wall-clock
  in Simulation. Resampling stays owned by the Indicator layer; the fix does not
  touch Allocation `shift(1)` or warmup truncation.
- **Execution-tail rule (CLAUDE.md).** `prices` stays bounded by `end_date`; the
  mark reads the signal frame only, never the execution tail past the boundary.
- **NaN-reason plumbing:** a module-level enum/sentinel in `simulation.py`, not a
  private dataclass (review #2 finding 5).
- **xenon complexity gate:** max-absolute B, cyclomatic complexity <= 10.
  `_compute_execution_period_prices` is currently rank B (CC 6); recheck it and
  `_execution_price_for_boundary` after the changes and extract a module-level
  helper if either tips over.
- **No em-dashes** in prose/logs/comments (plain hyphens).
- Registry keys and the shortfall frequency-granularity convention are unchanged.

## Docs

- `docs/layers/simulation.md` - step 3a: `next_close` books the terminal open
  period (marked to the signal-close price) for `open_run` runs, gated on
  `model.open_run` plus the no-successor sample branch; historical runs still clip
  and set `end_shortfall`. Note the `open_run` reporting suppression.
- `docs/layers/analytics.md` - update the Trades partialness predicate to the
  additive period-relative-OR-open-next_close rule (it currently documents the
  period-relative `model.end_date < live_index[-1]` form).
- `docs/DECISIONS.md` - newest-first dated addendum (see Design); do not edit
  prior entries.
- Guardrail refresh at close per `/close-issue`.

## Files

- `src/tassall/contracts.py` - `Model.open_run` field.
- `src/tassall/model_store/model_store.py` - resolve `open_run` from
  `end_date >= today`.
- `src/tassall/orchestrator.py` - single `open_run` finalizer applied on every
  `_apply_overrides` return path; exclude `open_run` from overridable fields.
- `src/tassall/simulation/simulation.py` - `open_run`-gated final-boundary
  fallback; NaN-reason enum/sentinel; window-only end-shortfall suppression.
- `src/tassall/analytics/analytics.py` - Trades partialness: period-relative OR
  the mode-aware open-next_close disjunct.
- `src/tassall/presentation/excel.py` - `format_effective_window` End Date rule.
- `docs/layers/simulation.md`, `docs/layers/analytics.md`, `docs/DECISIONS.md`.
- `tests/simulation/test_simulation.py` - cases 1-8.
- `tests/analytics/test_analytics.py` - case 9.
- `tests/presentation/test_excel.py` - case 11.
- `tests/model_store/test_model_store.py` and/or orchestrator override tests -
  cases 10, 12.
- `tests/test_integration.py` - case 13.

## Deferred

- **#216** - the open-run coverage horizon (stop `DATA GAP` warnings / yellow Excel
  highlighting at the data edge for future `end_date` runs). Split out of this
  review; depends on `Model.open_run` from this issue.
- Any change to the entry-price basis of completed `next_close` periods (stays
  strict next-close).
- Any `signal_close` mark-to-market change beyond the shared `open_run` reporting
  and Trades-partialness gates (which preserve its current output).
- Reconciling TASSALL's cumulative balance to PV's exact figure (entry-basis
  differences are expected).
