# Hand-off log - #203 calendar-aware month-bucket anchoring

Append-only. Newest entry last.

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, its first commit).
Scrutinize especially:
- The relabel map construction in Design step 2: is "last date in
  cal ∩ prices.index per BME bucket, NaT buckets dropped" actually achievable
  with a clean pandas construction that cannot produce duplicate target labels
  or reorder the index, and does the subsequent reindex-ffill behave when the
  relabeled terminal date is followed by trailing foreign rows in the same
  month?
- The claim that deleting the #202 terminal-guard block (`lbp.py:323-331`) is
  behavior-preserving for ALL of #202's cases, including the spurious
  next-month bucket shape its same-month guard was defending against - check
  #202's spec (issues/202-*/) and its tests for a case the calendar-aware
  relabel handles differently.
- Bit-identity for ordinary and weekend-month-end buckets: is the "labels move,
  values do not, ffill placement unchanged" argument airtight when
  trading_calendar is None and prices.index carries foreign weekday-dated rows
  (the pre-#226 fallback shape in section 5 of
  docs/reference/pv-daily-lookback.md)?
- Whether the `caller resample(trading_frequency).last()` interaction (lbp.py
  ~218) can still read a stale value for any bucket shape the tests in the spec
  do not cover.
- Test 3's requirement that existing D/M/ME tests pass UNMODIFIED - confirm
  none of the existing tests encode the buggy stale behavior as expected
  values (if any do, the spec must call out their correction explicitly).

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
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

- Blocking - the `trading_calendar=None` / full-index fallback reopens the
  foreign-row corruption that #202 guards. With genuine rows through Friday
  2024-06-28 plus a foreign Sunday 2024-06-30 row, `resample("BME")` creates a
  2024-07-31 bucket for that Sunday. Because the proposed fallback makes
  `cal == prices.index`, the anchor map relabels that bucket to 2024-06-30
  instead of dropping it. The reindex and caller's final `resample("ME").last()`
  then select that spurious bucket (a zero one-month return in the reproducer)
  for June instead of June's true return. This contradicts both the claimed
  graceful fallback and the claimed #202 preservation. The design needs an
  explicit cross-calendar-month/spurious-bucket rejection rule and a regression
  test with a contaminated fallback calendar, not only test 4's clean calendar.
- Blocking - Tests 3 and 5 cannot pass unmodified as required. The existing
  `TestTerminalBucketRelabel::test_interior_absent_anchor_remains_stale`
  deliberately asserts exact equality to the pre-#202 helper and the stale
  April value at 2021-05-28; this fix must change that assertion. Separately,
  `TestCanonicalDailyCalendar::test_monthly_unit_ignores_calendar_with_fixed_11_month_oracle`
  requires identical monthly-unit output for a full versus sparse calendar.
  The proposed all-bucket relabel changes 35 daily rows in that fixture because
  the sparse calendar moves values earlier. The spec must explicitly decide and
  document the new monthly-calendar contract, identify both tests for revision,
  and add an assertion that no value is exposed before its valid period end.
- Blocking - Acceptance items 8-9 are not executable from the committed
  workspace as written. The named parity model and dated export have no tracked
  non-private definition or artifact, while repo guardrails prohibit Codex from
  reading or naming private model configurations in committed files. Make this
  validation explicitly Matt-owned and outside the implementation completion
  bar (with results supplied afterward), or provide a committed,
  non-proprietary fixture/model that can satisfy the acceptance criterion. The
  same ownership split must be explicit for per-model metric diffs and private
  baseline regeneration.
- Non-blocking - for a clean canonical calendar, the proposed Series-resample
  map is mechanically viable: BME buckets are disjoint, so non-NaT targets are
  unique and ordered; the holiday and partial-terminal cases relabel cleanly;
  and a trailing foreign row is harmless when it is excluded from `cal`. The
  blockers are the supported full-index fallback and the inconsistent test and
  acceptance contracts, not the basic clean-calendar construction.

NO-GO (the fallback regression, contradictory existing-test requirements, and
unavailable/private acceptance dependencies must be resolved in the spec).

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, revised as draft v2).
Scrutinize especially:
- This is a RE-REVIEW to confirm review #1 folded cleanly. All three blockers
  were accepted and the design changed materially: the M-branch now mirrors
  the D-branch (values from `cal ∩ prices.index` via reindex-first, label ==
  value-defining row by construction), plus a per-bucket same-month guard
  generalized from #202. Verify this construction actually resolves your
  2024-06 fallback reproducer and cannot regress any #202 case.
