# Hand-off log - #301 defensive selection cardinality

## Spec-review request #1 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/301-mod-defensive-cardinality/spec.md (on branch
mod/defensive-cardinality, its first commit).
Scrutinize especially:
- D4's claim that `_build_final_assets` needs only per-mask `.loc`
  assignments into leading columns: the current vectorized assignment
  (decisions.py:316/319) writes whole rows via `.to_numpy()`; check for
  dtype/shape traps when the source frame is narrower than the output and
  whether the None pre-fill actually survives partial-row assignment.
- D2's override-path validation seam: is `_validate_model_overrides`
  (orchestrator.py:1334) reached on EVERY path that can alter these two
  fields (--set, --sweep scalar projection per #300, batch/sweep workers),
  and is the hydration-side call placed where PORTFOLIO/ASSET models (which
  have no defensive universe but do carry the fields) still validate
  consistently? This seam is a spec-time extension of the agreed decision -
  challenge it if wrong or redundant.
- D7's assertion that both `_role_signal_col_names` call sites
  (excel.py:1258, 3215) have `universe` in scope and that no OTHER
  excel.py surface assumes symmetric `num_assets` width (hub tables,
  allocation summary, CF formulas from #279) - a missed consumer crashes or
  mislabels at TD != T.
- D6's gate switch: any other `num_assets == 1` semantics lurking outside
  analytics.py:344/377 (grep for `num_assets` consumers) that this spec
  fails to reclassify as offensive-width vs one-asset-at-a-time.
- The Tests section's byte/field-identical TDM acceptance claim: confirm no
  shelf config or fixture hydrates differently once `num_assets >= 1`
  validation lands (any 0-valued fixture would now fail).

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
