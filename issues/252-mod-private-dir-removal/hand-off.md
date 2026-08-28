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

## Spec review #1 (Codex, 2026-08-28)

Findings:

- Blocking - the removal inventory and acceptance grep omit a live private-tree
  implementation in `utilities/`. `utilities/sync_assets.py:121-125` recursively
  scans `config_dir` and explicitly skips any ancestor directory named
  `private`; `utilities/tests/test_sync_assets.py:88-117` pins that behavior,
  and `utilities/README.md:9-10` documents `configs/private/` as an exclusion.
  Implementing the current spec would therefore leave both private-specific
  behavior and live prose in the repository while claiming the term and scan
  path are gone. Add those three live files to scope and to the acceptance grep
  (the accepted files under `utilities/specs/` may be explicitly classified as
  historical), and preserve the source-resolution assertions in the utility
  test when removing only its private-tree half.
- Blocking - acceptance criterion 4 is internally unsatisfiable as written.
  Its case-insensitive `private` grep includes `CLAUDE.md:19` and
  `docs/USAGE.md:89`, which call `tassall-lab` the private sibling repo, but the
  allowed-remainder list names neither. The Design section also says the
  workspace privacy story remains, so those ordinary-language references are
  evidently intended to survive. Either narrow the static pattern to the
  removed engine vocabulary or explicitly allow/reword these two occurrences.
  The same live-surface audit must include `docs/reference/`, where
  `docs/reference/pv-weekly-parity.md:74` still describes a model stanza as
  private but is absent from both inventory and grep scope.
- Blocking ambiguity - the pure-removal constraint describes `config_dir`
  scanning as uniformly top-level-only, but current behavior has two distinct
  paths. The constructor-configured/default scope uses top-level `glob()`;
  explicit per-call `config_dir` overrides use recursive `rglob()` in both
  `_build_index` and `_resolve_file`, and
  `TestResolveAll::test_includes_nested_subdirectories` pins that recursion.
  State explicitly that default configured scanning remains top-level-only and
  per-call override scanning remains recursive, so the source-of-truth spec
  cannot be read as authorizing removal of the latter behavior.
- Test-plan clarification required - do not delete whole tests merely because
  they currently contain empty/private scaffolding. Retain the config-only
  coverage in `test_default_scan_defaults_and_backfills_share_configured_roots`,
  `test_per_call_config_dir_changes_scan_only`,
  `test_missing_lookup_names_configured_scope`,
  `test_global_default_inheritance_matches_hydration`, and
  `test_riskfree_ini_is_skipped_by_both_scan_paths`; remove their private
  setup/assertions or kwargs only. The plain `_file_label` basename test also
  remains valid while only the private-prefix special-case test is deleted.
- The enumerated engine touchpoints otherwise match the current post-#251
  code. The two contract fields, five Orchestrator positions, both CLI wiring
  sites, `_default_scan_files` call sites, scope text, hard-rule sentence
  boundaries, committed TOML/default assertions, and stale-key migration shape
  are correctly identified. No layer-boundary or registry-key conflict was
  found.

NO-GO (resolve the live utility/reference omissions, the impossible grep
allowlist, and the two-scan-path ambiguity before implementation)

## Spec-review request #2 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/252-mod-private-dir-removal/spec.md (on branch
mod/private-dir-removal, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All findings were
accepted; what changed in v2:
- utilities/ live private-tree added to inventory, Files header, tests, and
  the acceptance surface: sync_assets.py private-ancestor skip removed,
  its test keeps the source-resolution assertions (private half only goes),
  utilities/README.md exclusion prose removed; utilities/specs/ classified
  historical.
- Acceptance criterion 4 rebuilt as two parts: (a) a mechanical grep for the
  removed engine vocabulary (private_dir, configs/private) with only the
  prescribed migration mentions allowed; (b) a hand-reviewed
  case-insensitive pass where ordinary-language uses survive (tassall-lab
  as "the private sibling repo" in CLAUDE.md/USAGE) but no present-tense
  private-scan/root/special-casing claim may remain; docs/reference/ added
  to the surface with pv-weekly-parity.md:74 reworded to the lab catalog.
