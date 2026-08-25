# Hand-off log - #216 open-run coverage horizon

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/216-mod-open-run-coverage-horizon/spec.md (on branch
mod/open-run-coverage-horizon, its first commit).
Scrutinize especially:
- The closed-run no-change guarantee: does the two-pass restructure of
  `_check_coverage` (market_data.py) really reproduce today's records
  byte-for-byte when `open_run` is False, including the no-valid-rows branch
  and gap ordering as tests observe them?
- The frontier definition's edge cases: single-ticker universes (frontier ==
  own last_valid, so an open run can never flag - is that acceptable and
  covered?), tickers present in config but absent from the price frame, and
  mixed-granularity comparisons via `_after_window_end`.
- The `CoverageGap.window_end` semantics change: any consumer beyond
  `_log_coverage_gaps` and excel's `has_trailing` that reads `window_end` and
  would be affected by it carrying the frontier for open runs.
- The months-short arithmetic in `_log_coverage_gaps` against a frontier
  `window_end` (same-month lag -> "0 month(s) short" - is the message still
  sensible, or does the wording need a floor/period-aware phrasing?).
- xenon headroom: `_check_coverage` is already large; check the suggested
  restructure keeps it at B or forces the helper extraction the spec allows.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-08-25)

Findings:

1. **Blocking - the suggested two-pass shape does not preserve closed-run gap
   ordering.** The current single loop appends each ticker's trailing record at
   that ticker's position in the `universe_tickers` set traversal. The proposed
   pass 1 appends no-valid-rows records immediately, while pass 2 appends
   ordinary trailing records, so a mixed case can change from `[ordinary,
   no-valid]` to `[no-valid, ordinary]`. That violates the byte-for-byte
   closed-run record guarantee even though the record fields are unchanged.
   Require both kinds of trailing record to be emitted in the original encounter
   order after the horizon is known (or otherwise preserve the existing order),
   and add a closed-run regression containing one no-valid ticker plus one
   valid-but-trailing ticker that asserts exact list equality/order.

2. **Blocking - the open-run frontier is undefined when there are no valid
   checked rows.** `max(last_valid)` has an empty input when every present
   universe ticker has no valid row in the window, and also when every configured
   universe ticker is absent from the price frame. Design 5 defines the records
   for individual no-valid tickers but does not define how the between-pass
   horizon selection avoids `max([])`. Specify the empty-frontier behavior (an
   early return of the already-created no-valid records is consistent with the
   stated semantics) and test both all-present-but-all-NaN and all-configured-
   but-absent open runs.

3. **Blocking - the proposed months-short message is not honest for daily or
   weekly frontier gaps.** `_after_window_end` can flag D/B dates or W-* ISO
   weeks that differ while `window_end` and `data_end` remain in the same
   calendar month; the existing year/month subtraction then logs `0 month(s)
   short`. The new D/B and W-* cases make that user-visible edge part of this
   feature. Revise the parenthetical to a unit/wording that represents sub-month
   lags accurately (or omit it) and add same-calendar-month D/B and W-* logging
   assertions. Flooring the count to one would still misstate a one-day lag as
   one month.

4. **Blocking - the requested `CoverageGap` contract text contradicts the
   no-valid exception.** Design 3 says open-run `window_end` is the frontier and
   is the horizon actually used, while Design 5 requires an open-run no-valid
   record to retain `model.end_date` even though no frontier comparison occurs.
   The docstring acceptance must explicitly document that exception rather than
   claiming every open-run trailing record carries the frontier. The field's
   inline comment (`# model.end_date`) also needs synchronization; limiting the
   change to the prose block would leave the contract internally inconsistent.

5. **Test coverage is weak for two explicitly called-out frontier boundaries.**
   A valid single-ticker open universe is necessarily clean because its own
   `last_valid` is the frontier. That is consistent with the owner-approved
   uniform-staleness trade-off in Design 6, but it should be stated explicitly
   and pinned with a test. Likewise, the existing closed-run absent-column test
   does not prove that an absent configured ticker is excluded from an open-run
   frontier; add an open-run case with present peers plus an absent configured
   ticker.

