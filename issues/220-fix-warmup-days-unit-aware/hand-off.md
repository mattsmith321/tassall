# Hand-off log - #220 warmup_days unit-aware warmup span

## Spec-review request #1 (Claude, 2026-08-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/220-fix-warmup-days-unit-aware/spec.md (on branch
fix/warmup-days-unit-aware, its first commit).
Scrutinize especially:
- The `contracts.py` field rename `warmup_periods` -> `warmup_days`. This is a
  single-file-dataclass hard-rule area. Audit that EVERY reader is caught: cache
  key (market_data.py:87), `_warmup_start`, both Model Store derivation branches
  and the LBP-override recompute path (orchestrator.py:1310), the override guard
  (orchestrator.py:1155), and all test fixtures. Any missed reader is a bug.
- The generous calendar-day conversions (`M -> (length+1)*31`,
  `D -> ceil((length+1)*7/5)+7`). Confirm the claim that over-fetching leading
  history is results-neutral (indicator first-valid depends on data availability
  + lookback; Simulation truncates to start_date), and that the `ME`/`M` case
  keeps its exact effective start (403 days >= today's 13-month reach). Flag any
  path where extra leading history could leak into a live-window value or a
  metric.
- Making `warmup_days` non-overridable. Today `warmup_periods` was accepted as a
  standalone `--set` override; verify the spec's plan to reject `warmup_days`
  lands where flat override keys are actually validated, and that removing the
  conflict guard cannot leave a hole.
- Interaction with the fix-178 leading-gap warning: confirm the new sizing does
  not mask a genuine too-short-data shortfall.
- Whether this fix legitimately closes the DECISIONS.md:1467 "Known limitation
  (deferred)" note (per-universe warmup under-computation), or whether that note
  is about something the spec does not actually cover.
- The daily-unit under-fetch correction: is it truly in scope / desirable here,
  or scope creep that should be split? Check which existing daily-model tests
  assert exact windows and would need updating.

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
