# Hand-off log - #280 constrain model names at Model Store load

## Spec-review request #1 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/280-mod-model-name-constraints/spec.md (on branch
mod/model-name-constraints, its first commit).
Scrutinize especially:
- The placement claim: that every load path (CLI bare-name resolution,
  file:section targets, batch expansion, recursive MODEL|Section constituent
  loads) funnels through `_hydrate`, so the single guard covers them all. Check
  for any path that builds or names a Model without passing through `_hydrate`
  (sweeps/overrides, `raw_verify_values`, anything in the orchestrator or CLI).
- Whether rejecting these names at load can break any legitimate existing
  usage the review sweep missed (engine `configs/*.ini`, lab catalog, test
  fixtures, defaults.ini interactions - e.g. a DEFAULT section or special
  sections like BACKFILLS/RISK_FREE reaching `_hydrate`).
- The deliberate minimalism: the spec rejects only leading `=` and
  leading/trailing whitespace. Confirm nothing else in the #277 identity
  surfaces (xlsxwriter write() dispatch rules) makes another character class an
  equally hard failure that belongs in this same minimal set.
- The constituent-path test (case 5): that the recursive reference load really
  surfaces the constituent's ModelError rather than wrapping or swallowing it.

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
