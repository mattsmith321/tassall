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

## Spec review #1 (Codex, 2026-08-28)

Findings:

- **Blocking - the specified `git mv custom_data data` does not produce the
  intended layout in the current worktree.** `data/` exists on disk and is
  empty (it is invisible to Git because it is ignored). `git mv -n custom_data
  data` reports renames to `data/custom_data/*.csv`, not `data/*.csv`. Revise
  the implementation sequence to verify that `data/` contains no files and
  either remove that empty directory before the directory rename or move the
  four tracked CSVs into the existing directory explicitly. Add an acceptance
  assertion that the tracked destinations are exactly `data/CASH.csv`,
  `data/CD.csv`, `data/CHECKING.csv`, and `data/SAVINGS.csv`, with no nested
  `data/custom_data/`. The four source CSVs are tracked, and the existing
  `SAVINGS.csv` history is present, so the history-preservation expectation is
  otherwise sound.

- **Blocking - removing the `data/` ignore rule leaves live documentation
  false outside the enumerated doc edits.** `docs/ARCHITECTURE.md:149` still
  describes `data/` as fetched/user-supplied data that is gitignored, and
  `docs/layers/market-data.md:448-449` still says deferred `data/custom/` files
  are gitignored. The spec includes the layer doc but omits that touchpoint,
  omits `docs/ARCHITECTURE.md` from scope/files, and its `custom_data`-only
  static check cannot catch either stale claim. Add the architecture file and
  these statements to the doc inventory, decide the future BYOD wording under
  the new tracked-root policy, and add a static/doc acceptance check for stale
  `data/`-is-gitignored language. The CLAUDE.md and docs/AGENTS.md triples are
  the only hard-rule occurrences, but they are not the only authoritative
  documentation affected.

- **Blocking acceptance gap - `tassall SAVINGS` alone does not prove that the
  renamed source file was read.** Fetcher can satisfy the run from
  `.tassall_cache/CUSTOM/SAVINGS.csv`. Require `--force-refresh` (or an
  equivalently isolated empty cache) for both engine and lab smoke runs so a
  successful run actually exercises `data/SAVINGS.csv`.

- The gitignore rationale should be made precise while revising the above.
  Current engine cache/output code does not write to or default beneath
  `data/`; it uses `.tassall_cache/` and `output/`. However, the spec's broader
  statement that "nothing defaults under `data/`" is false: the renamed
  `CustomSource` will itself default to `data`, and the optional user-source
  convention already reads `data/<KEY>`. The later paragraph acknowledges the
  latter. State the actual invariant - no engine runtime output writer targets
  `data/` - and retain the explicitly accepted consequence that optional
  in-place user-source files become visible as untracked files.

- The live `custom_data_dir` / `custom_data` inventory across source, tests,
  config, and current docs otherwise matches the spec: both contract fields,
  every config/registry/orchestrator/CLI pass-through, the `CustomSource`
  default and module prose, the listed test sites, `tassall.toml`, and the
  banking comment are accounted for. The acceptance grep will also require
  renaming the two test function names and related local variables, which is
  appropriate. No additional fixture or golden-string occurrence was found.

- The stale-key mechanism is correct: after the known-key rename,
  `_warn_unknown()` warns for `paths.custom_data_dir`, and `AppConfig` is built
  only from the new known field. A sibling #251 migration test is slightly
  clearer than extending the #246 PV/LZP removal test because this key is
  renamed rather than simply removed; it should assert the warning, absence of
  the old attribute, and fallback of `data_dir` to `Path("data")`. This is not
  a blocker if the existing test is instead renamed and extended with the same
  assertions.

- The scope leaves `private_dir` and its plumbing untouched, so it does not
  pre-empt #252. No layer-boundary or registry-key conflict was found.

NO-GO (fix the move sequence, authoritative-doc inventory, and cache-proof runtime acceptance before implementation)

## Spec-review request #2 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/251-mod-data-dir-rename/spec.md (on branch
mod/data-dir-rename, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All findings were
accepted; what changed in v2:
- Move sequence corrected: assert data/ contains no files, remove the empty
  ignored directory, then git mv (the bare mv would have nested into
  data/custom_data/); acceptance now asserts the four exact tracked
  destinations with no nested dir.
- Doc inventory extended: docs/ARCHITECTURE.md repo-tree line (~149) and the
  market-data.md deferred BYOD/BYOT bullet (~448) added with tracked-root
  rewording; new stale-language acceptance check greps the live doc surface
  for data/-gitignored claims.
- Runtime acceptance runs now use --force-refresh on both roots so a cache
  hit cannot mask the renamed file.
