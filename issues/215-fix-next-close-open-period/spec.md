# Book the current open period for next_close runs (#215)

**Type:** fix - `next_close` runs whose window reaches the present drop the current, still-open period and flag a spurious end-shortfall asterisk; book that period marked-to-market instead.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `src/tassall/simulation/simulation.py`, `src/tassall/presentation/excel.py`, `docs/layers/simulation.md`, `docs/DECISIONS.md`, and tests (full list in the Files section).
**Branch:** fix/next-close-open-period  (this PR closes #215)
**Status:** draft v4 (review #3 folded); awaiting re-review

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
  `--set "end_date=2026-12-31"`): the run should silently use whatever data
  actually exists, book through the live data edge, and not flag the not-yet-
  reached future as a shortfall.

A genuinely historical run (`end_date` in the past) is a backtest and keeps
today's behavior: its unexecutable trailing tail clips and flags.

## Scope

**In scope**

- A resolved `Model.open_run` flag (`end_date >= today`) - the request-provenance
  discriminator for "the terminal period is the current open one" (see Design for
  why this cannot be derived from price data). Set in the Model Store / config
  resolution, consistent with the same reference `today`, reflecting any
  `--set end_date=` override.
- `simulation.py` `next_close` execution-price sampling: when `open_run`, mark the
  terminal open period to the signal-close price instead of clipping it. Uniform
  across all trading frequencies (`ME`, `W-*`, `D`, `B`).
- The reporting/shortfall behavior for `open_run`: no end-shortfall (no asterisk)
  even when the effective end (data edge) is earlier than a future requested
  `end_date`; report the honest effective end.
- Tests, `docs/layers/simulation.md` step 3a, and a `docs/DECISIONS.md` addendum.

**Out of scope**

- `signal_close`, which already books the open period - unchanged.
- The execution basis for prior (completed) periods - the entry price of earlier
  rotations stays strict next-close.
- Genuine trailing-gap flagging for historical runs - preserved, not weakened.
- The #112 Trades / current-signal analytics code - it derives from
  `period_returns` and already handles the open/partial case; verify only.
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
blank default is applied), not an INI field. It is finalized against the same
reference `today` used for the blank default, and after any `--set end_date=`
override, so it always reflects the final requested `end_date` (see Implementation
for the single-comparison-point requirement).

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

Once the terminal period books, the open-ended case resolves on its own: for a
blank `end_date` the effective end is in the requested month, so `_window_shortfalls`
(ME) sees no month gap and `execution_clipped` is `False` -> no asterisk.

The **future-`end_date`** case needs one more step. With `end_date == 2026-12-31`
and data through August, the effective end (the August bucket) is months short of
the requested December, so `_window_shortfalls` would flag an end shortfall and
decorate the date. That is wrong for a live/forward run: the not-yet-reached
future is not a coverage deficiency. Therefore, **when `open_run`, suppress the
end-shortfall and report the honest effective end date (the last booked period)
undecorated** - "display what data actually exists," per the user's expectation.
The start-shortfall path is unaffected. Concretely, gate the end-shortfall
determination (in `_window_shortfalls` / the Simulation result, and
`format_effective_window`, `excel.py:833`) on `open_run`:

- `open_run` True: `end_shortfall = False`; End Date = effective end (data edge),
  e.g. `2026-08-31`, no asterisk. (For a blank run this is the current month, as
  expected; for a future `end_date` it is the data edge, not the far-future
  request.)
- `open_run` False (historical): unchanged - a genuine trailing gap clips and the
  End Date is decorated exactly as today.

### Downstream: #112 Trades tab (verify-only)

`_compute_trades_report` (`analytics.py:337`) builds off `result.period_returns.index`.
Once the terminal period books, `live_index` extends to it and the existing
open/partial logic (`analytics.py:350-356`) fires: `is_open=True`,
`is_partial = model.end_date < live_index[-1].date()` (True for a future
`end_date`; note the current-month blank case also yields a partial-flag consistent
with `signal_close`), `as_of = prices.index[-1]`. No analytics/presentation code
change beyond the reporting gate above; add a test that the row appears for
`next_close`.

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
2. **Single comparison point for `open_run`.** It must be computed from the FINAL
   resolved `end_date` (after the blank->today default AND any `--set end_date=`
   override) against one reference `today`. Recommended: thread the Model Store's
   reference `today` and finalize `open_run` after override resolution in the
   Orchestrator's model-resolution path (`orchestrator.py`, where `--set`
   overrides are applied via `dataclasses.replace`), so a `--set end_date=` cannot
   leave it stale. A blank-only computation in `model_store` would desync on
   override - do not stop there. Confirm the reference `today` is the same value
   used for the blank default (inject it, do not call `date.today()` twice).