6. **No additional `CoverageGap.window_end` production consumer was found.**
   Outside Market Data, only `Orchestrator._log_coverage_gaps` reads the value;
   Excel uses only the existence of a trailing record. Other occurrences are
   tests or whole-contract equality checks, so no Excel behavior change is
   needed.

7. **Xenon headroom is adequate but not unlimited.** Current radon output rates
   `_check_coverage` B at CC 7. A careful second pass plus open-run selection and
   empty-frontier handling should remain at or below B/10; the spec's permitted
   helper extraction remains sufficient if implementation branches exceed that.

NO-GO (resolve blocking findings 1-4 before implementation)

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/216-mod-open-run-coverage-horizon/spec.md (on branch
mod/open-run-coverage-horizon, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1's blocking findings 1-4 folded
cleanly (findings 5-7 were accepted as test additions / confirmations).
What changed in v2:
- Finding 1: Design 7 added - traversal becomes `sorted(universe_tickers)`
  (the old set order was never deterministic), all trailing records emitted
  in single-traversal encounter order with the horizon resolved first;
  Implementation restructured to collect-then-emit; exact-order closed-run
  mixed-kind regression test added. Check the sorted-traversal amendment is
  sound and the "byte-for-byte" language is now consistently "contents
  unchanged, order deterministic" everywhere.
- Finding 2: Design 1 defines the empty frontier (all-NaN and all-absent
  open runs skip lag emission; max() never sees empty input); both tests
  added.
- Finding 3: owner chose calendar days - message parenthetical is now
  `(N day(s) behind)` computed as `(window_end - data_end).days`; Design 4
  updated, same-calendar-month D/B and W-* logging assertions added. Check
  the wording/unit is fully consistent across Design 4, Implementation, and
  Tests.
- Finding 4: Design 3 now documents the no-valid exception explicitly
  (open-run no-valid records keep model.end_date) and requires the
  contracts.py inline comment on window_end to be synchronized with the
  prose.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-08-25)

Findings:

1. **Review #1 finding 1 is resolved.** Collecting and emitting against one
   stored `sorted(universe_tickers)` encounter order prevents the mixed
   no-valid/ordinary-lag reorder from the v1 shape. Closed-run record fields
   remain identical per ticker, and the new exact-order mixed-kind regression
   pins the deliberately alphabetical output. The deterministic traversal can
   also determine which ticker's `DataCoverageError` appears first when several
   tickers have significant internal gaps; the old set traversal made that
   choice nondeterministic, so this is not a contractual regression, but the
   broad statement that internal-gap behavior is "untouched" should be read as
   unchanged detection/threshold semantics rather than unchanged error order.

2. **Review #1 finding 2 is resolved.** The empty-frontier branch is now
   explicit for both all-NaN and all-absent inputs, prevents `max()` on an empty
   collection, retains no-valid records where applicable, and has tests for
   both forms. The collect-then-emit implementation wording is sufficient even
   though Design 1's phrase "records already created" technically refers to
   markers that are materialized during the later emit pass.

3. **Review #1 finding 3 is resolved.** Design 4, Implementation 2, and the
   Orchestrator test requirements consistently use
   `(window_end - data_end).days` and `(N day(s) behind)`. The same-month D/B
   and W-* assertions cover the former zero-month defect, and the accepted
   calendar-day rendering for monthly gaps requires no frequency information
   in the Orchestrator.

4. **Review #1 finding 4 is resolved.** Design 3 now distinguishes ordinary
   open-run frontier-lag records from horizon-independent no-valid records and
   explicitly requires both the `CoverageGap` prose and `window_end` inline
   comment to agree. The file list and Constraint wording still call this
   "docstring-only" while Design 3 also requires an inline-comment edit; this
   is a minor terminology mismatch, not an implementation ambiguity - the
   intended boundary is documentation/comment changes only, with no field or
   dataclass changes.