- The gitignore rationale states the precise invariant (no engine runtime
  output writer targets data/; readers DO default there - CustomSource and
  the user-sources convention - which is why the dir becomes tracked); the
  Goal/Scope phrasing aligned to it.
- Stale-key coverage decided as a sibling test asserting the warning, old
  attribute absence, and data_dir default fallback; test function/variable
  names carrying custom_data rename so the acceptance grep runs clean.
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

- **Blocking - the engine move fold is correct, but the lab move still has
  the same nesting defect.** V2 says the lab's four CSVs join the existing
  `data/` beside `PV/`, `LZP/`, and `scraped/`, yet both Scope and
  Implementation still prescribe `git mv custom_data data`. Because that
  destination already exists and is non-empty, the command produces
  `data/custom_data/*.csv`, not `data/*.csv`; the lab cannot use the engine's
  remove-empty-destination sequence. Specify moving the four tracked CSVs
  directly into the existing lab `data/`, then removing the empty
  `custom_data/`, and add the lab equivalent of the exact-destinations/no-
  nested-directory assertion. No lab contents were inspected; this follows
  directly from the layout stated in the spec.

- **Blocking - the authoritative-doc inventory is still incomplete.** In
  addition to the two passages added in v2, `docs/ARCHITECTURE.md:432` still
  assigns deferred BYOD/BYOT files to `data/custom/`, and
  `docs/layers/market-data.md:333` says force-refresh never touches
  `data/custom/`. V2 itself declares that path stale and replaces the future
  convention with user-source `data/<KEY>`, so leaving these passages would
  make the architecture summary disagree with the authoritative layer doc and
  retain a misleading obsolete source path in the cache section. Add both
  touchpoints to Docs and Files. Also add a direct live-surface check for
  `data/custom/`; neither the `custom_data` check nor the gitignored-language
  patterns catch occurrences that do not mention `gitignored`.

- The engine-side correction otherwise folds cleanly. The current ignored
  `data/` has zero entries, and the specified verify-empty, remove, then
  directory-rename sequence avoids `data/custom_data/`; the exact four-file
  acceptance assertion closes the layout check. Implementation should treat
  "empty" as no entries (including hidden entries), not merely no regular
  files, before removal.

- The revised invariant is consistent with current code: engine runtime
  writes target `.tassall_cache/` and `output/`, while CUSTOM and optional
  user-source readers may resolve under `data/`. The no-carve consequence is
  explicit, and the two hard-rule occurrences remain correctly scoped for
  update.

- The `--force-refresh` engine/lab smoke criteria now exercise the source
  instead of allowing a CUSTOM cache hit to mask a bad rename. The sibling
  stale-key test is also specified with the required warning, removed-attribute,
  and new-default assertions. The code/test rename inventory remains complete,
  and `private_dir` remains untouched for #252.

NO-GO (correct the lab move and include every live `data/custom/` documentation reference and check)

## Spec-review request #3 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/251-mod-data-dir-rename/spec.md (on branch
mod/data-dir-rename, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. Both blockers were
accepted; what changed in v3:
- Lab move corrected for its non-empty data/: the four CSVs move
  individually into the existing directory (`git mv custom_data/*.csv
  data/`), then the empty custom_data/ is removed; a lab exact-destinations
  assertion added (acceptance 8). The engine sequence gains the
  no-entries-at-all (incl. hidden) emptiness bar before removal.
- Doc inventory extended with the two further data/custom passages
  (ARCHITECTURE.md ~432 deferred BYOD bullet; market-data.md ~333
  cache-section force-refresh line), and the stale-language acceptance check
  now includes a direct grep for data/custom over the live doc surface.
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

## Spec review #3 (Codex, 2026-08-28)

Findings:

