# Calendar-aware month-bucket anchoring for monthly-unit LBP (#203)

**Type:** fix - interior months whose BME anchor is a non-trading day emit the
previous month's LBP score
**Files:** `src/tassall/indicators/lbp.py`, `tests/indicators/test_lbp.py`,
`docs/layers/indicators.md`, `docs/DECISIONS.md`
**Prerequisite:** #202 (terminal-bucket relabel) - landed; this supersedes its
mechanism
**Branch:** fix/interior-month-lbp-anchor  (this PR closes #203)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The D/M/ME (daily-source, monthly-unit, monthly-or-coarser trading) branch of
`_compute_period_perf` resamples prices with `resample("BME").last()` and
reindexes the resulting monthly returns back onto the daily index with ffill.
`BME` understands Mon-Fri, not the NYSE calendar, so any month whose BME anchor
is a non-trading day (weekday exchange holiday, or a weekend month-end whose
preceding weekday is a holiday) gets a label that does not exist in the daily
index. The ffill cannot place it, the month's last trading day inherits the
previous month's value, and the caller's `resample(trading_frequency).last()`
emits a score that is silently one month stale.

Confirmed decision-level impact (#230 PV parity run, 2026-08-24): model
`PV-Super-Six-ETF-DLBP-MTF` diverged from PV in exactly 2 of 343 months -
2010-06 (signal 2010-05-31, Memorial Day) and 2013-04 (signal 2013-03-31,
Easter Sunday with Good Friday 03-29) - both reproduced exactly as this bug,
costing 13.7% of final balance. PV computed the correct windows; Tassall did
not. This is the only known blocker to to-the-cent PV parity on that model.

The fix: anchor every month bucket's value to the last in-bucket **trading
calendar** date instead of the BME weekday, so every month's value lands on a
date that exists in the index. This generalizes and **replaces** #202's
terminal-only relabel.

## Scope

- In: the D/M/ME branch of `_compute_period_perf` (`lbp.py` ~302-333); its
  tests; indicator-layer docs; a DECISIONS addendum; identification of `verify:`
  baselines invalidated by the corrected history.
- Out: the sub-monthly path (`D/M/W`, `length * 21` approximation - untouched);
  the ME-source early return (`lbp.py:264-265` - untouched, unaffected by
  construction); presentation; #222 (weekly lookback unit).

## Design

**Current code** (`lbp.py:321-333`): `monthly_prices = prices.resample("BME").last()`
-> `pct_change(length)` -> rename the terminal anchor to `prices.index[-1]` iff
`anchor > last_date and same_month` (#202) -> `reindex(prices.index, ffill)`.

**New code** - replace the terminal-relabel block with a whole-index relabel:

1. Let `cal = prices.index if trading_calendar is None else trading_calendar`
   (same fallback the D branch uses at `lbp.py:338`).
2. Build the per-bucket anchor map: for each BME bucket, the last date in
   `cal ∩ prices.index` falling inside that bucket. (Mechanically: resample a
   self-indexed Series of those dates with `"BME"` and take `.last()`; the
   intersection guards the contaminated-fallback case where `cal` and
   `prices.index` can disagree.)
3. Relabel `monthly_perf`'s index through that map. Buckets with no in-bucket
   calendar date map to NaT and are dropped.
4. `reindex(prices.index, method="ffill")` as today.

Properties, each of which the tests below pin:

- **Ordinary months and weekend month-ends are bit-identical to today.** There
  the BME anchor IS the last in-bucket trading day: prior to the reindex the
  relabel only moves labels, never values, and for those buckets the ffill
  placement is unchanged.
- **Holiday-anchor months are fixed.** The May-2010 bucket's value relabels
  from 05-31 (absent) to 05-28 (present); the ffill places it; the caller's
  final resample reads May's own value.
- **#202's terminal behavior is subsumed.** The terminal bucket's last
  in-bucket calendar date is the last trading date of the partial month, so the
  in-flight score lands exactly as #202 arranged. The `anchor > last_date and
  same_month` guard block is deleted, not kept alongside.
- **The foreign-row hazard is closed, not reopened.** The long comment at
  `lbp.py:314-320` documents outer-join indices carrying foreign (non-calendar)
  month-end rows that pandas assigns to the NEXT BME bucket. Today that
  spurious bucket's label dies silently in the reindex. A naive
  last-*observation* relabel would instead land it on the foreign row and
  poison the month; the last-*calendar-date* relabel gives that bucket no label
  (no calendar date falls in it) and drops it - same net behavior as today.
- **`trading_calendar=None` degrades gracefully** to last-observation
  relabeling via the `cal = prices.index` fallback, which still strictly
  dominates the status quo (labels always exist in the index).

The block comment at `lbp.py:281-320` must be rewritten to describe the new
anchoring (keep the WHY-BME history short; the "guaranteed to exist" claim it
corrects is gone). `docs/DECISIONS.md` gets an addendum superseding the #202
entry's terminal-only mechanism narratively (do not edit the old entry).

**Not metric-neutral.** Corrected interior months change historical scores ->
possession/asset decisions -> realized returns. `verify:` baselines for
daily-source models with monthly-unit windows are expected to change; that is
the point of the fix. ME-source models must not change.

## Implementation

Single tier. Suggested order: rewrite the D/M/ME branch + comment; adapt/extend
tests; run the affected-months enumeration and the full verification pass
(below); docs.

## Tests

Unit (in `tests/indicators/test_lbp.py`, synthetic calendars):

1. **Weekday-holiday month-end (generative case 1):** daily index missing a
   Monday 05/31 (Memorial-Day shape). M-unit score dated at May's month-end
   equals May's own N-month return, not April's. Assert against hand-computed
   values, not just "changed".
2. **Holiday-before-weekend month-end (generative case 2):** Good-Friday shape
   (index ends 03/28 Thu... use the 2013 shape: 03/31 Sunday, 03/29 Friday
   absent). Same assertion.
3. **Bit-identity regression:** ordinary month-end and weekend month-end
   (Sat/Sun 10/31 shape) produce byte-identical output to the pre-change
   expected values already asserted by existing tests - the existing D/M/ME
   tests must pass unmodified.
4. **Foreign-row spurious bucket:** outer-join index containing a weekend
   month-end foreign row after the month's last trading day, with a clean
   `trading_calendar` passed: the month's score is computed from the trading
   row, the spurious next-bucket value is dropped, nothing lands on the foreign
   date.
5. **Terminal in-flight month:** #202's existing tests pass unmodified (the
   relabel replacement preserves terminal behavior).
6. **`trading_calendar=None` fallback:** holiday-anchor month still fixed via
   last-observation relabel.
7. **ME-source pin:** `source_frequency="ME"` path output is unchanged (early
   return; assert equality with plain `pct_change`).

Acceptance (manual, recorded in the PR / hand-off):

8. **Affected-month enumeration:** script the list of months in 1998-2026 whose
   BME anchor is absent from the NYSE trading calendar; record it and the
   per-model realized-metric before/after diff for models carrying monthly-unit
   windows on daily sources.
9. **PV parity golden:** re-run `PV-Super-Six-ETF-DLBP-MTF` and reconcile
   against the 2026-08-24 PV export (`Model_Backtest_20260825020642.xlsx`,
   method as in the #203 issue comment / #230): expect 343/343 months holding
   the same asset and balances matching to the cent.
10. **Verify sweep:** `--verify` across all baselined models. Expected: all
    ME-source (pv-source.ini) models pass untouched; daily-source models with
    M-unit windows may fail and get their baselines regenerated deliberately,
    with the before/after diff recorded (private-config baselines are
    regenerated by Matt).

## Constraints

- xenon gate: max-absolute B, cyclomatic complexity <= 10. The replacement
  removes the terminal-guard branch; the M-branch must not grow in complexity.
- No layer-boundary changes: the fix stays inside the Indicator layer;
  `trading_calendar` is already threaded in (`lbp.py:101-108`).
- `_compute_period_perf` must keep returning a frame indexed exactly like its
  input `prices` (the mixed-unit accumulation contract in its docstring).
- Do not touch the D/M/W sub-monthly branch or the ME-source early return.

## Docs

- `docs/layers/indicators.md`: month-bucket anchoring semantics (calendar-aware
  relabel, all buckets).
- `docs/DECISIONS.md`: addendum recording the generalization and narratively
  superseding the #202 terminal-only mechanism.
- The `lbp.py` block comment rewrite (in-code doc).
- At close: refresh the CLAUDE.md guardrail sentence about daily-unit LBP and
  the trading calendar to also cover monthly-unit anchoring.

## Files

- `src/tassall/indicators/lbp.py` (D/M/ME branch + comment)
- `tests/indicators/test_lbp.py`
- `docs/layers/indicators.md`
- `docs/DECISIONS.md`
- (baseline regeneration in private configs is Matt's, outside the PR)

## Deferred

- #222 weekly lookback unit (anchor-coupled `W`) - separate issue, direction
  still provisional.
- Any strict-coverage/fail-fast behavior for contaminated fallback calendars -
  flagged-but-kept remains the desired behavior.
- Extending the trading-calendar guarantee to non-daily models with no safe
  calendar source (#226 deferral) - unchanged here.
