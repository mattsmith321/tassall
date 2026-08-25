# Calendar-aware month-bucket anchoring for monthly-unit LBP (#203)

**Type:** fix - interior months whose BME anchor is a non-trading day emit the
previous month's LBP score
**Files:** `src/tassall/indicators/lbp.py`, `tests/indicators/test_lbp.py`,
`docs/layers/indicators.md`, `docs/DECISIONS.md`
**Prerequisite:** #202 (terminal-bucket relabel) - landed; this supersedes its
mechanism
**Branch:** fix/interior-month-lbp-anchor  (this PR closes #203)
**Status:** draft v2 (review #1 folded; awaiting re-review)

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

**New code** - replace the whole D/M/ME resample construction, mirroring the D
branch (`lbp.py:335-341`): values and labels both come from canonical rows.

1. Let `cal = prices.index if trading_calendar is None else trading_calendar`
   (same fallback the D branch uses at `lbp.py:338`).
2. `clean = prices.reindex(cal.intersection(prices.index))` - bucket values are
   formed from canonical rows only, exactly as the D branch computes on
   calendar-reindexed prices. (Post-#226, `prices` is already
   calendar-filtered whenever a clean calendar is determinable, so this
   reindex is a no-op on clean inputs.)
3. `monthly = clean.resample("BME").last()`; `monthly_perf =
   monthly.pct_change(length)`.
4. Build the per-bucket anchor map: for each BME bucket, the last date of
   `clean.index` falling inside that bucket (mechanically: resample a
   self-indexed Series of `clean.index` with `"BME"`, `.last()`). Because the
   value in step 3 came from that same last row, **the label is the
   value-defining row's date by construction** - no intra-month look-ahead is
   possible.
5. **Same-month guard, generalized from #202:** a bucket relabels only when
   the target date's `(year, month)` equals the BME anchor's `(year, month)`.
   A spurious cross-month bucket (a foreign next-month row assigned forward by
   BME in the `cal = prices.index` fallback) fails the guard and is dropped -
   the same net behavior as today's silent label death. Buckets with no
   in-bucket date drop likewise.
6. `reindex(prices.index, method="ffill")` as today.

The old terminal-relabel block (`lbp.py:323-331`) is deleted, not kept
alongside: its `anchor > last_date and same_month` special case is subsumed by
steps 4-5 (the terminal bucket's last canonical row is the partial month's last
trading date, and it passes the same-month guard).

**Contract change, stated explicitly:** the monthly-unit branch was previously
calendar-blind (an existing test pins "monthly-unit ignores calendar"); it is
now calendar-aware, like the D branch - bucket values and anchor dates derive
from `cal ∩ prices.index`. This is the decided direction, not an accident:
canonical rows only, per the #226 standing rule
(`docs/reference/pv-daily-lookback.md` section 2).

Properties, each of which the tests below pin:

- **Ordinary months and weekend month-ends are bit-identical to today on clean
  inputs.** There `clean == prices` and the BME anchor IS the last in-bucket
  trading day, so values, labels, and ffill placement are all unchanged.
- **Holiday-anchor months are fixed.** The May-2010 bucket's value anchors at
  05-28 (present in the index); the ffill places it; the caller's final
  resample reads May's own value.
- **No early exposure.** Every bucket's label equals the date of the row that
  produced its value (step 4), so no daily row ever carries information from a
  later price row in the mixed-unit accumulation frame.
- **The foreign-row hazard is closed in BOTH calendar modes.** With a clean
  calendar, foreign rows never enter `clean`, so the spurious bucket does not
  exist. In the `trading_calendar=None` fallback, the spurious cross-month
  bucket exists but fails the same-month guard and drops (review #1's 2024-06
  reproducer: genuine rows through Fri 06-28 plus a foreign Sun 06-30 row must
  yield June's true return at 06-28, nothing at 06-30's spurious bucket).
- **#202's terminal behavior is preserved** via the generalized guard, for both
  the in-flight partial month and the spurious trailing-bucket shape #202's
  month guard defended against.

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
   (Sat/Sun 10/31 shape) on clean inputs produce byte-identical output to the
   pre-change expected values. Existing D/M/ME tests pass unmodified EXCEPT the
   two named in point 8 below, whose expected values encode the old contract.
4. **Foreign-row spurious bucket, clean calendar:** outer-join index containing
   a weekend month-end foreign row after the month's last trading day, with a
   clean `trading_calendar` passed: the month's score is computed from the
   trading row, the spurious next-bucket value is dropped, nothing lands on the
   foreign date.
5. **Foreign-row spurious bucket, fallback (review #1 reproducer):** same shape
   with `trading_calendar=None` (genuine rows through Fri 2024-06-28, foreign
   Sun 2024-06-30 row): June's score at 06-28 is June's true return; the
   spurious bucket is dropped by the same-month guard; nothing lands on 06-30.
6. **Terminal in-flight month:** #202's existing terminal-behavior tests pass
   unmodified (the generalized guard preserves both the in-flight and
   spurious-trailing-bucket cases).
7. **`trading_calendar=None` fallback, holiday month:** holiday-anchor month
   still fixed via the fallback path.
8. **Existing tests that MUST change (deliberately, named here per review #1):**
   - `TestTerminalBucketRelabel::test_interior_absent_anchor_remains_stale`
     pins the stale interior behavior this fix removes - flip it to assert the
     corrected (in-month) value and rename it accordingly.
   - `TestCanonicalDailyCalendar::test_monthly_unit_ignores_calendar_with_fixed_11_month_oracle`
     pins the old calendar-blind contract - replace it with a test of the new
     contract (monthly-unit values/anchors derive from the calendar) with a
     recomputed oracle.
   No other existing test may be modified; if implementation finds another
   test in conflict, stop and raise it rather than adjusting it silently.
9. **No-early-exposure assertion:** for a sparse calendar whose last in-bucket
   date precedes later non-calendar price rows, assert every daily row of the
   M-unit output equals a value computable from prices up to and including
   that row's date (label == value-defining row per Design step 4).
10. **ME-source pin:** `source_frequency="ME"` path output is unchanged (early
    return; assert equality with plain `pct_change`).

Post-implementation validation - **explicitly NOT part of Codex's completion
bar** (review #1: these depend on private configs and untracked artifacts that
Codex must not read or name). Codex's bar is tests 1-10 above plus the CI gate
set. The following are owned by Matt and Claude session-side after the
implementation lands, with results recorded on the PR / hand-off:

- **Affected-month enumeration:** script the list of months in 1998-2026 whose
  BME anchor is absent from the NYSE trading calendar; record it and the
  per-model realized-metric before/after diff for models carrying monthly-unit
  windows on daily sources.
- **PV parity golden:** re-run the #230 monthly parity model and reconcile
  against the 2026-08-24 PV export (method as in the #203 issue comment):
  expect 343/343 months holding the same asset and balances matching to the
  cent.
- **Verify sweep:** `--verify` across all baselined models. Expected: all
  ME-source models pass untouched; daily-source models with M-unit windows may
  fail and get their baselines regenerated deliberately, with the before/after
  diff recorded (private-config baselines are regenerated by Matt).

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
  values and anchors, all buckets) and the explicit contract change: the
  monthly-unit branch is no longer calendar-blind.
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
