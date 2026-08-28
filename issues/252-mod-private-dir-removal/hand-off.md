# Hand-off log - #252 private-dir removal

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/252-mod-private-dir-removal/spec.md (on branch
mod/private-dir-removal, its first commit).
Scrutinize especially:
- The removal inventory vs current post-#251 code: every private_dir /
  configs/private touchpoint (config.py, both contracts dataclasses, the
  model_store scan machinery incl. _default_scan_files second parameter,
  _DEFAULT_PRIVATE_DIR, docstrings, error-string helper, and the
  _file_label "private" special case; orchestrator five-spot shape; BOTH
  cli.py sites - _create_orchestrator and the direct ModelStore
  construction - plus the --all help text; tassall.toml; .gitignore), and
  anything the table missed that the acceptance grep would catch.
- The test plan: which model_store tests exercise the private scan and
  whether deleting them loses any coverage that should be retained as
  config-dir-only variants; the _file_label test removal; the sibling
  stale-key test shape (no default-fallback assertion - the field ceases to
  exist).
- The hard-rule removals in CLAUDE.md and docs/AGENTS.md: exact sentence
  boundaries so surviving text stays coherent, and whether any other
  guardrail text references configs/private.
- The acceptance grep for `private` (case-insensitive) over the live
  surface: whether the listed allowed remainders are the right set, and
  whether docs/layers/model-store.md can genuinely be reworded with no
  present-tense private-scan claim while keeping its deferred items.
- The pure-removal constraint: nothing may change config_dir scan behavior
  (top-level-only), model resolution semantics, or contracts beyond the two
  field drops.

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