- **Blocking - the corrected lab move command is not executable under the
  repository's Windows/PowerShell workflow.** `git mv -n
  'custom_data/*.csv' data/` fails with `fatal: bad source,
  source=custom_data/*.csv`; PowerShell passes the wildcard literally and
  `git mv` does not expand it. Use explicit sources instead, for example
  `git mv custom_data/CASH.csv custom_data/CD.csv
  custom_data/CHECKING.csv custom_data/SAVINGS.csv data/`. The equivalent
  dry-run resolves exactly to the four intended `data/*.csv` destinations.
  Update Scope and the lab sequence to state the executable command.

- **Blocking consistency cleanup - the spec header still advertises the
  original bad lab command.** The `Files` summary at line 10 still says lab
  `git mv custom_data data`, which contradicts the non-empty-destination
  correction in Scope and would create `data/custom_data/`. Replace that
  shorthand with the explicit per-file move description/command above.

- The engine Implementation summary still says assert `data/` is
  "file-empty", while the corrected Scope requires no entries of any kind,
  including hidden entries and directories. Although "per the Scope
  sequence" points to the stronger rule, make the parenthetical agree so the
  requested fold is unambiguous.

- The documentation fold is now complete: all four live `data/custom/`
  passages are enumerated, the architecture and layer-doc conventions are
  aligned, and the direct stale-path check will catch them independently of
  the gitignored-language check. The earlier invariant, force-refresh smoke,
  stale-key test, engine layout/history assertions, and #252 boundary remain
  sound.

NO-GO (replace the non-expanding lab wildcard and remove the remaining contradictory move/emptiness summaries)

## Spec-review request #4 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/251-mod-data-dir-rename/spec.md (on branch
mod/data-dir-rename, now at draft v4).
Scrutinize especially:
This is a re-review to confirm review #3 folded cleanly. All three items were
accepted; what changed in v4 (wording/executable-command fixes only):
- The lab move is now the explicit per-file command (git mv
  custom_data/CASH.csv custom_data/CD.csv custom_data/CHECKING.csv
  custom_data/SAVINGS.csv data/) with the PowerShell no-glob rationale;
  the header Files line no longer advertises the old directory-rename
  shorthand for the lab.
- The engine Implementation parenthetical now matches Scope's emptiness bar
  (no entries of any kind, including hidden).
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

## Spec review #4 (Codex, 2026-08-28)

Findings:

- No blocking findings. The v4 lab command is executable in PowerShell:
  `git mv -n custom_data/CASH.csv custom_data/CD.csv
  custom_data/CHECKING.csv custom_data/SAVINGS.csv data/` succeeds and maps
  exactly to the four intended `data/*.csv` destinations. The header no
  longer advertises the directory rename for the non-empty lab destination.

- The engine Scope and Implementation now consistently require `data/` to
  have no entries of any kind, including hidden entries, before removing it
  and renaming `custom_data/`. The current engine `data/` has zero entries,
  and the exact-destination/no-nested-directory acceptance check remains in
  place.

- All earlier review findings remain cleanly folded: the code and test rename
  inventory is complete; the stale key is warned and ignored with focused
  coverage; force-refresh prevents cached smoke-test false positives; all
  four live `data/custom/` doc passages are in scope with a direct stale-path
  check; and the runtime-writer invariant accurately supports the gitignore
  change.

- The change preserves the `CUSTOM` registry contract and layer boundaries,
  updates the authoritative documentation and decision log, and leaves
  `private_dir` untouched for #252. The acceptance criteria are sufficient
  for implementation and verification.

GO (ready to implement as specced)

## Implementation note (Claude, 2026-08-28)

Spec GO v4 (re-review #4 clean). Implementer per the issue Plan: Claude
direct (lab follow-through outside the Codex protocol). No Codex implement
request follows. Lab push gated on Matt's go.

## Implementation report (Claude, 2026-08-28)

Implemented per spec GO v4, all acceptance criteria green.

- Engine: data/ verified zero entries, rmdir, git mv custom_data data
  (exactly the four data/*.csv renames, no nesting). Full rename applied
  (config/contracts/registry/custom_source/orchestrator/cli/toml);
  .gitignore drops the blanket data/ line; CLAUDE.md + AGENTS.md hard-rule
  triples updated; docs updated incl. all four data/custom passages
  (ARCHITECTURE tree line + BYOD bullet, market-data BYOD bullet +
  cache-section line); banking.ini comment; USAGE surface gains data_dir +
  extended migration note; DECISIONS addendum. Tests renamed globally +
  sibling stale-key test (warning, old-attribute absence, default
  fallback).
- Verification: suite 2205 green; ruff/mypy/xenon/pip-audit green (one
  formatting fix folded); no-key `tassall SAVINGS --force-refresh` resolves
  data/SAVINGS.csv from the engine root; git log --follow traces
  data/SAVINGS.csv to its #72 origin; tracked destinations exactly the four
  data/*.csv; custom_data live-surface grep returns only the prescribed
  migration mentions; data-gitignored grep returns only true statements;
  data/custom grep empty.
- Lab: explicit per-file git mv of the four CSVs into the existing data/
  (beside PV/, LZP/, scraped/ - no nesting), custom_data/ removed,
  tassall.toml data_dir = "data", CLAUDE.md layout line; SAVINGS
  --force-refresh with a cleared CUSTOM cache + MJS byte-identical smoke;
  pushed (lab main 7868c62).

One implementation slip fixed in-flight: the first insertion of the
stale-key test broke a string literal (caught immediately by collection);
corrected before any commit.
