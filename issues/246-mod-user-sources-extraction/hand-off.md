# Hand-off log - #246 user-sources extraction

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/246-mod-user-sources-extraction/spec.md (on branch
mod/user-sources-extraction, its first commit).
Scrutinize especially:
- The config-surface strip: verify against current code that every
  pv_dir/lzp_dir touchpoint is enumerated (config.py defaults/keys/loads,
  AppConfig AND OrchestratorConfig in contracts.py, orchestrator params/attrs
  and both build_registry call sites plus OrchestratorConfig
  construction/consumption, both cli.py pass-through sites, root
  tassall.toml) and that nothing else consumes those fields.
- The unknown-TOML-key claim: what load_app_config() actually does with a
  pv_dir key left in a user's tassall.toml after the fields are gone -
  tolerated or error - and whether the spec's stance matches.
- The engine test plan: with the package uninstalled as CI's normal state,
  do any OTHER tests than the enumerated ones import or depend on the
  private package or the removed fields (the spec claims only
  test_private_sources.py and test_registry.py import the package, and
  test_config.py/test_orchestrator.py/CLI tests touch the fields - verify).
- The seam rewrite: the narrow ModuleNotFoundError guard against the new
  top-level module name, and whether a fake-module injection strategy for
  the installed path is sound under pytest.
- The lab-side design (key-driven convention, CWD defaults, env override):
  internal consistency and whether anything in it secretly requires engine
  plumbing (cache, INI tokens, riskfree PV mapping in the lab catalog).
- Sequencing/interaction with #251 (custom_data -> data) and #252
  (private_dir removal): nothing here should pre-empt or conflict with them.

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