- The no-early-exposure property and its test 9: is "label equals the
  value-defining row's date" sufficient, or can the reindex-first step
  interact with sparse calendars to leave a bucket whose value comes from a
  row later than its label?
- Tests section point 8: the two named existing tests are now designated for
  deliberate revision, all other existing tests must pass unmodified - confirm
  no third conflicting test remains.
- The post-implementation validation split (Codex bar = tests 1-10 + CI gates;
  parity/verify/enumeration explicitly Matt/Claude-owned, no private names in
  committed files) - confirm nothing in the spec still requires private or
  untracked artifacts.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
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

- Blocking - review #1's private/untracked acceptance blocker was not fully
  folded. The Goal still commits a specific private model identifier, contrary
  to the repo guardrail and this re-review request's "no private names in
  committed files" condition. More importantly, Implementation still directs
  the implementer to "run the affected-months enumeration and the full
  verification pass," and Scope still places baseline identification in scope,
  while the Tests section says all of that is explicitly outside Codex's bar
  and Matt/Claude-owned. Remove the private identifier and make Scope and
  Implementation agree with the ownership split in the Tests section.
- Blocking - Design step 2 contains a false #226 premise: #226 did not make
  `PriceData.prices` calendar-filtered. `docs/DECISIONS.md` explicitly says the
  runtime price frame is unchanged; only the debug-dump view is filtered.
  Therefore `prices.reindex(cal.intersection(prices.index))` is not generally a
  no-op when a clean calendar is determinable, and the change can alter bucket
  values wherever the outer-joined runtime frame has off-calendar rows, not
  merely relabel absent BME anchors. The canonical-value direction itself is
  implementable and test 4 exercises it, but the spec must describe the actual
  current contract and resulting impact rather than approving it on a false
  no-op assumption.
- Non-blocking - `DataFrame.resample(...).last()` is column-wise last-non-null,
  so the statement that every column's value-defining row necessarily equals
  the single anchor-map row is too strong when a column has trailing NaN in a
  bucket. The required no-early-exposure property still holds: after
  reindex-first, every value-defining row is at or before the anchor-map row;
  none can be later. Tighten the wording and make test 9 assert that actual
  property, ideally with a trailing-NaN column so it is non-vacuous.
- Confirmed - the revised reindex-first construction plus the generalized
  same-month guard resolves review #1's 2024-06-30 fallback reproducer. The
  cross-month 2024-07-31 bucket is dropped, June's value remains anchored at
  2024-06-28, and the final monthly resample reads June's true return. It also
  preserves #202's partial-terminal and clean-calendar cases.
- Confirmed - the two tests named in point 8 are the existing tests that
  directly conflict with the new contract. I found no third existing
  D/M/ME test that requires modification; the remaining direct monthly tests
  are compatible with the revised behavior.

NO-GO (the private/validation ownership contradiction and the false #226
runtime-price premise must be corrected before implementation).

## Spec-review request #3 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, revised as draft v3).
Scrutinize especially:
- This is a RE-REVIEW to confirm review #2's two blockers folded cleanly:
  (1) the private identifier is out of Goal and Scope/Implementation now agree
  with the Tests section's ownership split (implementer bar = tests 1-10 + CI
  gates; validation is session-side); (2) Design step 2 now states the actual
  runtime contract (outer-joined PriceData.prices, #226 filtered only the dump
  view, whole-frame reindex deferred) and claims the value-source change
  honestly, with the bit-identity property narrowed accordingly.
- The non-blocking wording fix: the no-early-exposure property is now
  "value-defining row at or before the anchor date" and test 9 requires a
  trailing-NaN column - confirm the property and test as now written are the
  ones the construction actually guarantees.
- Whether any remaining sentence still overstates bit-identity or relies on
  the corrected #226 premise.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #3 (Codex, 2026-08-25)

Findings:

- Blocking - Tests 4 and 5 say "nothing lands" on the foreign 2024-06-30 row,
  but Design step 6 returns to the full `prices.index` with forward-fill. After
  the spurious 2024-07-31 bucket is dropped, June's valid value anchored at
  2024-06-28 is therefore carried onto 2024-06-30. The existing #202 test
  `test_foreign_weekend_calendar_row_does_not_relabel_next_bucket`, which test
  6 requires to pass unmodified, explicitly asserts that 2024-06-30 equals
  June's true return. The algorithm is correct; the acceptance wording is not.
  Rewrite both points to require that 2024-06-30 carries the ffilled true-June
  score and specifically does not receive the spurious next-bucket value.
