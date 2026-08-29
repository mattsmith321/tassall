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