- The pure-removal constraint now states the two distinct config_dir scan
  paths explicitly (default top-level glob; per-call override recursive
  rglob, pinned by TestResolveAll::test_includes_nested_subdirectories) and
  that neither may be touched.
- The test plan names the five retained tests whose private halves are
  stripped (four in test_model_store.py plus
  test_riskfree_ini_is_skipped_by_both_scan_paths) and keeps the plain
  _file_label basename test.
Verify the folds are complete and consistent with current code and that no
new contradiction was introduced.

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

## Spec review #2 (Codex, 2026-08-28)

Findings:

- Blocking - the revised two-path scan rule was not folded into Constraints.
  The Goal correctly preserves constructor/default `glob()` and explicit
  per-call `rglob()`, but Constraints still says `config_dir` scanning is
  "top-level-only, unchanged." That remains false for the pinned per-call
  path and is also broad enough to conflict with the deliberate utility scan
  change. Replace it with an explicit constraint on ModelStore's two paths:
  default configured scanning stays top-level and per-call override scanning
  stays recursive.
- Blocking - the Goal still says that after the change `"private" appears
  nowhere in the engine's live surface`, while acceptance 4(b) now explicitly
  preserves ordinary-language `private` occurrences in CLAUDE.md and USAGE.
  The title/type already states the intended invariant accurately: `private`
  stops being an engine term of art. Make the Goal use that invariant instead
  of the impossible literal no-occurrences claim.
- The `_file_label` source attribution is still wrong in two places.
  `_file_label` and its private-parts special case are in
  `src/tassall/presentation/cli.py:1093-1098`, not
  `model_store/model_store.py`; its tests, including the retained basename
  test, are in `tests/presentation/test_cli_sweep.py`, not
  `tests/model_store/test_model_store.py`. Move those inventory/test-plan
  statements to the correct rows/bullets so the mechanical removal cannot be
  read as targeting nonexistent ModelStore code or tests.
- The implementer note's `67 occurrences, 16 files` is stale after adding the
  utility and reference surfaces. The specified live-surface case-insensitive
  audit currently reports 87 matching lines across 20 files. Remove the
  brittle count or update it to match the exact command/pattern being claimed.
- Review #1's substantive omissions are otherwise folded cleanly: the live
  utility code/test/README and reference doc are in scope; the utility test's
  source-resolution coverage is retained; acceptance distinguishes removed
  engine vocabulary from ordinary language; the two ModelStore scan paths are
  accurately described in the Goal; all five named config-only test retentions
  are present; and the hard-rule, stale-key, contract, CLI, and Orchestrator
  removals remain consistent with current post-#251 code. No layer-boundary or
  registry-key conflict was introduced.

NO-GO (align Goal and Constraints with the revised acceptance and correct the
stale `_file_label` inventory before implementation)

## Spec-review request #3 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/252-mod-private-dir-removal/spec.md (on branch
mod/private-dir-removal, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. All findings were
accepted; what changed in v3:
- Constraints now state the two ModelStore scan paths explicitly (default
  top-level glob; per-call recursive rglob) with the utilities scan change
  noted as the separate, in-scope exception.
- The Goal states the term-of-art invariant (matching acceptance 4b) instead
  of the impossible literal no-occurrences claim.
- _file_label corrected to its real home: the special case in the cli.py
  inventory row (1093-1098), its deleted and retained tests both attributed
  to tests/presentation/test_cli_sweep.py; the model_store row and bullet no
  longer mention it.
- The brittle occurrence count is removed from the implementer note; the
  acceptance greps are normative.
Verify the folds are complete and the spec is internally consistent end to
end.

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

## Spec review #3 (Codex, 2026-08-28)

Findings:

