# Hand-off log - #70 tassall-lab inversion

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/70-chore-tassall-lab-inversion/spec.md (on branch
chore/tassall-lab-inversion, its first commit).
Scrutinize especially:
- The zero-engine-code claim: verify against current source that CWD-based
  tassall.toml discovery (src/tassall/config.py) and the private_dir exists()
  guard (src/tassall/model_store/model_store.py) really make the lab run root
  work with no code change, including cache/output path resolution and the
  CUSTOM source when custom_data_dir is absent from the lab tassall.toml.
- The lab tassall.toml in the spec: any engine behavior that breaks when
  private_dir / custom_data_dir keys are omitted rather than pointed at
  existing dirs.
- The "what deliberately does NOT change" list (.gitignore, root tassall.toml,
  configs/test/): anything that in fact must change for the in-place persona
  or the suite to keep working after the public-config cleanup.
- Acceptance criterion 2: whether `tassall TDM` from a cleaned public configs/
  can really run with no PV/LZP/private dependency (check what the example
  configs and defaults.ini reference).
- The privacy acceptance criterion: any way this branch's diff could leak
  private content given the migration mechanics described.
- pv-refresh skill relocation: whether deleting it engine-side breaks anything
  else in .claude/ or docs that references it.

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
