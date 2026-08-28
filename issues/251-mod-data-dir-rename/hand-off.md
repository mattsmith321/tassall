# Hand-off log - #251 data-dir rename

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/251-mod-data-dir-rename/spec.md (on branch
mod/data-dir-rename, its first commit).
Scrutinize especially:
- The rename inventory: verify against current post-#246 code that every
  custom_data_dir / Path("custom_data") touchpoint is enumerated (config.py,
  both contracts dataclasses, build_registry, custom_source.py default and
  docstrings, orchestrator params/attrs/call/_worker_config/from_config, the
  one CLI pass-through, tassall.toml) and that nothing else references the
  old name or path.
- The gitignore claim: removing the blanket data/ line with no carve -
  confirm nothing engine-side still writes to or defaults under data/, and
  that the CLAUDE.md / docs/AGENTS.md hard-rule triples are the only
  guardrail texts needing the update.
- The test inventory: any test beyond the enumerated ones that pins the
  custom_data path or key (fixtures, docstrings, golden strings).
- The stale-key migration: the warn-and-ignore mechanism against the current
  loader, and whether extending the existing #246 stale-key test vs a
  sibling test is cleaner.
- The mv itself: 4 CSVs, history preservation expectation, and any interplay
  with the (empty) on-disk data/ dir state in a working tree that recently
  contained gitignored content.
- Sequencing: nothing here should pre-empt #252 (private_dir removal, next).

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