3. **`simulation.py` `_compute_execution_period_prices` (`:655`)** - compute the
   signal-close period frame once (reuse it, the `boundaries` index already comes
   from it). Sample every boundary strictly; when `model.open_run`, for the final
   boundary, substitute a ticker's signal-close value where its strict sample
   failed via the "no successor session" branch. Distinguish that branch from the
   missing-price branch with a module-level enum/sentinel returned by
   `_execution_price_for_boundary` (or a sibling) - NOT a private dataclass
   (contracts.py owns dataclasses). Do not use any label-geometry or
   `terminal_observations` test.
4. **Shortfall/reporting gate** - suppress the end-shortfall when `model.open_run`
   (in the Simulation `end_shortfall` computation / `_window_shortfalls` usage),
   and make `format_effective_window` report the effective end undecorated for
   `open_run`. Leave the start-shortfall path and the historical path unchanged.
5. Confirm no change is needed in `_clip_unexecutable_tail`,
   `_execution_period_is_valid`, or the dead-zone clip - they resolve once the open
   cell is non-`NaN`. Keep any added helper module-level and testable.
6. Update `docs/layers/simulation.md` step 3a and add the `docs/DECISIONS.md`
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
9. **#112 Trades open row for next_close** (`tests/analytics/test_analytics.py`):
   with the terminal period booked, the final trade is `is_open`, `is_partial`,
   `as_of` = last signal session.
10. **Model Store / resolution** (`tests/model_store/test_model_store.py` and/or
    the orchestrator override test): `open_run` is `True` for blank and future
    `end_date`, `False` for past, computed against the injected reference `today`
    and after `--set` override resolution.
11. **Integration** (`tests/test_integration.py`): extend the next_close
    `effective_end` / `end_shortfall` coverage with an open_run case (booked, no
    asterisk) and a historical case (clipped, flagged).

Acceptance:
- `tassall TDM-Next-Close` (open-ended) reports the current month as its End Date
  with no asterisk and shows the open month in the summary / Excel results.
- `tassall TDM-Next-Close --set "end_date=2026-12-31"` books through the actual
  data edge, no asterisk, End Date = data edge.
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
- `docs/DECISIONS.md` - newest-first dated addendum (see Design); do not edit
  prior entries.
- Guardrail refresh at close per `/close-issue`.

## Files

- `src/tassall/contracts.py` - `Model.open_run` field.
- `src/tassall/model_store/model_store.py` - resolve `open_run` from
  `end_date >= today`.
- `src/tassall/orchestrator.py` - finalize `open_run` after `--set` override
  resolution (single comparison point).
- `src/tassall/simulation/simulation.py` - `open_run`-gated final-boundary
  fallback; NaN-reason enum/sentinel; `open_run`-gated end-shortfall.
- `src/tassall/presentation/excel.py` - `format_effective_window` reports the
  effective end undecorated for `open_run`.
- `docs/layers/simulation.md`, `docs/DECISIONS.md`.
- `tests/simulation/test_simulation.py` - cases 1-8.
- `tests/analytics/test_analytics.py` - case 9.
- `tests/model_store/test_model_store.py` (and/or orchestrator override test) -
  case 10.
- `tests/test_integration.py` - case 11.

## Deferred

- Any change to the entry-price basis of completed `next_close` periods (stays
  strict next-close).
- Any `signal_close` change beyond the shared `open_run` reporting gate.
- Reconciling TASSALL's cumulative balance to PV's exact figure (entry-basis
  differences are expected).

## Open questions

- Exact End Date string for a blank `open_run` run: the effective-end period label
  (e.g. `2026-08-31`) vs the requested `today` date. Recommendation: the effective
  end (last booked period), undecorated, for consistency with the future-date case;
  confirm this reads sensibly next to `signal_close` output during implementation
  and adjust if it diverges surprisingly.