- Confirmed - review #2's private/validation blocker is otherwise folded:
  there is no specific private model identifier, Scope and Implementation make
  the session-side validation ownership explicit, and the implementer bar is
  tests 1-10 plus local CI gates.
- Confirmed - Design step 2 now matches the actual #226 contract:
  `PriceData.prices` remains outer-joined, the debug-dump view alone is
  filtered, and the M-unit reindex is correctly described as a scoped,
  intentional value-source change. The narrowed bit-identity statement is
  accurate.
- Confirmed - the revised no-early-exposure guarantee is the one the
  construction provides. Reindex-first prevents any value source later than
  the anchor; column-wise `last()` may select an earlier non-null source, which
  is safe, and test 9 now makes that case non-vacuous with trailing NaN.
- No additional current-test, layer-boundary, complexity, or scope conflict was
  found beyond the contradictory foreign-row expectation above.

NO-GO (clarify Tests 4-5 so their foreign-row expectation agrees with step 6
and the required-unmodified #202 regression test).

## Spec-review request #4 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/203-fix-interior-month-lbp-anchor/spec.md (on branch
fix/interior-month-lbp-anchor, revised as draft v4).
Scrutinize especially:
- This is a narrow RE-REVIEW to confirm review #3's single blocker folded:
  Tests 4-5 now expect the foreign date's row to carry the ffilled true-month
  score (per Design step 6) and specifically NOT the spurious next-bucket
  value, consistent with the existing #202 regression test that test 6
  requires unmodified. Nothing else changed in this round; reviews #1-#2's
  folds were already confirmed in your review #3.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #4 (Codex, 2026-08-25)

Findings:

- Review #3's blocker is folded cleanly. Tests 4-5 now require 2024-06-30 to
  carry the ffilled true-June score while explicitly rejecting the spurious
  next-bucket value. That agrees with Design step 6 and with the existing #202
  regression test that must remain unmodified.
- The v4 diff is limited to that acceptance correction, the status bump, and
  this re-review request. Reviews #1-#2's already-confirmed design, ownership,
  guardrail, and test-contract corrections remain intact.
- No correctness gap, missing acceptance criterion, scope conflict, or
  layer-boundary violation remains that would block implementation.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-25)

Repo access assumed. The spec at
issues/203-fix-interior-month-lbp-anchor/spec.md is the source of truth.
Emphasis: the two existing tests named in Tests point 8 are the ONLY existing
tests you may modify (deliberately, per the spec); if any other test conflicts,
stop and raise it in this hand-off.md rather than adjusting it. Your completion
bar is spec tests 1-10 plus the gates below; the post-implementation validation
block is session-side and not yours.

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

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch fix/interior-month-lbp-anchor (already created;
  the issue folder is its first commit). Commit your implementation there with
  a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-25)

Implemented the approved v4 spec on `fix/interior-month-lbp-anchor`.

Changes:

- D/M/ME LBP now forms monthly values from `trading_calendar` rows, relabels
  every BME bucket to its last canonical row, and drops cross-month fallback
  buckets with the generalized #202 same-month guard.
- Added synthetic coverage for Memorial Day, Good Friday, a clean-calendar
  foreign weekend row, the full-index fallback, sparse-calendar no-early-
  exposure with a trailing-NaN column, and the ME-source early-return pin.
- Deliberately revised only the two existing tests authorized by spec point 8;
  all other existing tests were left unchanged.
- Updated the Indicator layer documentation and added the #203 decision
  addendum, including the scoped relationship to #202 and #226.

Verification:

- Focused indicator suite: `69 passed`.
- Full requested suite: `2139 passed, 1 skipped` (`python -m pytest tests/ -q`).
- CI-exact suite: `2167 passed, 1 skipped` (`python -m pytest -q`).
- Runtime CLI: `.venv\Scripts\tassall.exe TDM --set
  start_date=2024-01-01 --set end_date=2024-12-31` completed successfully and
  produced a Run Summary.
- `python -m ruff format .`: clean (`87 files left unchanged` on final pass).
- `python -m ruff check .`: passed.
- `python -m mypy src/`: passed (`50 source files`).
- Xenon gate: passed (`--max-absolute B --max-modules B --max-average A`);
  `_compute_period_perf` is B (7).
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- Issue-scoped `git diff --check`: passed.

Post-implementation parity, affected-month enumeration, verify sweep, and
baseline regeneration remain Matt/Claude-owned as specified and were not run.
