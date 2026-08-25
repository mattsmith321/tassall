# Open-run coverage horizon: stop trailing coverage noise at the data edge (#216)

**Type:** mod - trailing coverage-gap detection for open runs measures against
the cross-ticker data frontier instead of the (possibly far-future) `end_date`
**Files:** `src/tassall/market_data/market_data.py`,
`src/tassall/orchestrator.py`, `src/tassall/contracts.py` (docstring only),
`tests/market_data/test_coverage.py`, `tests/test_orchestrator.py`,
`docs/layers/market-data.md`
**Prerequisite:** #215 (landed - supplies `Model.open_run`)
**Branch:** mod/open-run-coverage-horizon  (this PR closes #216)
**Status:** draft v1 (pre-Codex-review)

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
Closed runs (explicit past `end_date`) are unchanged.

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
- Internal-gap detection and `DataCoverageError` behavior - untouched.
- Leading gaps / `leading_asset_shortfalls` - untouched.
- Closed-run trailing behavior - byte-for-byte unchanged records.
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
   `model.end_date` for closed runs, the cross-ticker frontier for open runs.
   Do not add new fields; do not split contracts.py.

4. **Unified log wording.** `_log_coverage_gaps` renders one message for both
   run kinds:

   `[LABEL] DATA GAP (trailing): TICKER data ends 2026-06-30, expected
   through 2026-08-22 (2 month(s) short)`

   i.e. replace "model end_date %s" with "expected through %s"; the value is
   the gap's `window_end` (which now carries the correct horizon either way).
   The `DATA GAP (trailing):` prefix is load-bearing (tests pin it via
   substring; keep it verbatim). The months-short arithmetic is unchanged in
   form but now computes against the record's `window_end`, which for open
   runs is the frontier - so the count is honest.

5. **The no-valid-rows case is horizon-independent.** A ticker with zero
   valid rows inside the window emits its trailing gap exactly as today,
   regardless of `open_run` (its `window_end` stays `model.end_date`; there
   is no meaningful frontier relation for a ticker with no data in-window).

6. **Accepted trade-off (owner-approved).** Uniform whole-feed staleness
   (every ticker at the same stale edge, e.g. an unrefreshed cache) is not
   flagged on an open run. The reported End Date shows the stale edge
   honestly; per the established no-strict-coverage stance,
   flagged-but-kept noise would be worse. Do not add a staleness heuristic.

`docs/DECISIONS.md` gets a dated entry at close (see Docs); it supersedes
nothing - it extends the #215 open-run decision to coverage diagnostics.

## Implementation

Single tier. Suggested shape (implementer may vary within the constraints):

1. Restructure `_check_coverage` into two passes:
   - Pass 1: for each universe ticker present in the frame, window/clip and
     compute `first_valid` / `last_valid`; emit the no-valid-rows trailing
     gap immediately (unchanged semantics); run `_scan_internal_gaps`
     (unchanged). Collect `(ticker, first_valid, last_valid, windowed)` for
     tickers with data.
   - Between passes: `horizon = max(last_valid) if model.open_run else
     model.end_date`.
   - Pass 2: emit a trailing `CoverageGap` for each collected ticker with
     `_after_window_end(last_valid, freq, horizon)`, with
     `window_end=horizon`.
   Note: on a closed run `horizon = model.end_date`, so pass 2 reproduces
   today's records exactly (including `window_end`).
2. `_log_coverage_gaps`: swap the message to the unified "expected through"
   wording; no other logic change.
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
- Closed run: existing tests continue to pass unmodified - they are the
  regression net proving closed-run records are unchanged (e.g.
  `test_trailing_gap_data_end_is_correct` asserts
  `window_end == date(1999, 12, 31)`).
- Construct open-run models via the existing test model factory with
  `open_run=True` (it is a plain derived field on the frozen dataclass; use
  `dataclasses.replace`).

Orchestrator (`tests/test_orchestrator.py`):
- `_log_coverage_gaps` message assertion updated to the "expected through"
  wording; keep asserting the `DATA GAP (trailing)` prefix.

Acceptance (manual, real CLI, part of the verification bar):
- An open-ended run (blank `end_date`) on a current cache emits zero
  `DATA GAP (trailing)` warnings and no yellow End-Date highlighting in the
  workbook.
- The same run with a future `--set end_date=<Dec 31>` is equally clean.
- A closed-run repro (explicit past `end_date` beyond a ticker's data) still
  warns.

## Constraints

- Hard rules in CLAUDE.md apply; in particular contracts.py is docstring-only
  here, and Market Data remains the sole owner of coverage semantics
  (consumers must not re-derive horizons).
- xenon gate: max-absolute B, CC <= 10. `_check_coverage` is already sizable;
  if the two-pass restructure pushes it past B, extract the frontier/pass-2
  emission into a module-level helper rather than inlining.
- No behavior change for closed runs, byte-for-byte on the emitted records.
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