5. **The accepted edge cases and consumer boundary are now adequately
   covered.** The single-ticker consequence and absent configured ticker each
   have an explicit open-run test. No additional production consumer reads
   `CoverageGap.window_end`: logging uses the value, while Excel only tests for
   a trailing record's existence.

6. **Minor prose qualification.** The Goal still says closed runs are
   "unchanged" without qualification, although Design 4 intentionally changes
   their warning wording/count and Design 7 intentionally makes their record
   and warning order alphabetical. Scope, Design, Implementation, and
   Constraints state the precise behavior consistently, so this does not block
   implementation; the Goal sentence should be understood as unchanged
   trailing-gap detection and per-ticker record contents.

7. **The complexity guard remains workable.** Current `_check_coverage` is B
   at CC 7. The specified helper-extraction escape hatch is adequate if the
   collect/empty-frontier/emit branches would otherwise exceed B/10.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-25)

Repo access assumed. The spec at issues/216-mod-open-run-coverage-horizon/spec.md
is the source of truth.
Single tier, on branch mod/open-run-coverage-horizon (already checked out; the
spec and this log are its first commits). Commit on the branch; do not push -
PR and merge are handled later. Emphasis: keep closed-run per-ticker record
contents identical (the existing closed-run tests are the regression net and
stay unmodified except the additions the spec lists), and watch the xenon
budget on `_check_coverage` - use the spec's helper-extraction escape hatch
rather than exceeding B/CC 10.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

## Implementation result (Codex, 2026-08-25)

Implemented the approved draft v2 spec on
`mod/open-run-coverage-horizon`:

- Restructured `_check_coverage` into deterministic sorted collection followed
  by trailing-gap emission. Closed runs retain their per-ticker record contents;
  open runs compare valid tickers against the maximum cross-ticker `last_valid`
  frontier.
- Added an extracted `_emit_trailing_gaps` helper so empty frontiers never call
  `max()` and no-valid records retain `model.end_date` while ordinary open-run
  lag records carry the frontier.
- Changed Orchestrator trailing warnings to `expected through` plus exact
  calendar-day lag wording.
- Synchronized the `CoverageGap.window_end` contract prose and inline comment,
  and documented the frontier, empty/single-ticker behavior, deterministic
  order, and comparison granularities in the Market Data layer doc.
- Added monthly, weekly, daily/business-day, no-valid, all-NaN, all-absent,
  single-ticker, configured-but-absent, and deterministic closed-run tests.
  Updated the spawned-worker warning test to use a genuinely closed run so it
  continues to exercise worker warning propagation under the new open-run
  semantics.

Verification:

- Targeted: `python -m pytest tests/market_data/test_coverage.py
  tests/test_orchestrator.py -q` - 286 passed.
- Full suite after final formatting: `python -m pytest tests/` - 2,193 passed,
  1 skipped.
- `python -m ruff format .` - clean after formatting; only the scoped Python
  changes required formatting.
- `python -m ruff check .` - passed.
- `python -m mypy src/` - passed, 50 source files checked.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` -
  passed. `_check_coverage` is B/CC 6 and `_emit_trailing_gaps` is B/CC 9.
- `python -m pip_audit -r requirements.txt --desc` - no known vulnerabilities.
- Real CLI, committed CUSTOM test data:
  - Blank `end_date` open run: no `DATA GAP (trailing)` warning; generated
    workbook End Date cells had no fill.
  - Future `end_date=2026-12-31` open run: no trailing warning.
  - Closed `end_date=2026-08-24` run: warning emitted with
    `expected through 2026-08-24 (24 day(s) behind)`.
  The temporary CLI config was removed; generated cache/output stayed in
  gitignored runtime directories.

Result: implementation complete; all required gates passed.