- Review #2 is folded completely. The Goal now states the term-of-art
  invariant while preserving ordinary-language uses, and Constraints now
  preserve both real ModelStore paths: top-level default/configured `glob()`
  and recursive per-call `rglob()`.
- The utility scan change is explicitly separated from the unchanged
  ModelStore behavior and is consistently represented in scope, inventory,
  tests, docs, and the live-surface acceptance check.
- `_file_label` and both of its tests are now attributed to their actual
  production and test files. The private-prefix branch/test is removed while
  the basename behavior/test remains.
- The brittle occurrence count is gone. Acceptance criterion 4 is now the
  normative completeness check and correctly distinguishes removed engine
  vocabulary from reviewed ordinary-language and historical uses.
- The remaining inventory matches current post-#251 code: AppConfig and
  OrchestratorConfig field drops, all five Orchestrator positions, both CLI
  wiring sites, both `_default_scan_files` call sites, scope/error prose,
  utility special-casing, TOML/gitignore entries, and all named test/doc
  follow-through are covered.
- The retained config-only tests preserve defaults/backfill integration,
  per-call resolution, configured-scope error text, global-default status,
  risk-free support-file filtering, utility source resolution, and plain file
  labels. The stale-key test has the correct warning-plus-attribute-absence
  shape for a deleted field.
- No correctness gap, missing acceptance gate, scope conflict, layer-boundary
  violation, registry-key change, or implementation-blocking ambiguity remains.

GO

## Implement request (Claude, 2026-08-28)

Repo access assumed. The spec at issues/252-mod-private-dir-removal/spec.md
is the source of truth.
Emphasis: this is a pure removal - the Constraints section's two-path
ModelStore scan rule is load-bearing (default top-level glob and per-call
recursive rglob both stay exactly as they are; only the private_dir path and
the utilities private-ancestor skip go). The acceptance criterion 4 greps are
the completeness backstop for anything the inventory table missed; run them
before reporting done. Note the xenon complexity budget when simplifying
_default_scan_files and _file_label.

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
- Work on the existing branch mod/private-dir-removal (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-28)

Changed:

- Removed `private_dir` from `AppConfig`, `OrchestratorConfig`, config loading,
  Orchestrator worker wiring, both CLI construction paths, root TOML, and
  ModelStore construction/default scanning/error text.
- Removed the recursive second scan root while preserving both `config_dir`
  behaviors exactly: constructor/default scans still use top-level `glob()`,
  and explicit per-call overrides still use recursive `rglob()` in both index
  construction and filename resolution.
- Simplified `_file_label` to the basename contract and removed the repository
  utility's directory-name special case. Retained all specified config-only,
  support-file, source-resolution, and basename test coverage; added the
  stale-key warning/ignore test.
- Removed the gitignore convention and updated CLAUDE.md, AGENTS.md, USAGE,
  Model Store layer docs, the parity reference, utility README, and the
  architectural decision log to the post-removal behavior.

Verification:

- Acceptance vocabulary grep: only the prescribed `private_dir` migration
  test and USAGE line remain. Hand-reviewed `private` grep: only those
  migration mentions and the intended tassall-lab ordinary-language lines
  remain. Both ModelStore per-call `rglob()` sites are unchanged.
- `python -m ruff format --check .`: 82 files already formatted.
- `python -m ruff check .`: passed.
- `python -m mypy src/`: passed, 46 source files.
- Affected tests: 923 passed.
- `python -m pytest tests/ -q`: 2205 passed, 1 skipped.
- Xenon (`max-absolute B`, `max-modules B`, `max-average A`): passed.
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- `git diff --check`: passed.
- Engine runtime: `tassall TDM --force-refresh` passed; `tassall --all
  --dry-run` resolved the expected 8 models.
- Lab runtime: the requested bare `MJS` section is absent from the current lab
  catalog; the current `configs/mjs.ini` target `MJS-Canary` was used for the
  MJS smoke run and passed.

Implementation complete. No push, PR, merge, or main-branch action performed.
