# Open-run coverage horizon: stop trailing coverage noise at the data edge (#216)

**Type:** mod - trailing coverage-gap detection for open runs measures against
the cross-ticker data frontier instead of the (possibly far-future) `end_date`
**Files:** `src/tassall/market_data/market_data.py`,
`src/tassall/orchestrator.py`, `src/tassall/contracts.py`
(documentation/comment changes only - docstring + inline comment, no field or
dataclass changes),
`tests/market_data/test_coverage.py`, `tests/test_orchestrator.py`,
`docs/layers/market-data.md`
**Prerequisite:** #215 (landed - supplies `Model.open_run`)
**Branch:** mod/open-run-coverage-horizon  (this PR closes #216)
**Status:** GO v3 (approved for implementation; review #2 clean, prose nits folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

A run with an open or future `end_date` (`Model.open_run == True`, i.e.
`end_date >= today`, derived by `_finalize_open_run`) currently produces two
noisy "you're short" signals even when every ticker is fully current:

- `_check_coverage` (market_data.py) emits a trailing `CoverageGap` for every
  universe ticker whose data ends before `model.end_date` - which for a
  future-dated run is every ticker - and `Orchestrator._log_coverage_gaps`
  (orchestrator.py) logs each as a `DATA GAP (trailing)` warning with
  months-short arithmetic against the future date.
- The per-run workbook's yellow End-Date / date-cell highlighting keys off the
  presence of any trailing `CoverageGap` (`has_trailing` in excel.py).

After this change, an open run measures trailing coverage against the
**cross-ticker frontier** - the latest last-valid date among the checked
universe tickers - so an all-current run is clean (no warnings, no yellow),
while a ticker genuinely lagging its peers still warns and still highlights.
Closed runs (explicit past `end_date`) keep unchanged trailing-gap detection
and per-ticker record contents (their warning wording and the now-alphabetical
record order change per Designs 4 and 7).

Both noisy surfaces are pure consumers of the emitted `CoverageGap` records:
fixing the emission in `_check_coverage` cleans up the log and the Excel
highlighting with no Excel-layer code change.

This completes #136 (closed 2026-08-25 as overtaken): the frontier definition
resolves its "market frontier vs stale asset" question.

## Scope

In scope:
- `_check_coverage` trailing-gap horizon selection (`open_run` -> frontier,
  closed -> `end_date`).
- `CoverageGap.window_end` semantics for open-run trailing gaps (carries the
  frontier; contracts.py docstring updated to match).
- `_log_coverage_gaps` message wording (unified "expected through").
- Tests for the above; layer-doc sync.

Out of scope:
- Everything #215 covered (the `open_run` flag, booking the open period, the
  End-Date asterisk / `_resolve_end_shortfall`).
- Internal-gap detection and `DataCoverageError` behavior - untouched in
  detection/threshold semantics. (Which ticker's error raises first when
  several qualify becomes deterministic under the sorted traversal; the old
  set order made that choice arbitrary, so nothing contractual changes.)
- Leading gaps / `leading_asset_shortfalls` - untouched.
- Closed-run trailing behavior - record contents per ticker unchanged.
  (Emission order becomes deterministic via sorted traversal - see Design 7;
  the previous set-traversal order was never deterministic, so nothing can
  have depended on it.)
- Excel code - no change; its `has_trailing` consumption is already correct.
- Whole-feed staleness detection (see Design: accepted trade-off).

## Design

Decided with the owner (2026-08-25, recorded on #216):

1. **Frontier definition.** The open-run horizon is the maximum `last_valid`
   date across the universe tickers `_check_coverage` already checks (the
   union of `model.tickers + possession + offensive + defensive` present in
   the price frame), considering only tickers with at least one valid row in
   the window. No notion of "today" enters Market Data; the check stays
   purely data-relative.
   - **Empty frontier (review #1, finding 2):** when NO checked ticker has a
     valid row in the window - every present ticker is all-NaN, or every
     configured universe ticker is absent from the price frame - there is no
     frontier. Horizon selection is skipped entirely and `_check_coverage`
     returns only the no-valid-rows records (materialized in the emit pass,
     per Design 5 and Implementation 1); `max()` is never called on an empty
     collection.
   - **Single-ticker consequence (review #1, finding 5):** a valid
     single-ticker open universe is necessarily clean - its own `last_valid`
     IS the frontier. This is the intended consequence of the
     uniform-staleness trade-off (Design 6) and is pinned by a test.

2. **Comparison granularity is unchanged.** A ticker lags the horizon exactly
   when `_after_window_end(last_valid, freq, horizon)` is true - the existing
   frequency-aware helper (ME: (year, month); W-*: ISO (year, week); D/B:
   exact date). A ticker at the frontier is never flagged; on a closed run
   `horizon = model.end_date` and behavior is identical to today.

3. **Gap records carry the horizon actually used.** For an open-run trailing
   gap, `CoverageGap.window_end` is the frontier date, not `model.end_date`.
   The `CoverageGap` docstring in contracts.py (currently "window_start \
   window_end: model.start_date / model.end_date") is updated to say
   `window_end` is the trailing horizon the gap was measured against:
   `model.end_date` for closed runs, the cross-ticker frontier for open-run
   frontier-lag records - **with the explicit exception (review #1, finding
   4) that a no-valid-rows record keeps `model.end_date` even on an open
   run, because no frontier comparison occurs for it** (Design 5). The
   field's inline comment on `window_end` is synchronized with the same
   semantics; the prose block and the inline comment must not disagree.
   Do not add new fields; do not split contracts.py.

4. **Unified log wording.** `_log_coverage_gaps` renders one message for both
   run kinds:

   `[LABEL] DATA GAP (trailing): TICKER data ends 2026-06-30, expected
   through 2026-08-22 (53 day(s) behind)`

   i.e. replace "model end_date %s" with "expected through %s"; the value is
   the gap's `window_end` (which now carries the correct horizon either way).
   The `DATA GAP (trailing):` prefix is load-bearing (tests pin it via
   substring; keep it verbatim).
   The count switches from calendar-month subtraction to **calendar days**
   (owner decision, review #1 finding 3):
   `(window_end - data_end).days`, rendered `(N day(s) behind)`. The old
   month arithmetic logged `0 month(s) short` for any sub-month lag, which
   the new D/B and W-* frontier cases would make routine; days are honest at
   every frequency with no extra branching. Large monthly-model gaps now
   read as day counts - accepted.

5. **The no-valid-rows case is horizon-independent.** A ticker with zero
   valid rows inside the window emits its trailing gap exactly as today,
   regardless of `open_run` (its `window_end` stays `model.end_date`; there
   is no meaningful frontier relation for a ticker with no data in-window).

6. **Accepted trade-off (owner-approved).** Uniform whole-feed staleness
   (every ticker at the same stale edge, e.g. an unrefreshed cache) is not
   flagged on an open run. The reported End Date shows the stale edge
   honestly; per the established no-strict-coverage stance,
   flagged-but-kept noise would be worse. Do not add a staleness heuristic.

7. **Deterministic emission order (review #1, finding 1).** The current loop
   iterates the `universe_tickers` set, so record order was never
   deterministic. The restructure iterates `sorted(universe_tickers)` and
   emits ALL trailing records - no-valid-rows and frontier/end_date lag
   alike - in that single traversal's encounter order, with the horizon
   resolved before any lag record is materialized. Consequences: closed-run
   record contents are unchanged per ticker; order becomes deterministic
   (alphabetical), which nothing can have depended on; and the two record
   kinds can never systematically reorder relative to each other.

`docs/DECISIONS.md` gets a dated entry at close (see Docs); it supersedes
nothing - it extends the #215 open-run decision to coverage diagnostics.

## Implementation

Single tier. Suggested shape (implementer may vary within the constraints):

1. Restructure `_check_coverage` into collect-then-emit form, preserving one
   traversal order (Design 7):
   - Collect pass, over `sorted(universe_tickers)` present in the frame:
     window/clip, compute `first_valid` / `last_valid`, run
     `_scan_internal_gaps` (unchanged). Record per ticker, in encounter
     order, either a no-valid marker or `(first_valid, last_valid)`.
   - Horizon: if `model.open_run` and at least one ticker has data,
     `horizon = max(last_valid over tickers with data)`; if `open_run` and
     none has data, skip lag emission entirely (empty frontier, Design 1);
     else `horizon = model.end_date`.
   - Emit pass, in the SAME encounter order: a no-valid marker becomes the
     no-valid trailing record (`window_end=model.end_date`, Design 5); a
     data ticker with `_after_window_end(last_valid, freq, horizon)` becomes
     a lag record with `window_end=horizon`.
   Note: on a closed run `horizon = model.end_date`, so emitted record
   contents match today's exactly.
2. `_log_coverage_gaps`: swap the message to the unified "expected through"
   wording and the day-count parenthetical (Design 4); no other logic
   change.
3. contracts.py: update the `CoverageGap` docstring per Design 3. No field
   changes.

## Tests

Market Data (`tests/market_data/test_coverage.py`):
- Open run, future `end_date`, all tickers ending on the same last session:
  zero trailing gaps.
- Open run, one ticker a period behind the others (per ME granularity):
  exactly one trailing gap, for that ticker, with `window_end` equal to the
  frontier date (not `end_date`).
- Open run, frontier comparison at W-* granularity: peer tickers in the same
  ISO week as the frontier are clean; a ticker an ISO week behind flags.
- Open run, D/B granularity: exact-date comparison against the frontier.
- Open run, ticker with no valid rows in window: still emits its trailing
  gap (with `window_end == model.end_date`).
- Open run, empty frontier both ways (review #1, finding 2): every present
  ticker all-NaN in window -> only no-valid records, no error; every
  configured universe ticker absent from the frame -> no records, no error.
- Open run, valid single-ticker universe (review #1, finding 5): necessarily
  clean - zero trailing gaps - pinning the Design 1 consequence.
- Open run, present peers plus one configured-but-absent ticker (review #1,
  finding 5): the absent ticker contributes nothing to the frontier and
  emits no record; peers compare against the present tickers' frontier.
- Closed run, mixed-kind ordering regression (review #1, finding 1): one
  no-valid ticker plus one valid-but-trailing ticker; assert exact list
  equality including order (well-defined under the sorted traversal,
  Design 7).
- Closed run: existing tests continue to pass unmodified - they are the
  regression net proving closed-run record contents are unchanged (e.g.
  `test_trailing_gap_data_end_is_correct` asserts
  `window_end == date(1999, 12, 31)`).
- Construct open-run models via the existing test model factory with
  `open_run=True` (it is a plain derived field on the frozen dataclass; use
  `dataclasses.replace`).

Orchestrator (`tests/test_orchestrator.py`):
- `_log_coverage_gaps` message assertion updated to the "expected through"
  wording and the day count; keep asserting the `DATA GAP (trailing)`
  prefix.
- Same-calendar-month sub-month lags (review #1, finding 3): a D/B gap of a
  few days and a W-* gap of one ISO week, each with `data_end` and
  `window_end` in the same calendar month, log an accurate nonzero
  `(N day(s) behind)` count.

Acceptance (manual, real CLI, part of the verification bar):
- An open-ended run (blank `end_date`) on a current cache emits zero
  `DATA GAP (trailing)` warnings and no yellow End-Date highlighting in the
  workbook.
- The same run with a future `--set end_date=<Dec 31>` is equally clean.
- A closed-run repro (explicit past `end_date` beyond a ticker's data) still
  warns.

## Constraints

- Hard rules in CLAUDE.md apply; in particular the contracts.py touch is
  documentation/comment changes only (docstring + `window_end` inline
  comment, no field or dataclass changes), and Market Data remains the sole
  owner of coverage semantics (consumers must not re-derive horizons).
- xenon gate: max-absolute B, CC <= 10. `_check_coverage` is already sizable;
  if the two-pass restructure pushes it past B, extract the frontier/pass-2
  emission into a module-level helper rather than inlining.
- No content change to closed-run emitted records; emission order becomes
  deterministic (sorted traversal, Design 7).
- Message prefix `DATA GAP (trailing):` stays verbatim.
- Plain hyphens in all new prose/messages, no em-dashes.

## Docs

On close (`/close-issue`):
- `docs/layers/market-data.md`: update the `_check_coverage` /trailing
  section for the open-run horizon and the frontier definition; note the
  `CoverageGap.window_end` semantics.
- `docs/DECISIONS.md`: dated entry - "Open-run coverage horizon: trailing
  gaps measure against the cross-ticker data frontier" with the trade-off
  from Design 6.
- No presentation.md change (Excel consumes records unchanged).

## Files

- `src/tassall/market_data/market_data.py` - `_check_coverage` two-pass
  restructure, horizon selection.
- `src/tassall/orchestrator.py` - `_log_coverage_gaps` wording.
- `src/tassall/contracts.py` - `CoverageGap` docstring only.
- `tests/market_data/test_coverage.py` - new open-run cases.
- `tests/test_orchestrator.py` - message wording assertion.
- `docs/layers/market-data.md` - layer-doc sync (may land at close).

## Deferred

- Whole-feed staleness detection (deliberately rejected, Design 6).
- Any change to leading gaps, internal gaps, or `DataCoverageError`.
- The explicit-past-`end_date`-on-untraded-days asterisk corner noted when
  closing #136 (accepted rarity; refile with evidence if hit).
