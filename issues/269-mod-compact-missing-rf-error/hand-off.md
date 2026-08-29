# Hand-off log - #269 compact the missing-risk-free-periods error message

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/269-mod-compact-missing-rf-error/spec.md (on branch
mod/compact-missing-rf-error, its first commit).
Scrutinize especially:
- The ordering assumption in Design 1: `missing` comes from
  `rf_returns.index[rf_returns.isna()]` after a reindex to
  `result.portfolio_value.index` - confirm that index is always ascending in
  practice so `missing[0]` / `missing[-1]` are genuinely first/last, or flag
  if the spec needs an explicit sort.
- Message-continuity blast radius: anything else in src/ or tests/ that
  matches on the old full-list message shape beyond the one guard test the
  spec names.
- The caplog test plan: the logger is `tassall.analytics` (analytics.py:82);
  confirm the DEBUG assertion works under the suite's logging configuration
  (propagation not disabled anywhere).
- The acceptance criterion about a real CLI trigger: given companion #268 may
  remove the shelf-model trigger, judge whether the spec's fallback (unit-level
  demonstration noted in the hand-off) is defensible or should be tightened.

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

## Spec review #1 (Codex, 2026-08-29)

- No blocking findings.
- Ordering assumption confirmed for the production pipeline. `reindex()` preserves
  the target order, so `rf_returns` follows `result.portfolio_value.index`.
  Simulation builds that series from `period_returns`, which preserves the live
  allocation-weight index; the intervening truncation and edge-clipping operations
  filter or slice positionally without reordering. The originating market-data and
  resample indexes are ascending. Thus `missing[0]` and `missing[-1]` are the first
  and last missing dates in real runs, and an additional sort is unnecessary.
- Message-continuity search found no additional blast radius. The exact old prefix
  occurs only in `analytics.py` and this spec, and the only test assertion against
  the guard is `test_rf_nan_raises` with the retained `"missing periods"` phrase.
- The caplog plan is sound. `tassall.analytics` is a normal module logger with
  default propagation, repository logging config only configures the root logger,
  and no suite configuration disables propagation. Existing Analytics tests already
  capture INFO and WARNING records from this same logger via `caplog.at_level(...)`;
  `logging` is already imported in the test module.
- The CLI fallback is proportionate. The exception text flows unchanged through
  `_build_failure_record(..., str(exc))`, `_render_run_completion()`, and
  `_print_summary_block()`, and generic orchestrator tests cover both output sinks.
  If #268 removes the naturally reachable shelf-model trigger, the specified exact
  unit-level exception/log demonstration plus those existing plumbing tests is
  sufficient; a synthetic persistent model/data fixture would add unrelated scope.
- The planned code and documentation edits stay within Analytics message hygiene,
  preserve the `ValueError` behavior and layer boundaries, and follow the existing
  #65 exception-detail-at-DEBUG precedent.

GO

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at issues/269-mod-compact-missing-rf-error/spec.md
is the source of truth.
Single commit, no tiers. Remember the doc sync in the same commit: the
docs/layers/analytics.md step 2 wording and the docs/DECISIONS.md addendum
(newest-first, dated 2026-08-29, no Status field, plain hyphens, do not edit
the old #65 entry). Spec review #1 confirmed no CLI-reachable trigger is
required: the unit-level exception/log demonstration is the accepted
acceptance path; note in your entry which demonstration you did.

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
- Work on the existing branch mod/compact-missing-rf-error (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-29)

- Changed the Analytics missing-risk-free guard to keep raising `ValueError`
  while reporting only the missing-period count and first/last dates.
- Added a self-describing DEBUG record with the model name and complete missing
  date list immediately before the raise.
- Extended `test_rf_nan_raises` with two non-adjacent gaps, exact compact-message
  coverage, rejection of the old `datetime.date` list representation in the
  exception, and exact full-list DEBUG coverage.
- Synced the Analytics layer pipeline documentation and added the #269 decision
  entry extending the 2026-07-22 concise-exception/DEBUG-detail precedent.
- Accepted missing-gap demonstration: focused unit test passed (`1 passed`) and
  directly exercised the compact exception plus full DEBUG record. No natural
  shelf-model CLI trigger was required per the approved review fallback.
- Runtime verification: `.venv\Scripts\tassall.exe TDM` completed successfully
  and printed the normal one-run summary.
- Full suite: `2254 passed, 1 skipped`.
- Gates: `ruff format .` completed; `ruff check .` passed; strict mypy passed
  for 46 source files; Xenon passed at absolute/module B and average A;
  pip-audit reported no known vulnerabilities; `git diff --check` passed.

Implementation complete and ready for review.
