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

## Spec review #1 (Codex, 2026-08-28)

Findings:

- Blocking - the lab CUSTOM-data design is internally inconsistent and would
  break part of the copied catalog. The spec seeds `tassall-lab/configs/` from
  all public working-tree configs, which includes `configs/banking.ini` and its
  four `CUSTOM|` models. Their CSVs are tracked engine assets under
  `custom_data/`. The proposed lab layout has no `custom_data/`, the lab
  `tassall.toml` omits `custom_data_dir` (therefore resolving it to
  `tassall-lab/custom_data`), and the migration inventory does not include
  those files. The note about moving CSVs found by a `CUSTOM|` scan is not a
  safe resolution: moving tracked public CSVs would break the in-place persona.
  Specify that the required tracked CSVs are copied into a declared lab
  `custom_data/` layout (or give `custom_data_dir` another explicit lab-local
  path), while the engine copies remain, and add a CUSTOM-backed lab acceptance
  run or equivalent file-resolution check.

- Blocking - acceptance criterion 2 is not achievable from the currently
  described public-config cleanup. The current effective `TDM` source is
  `TIINGO`, not YF. More importantly, Model Store hydrates the current TDM roles
  as `SPY>VFINX>LZP|SPY`, `VEU>VGTSX>LZP|VEU`,
  `BND>VBMFX>LZP|BND`, risk-free
  `BIL>FRED|DTB3>LZP|BIL`, and benchmark
  `SPY>VFINX>LZP|SPY`. `Fetcher.fetch()` recursively fetches every configured
  tail before Market Data windows the result, so choosing a later start date
  does not remove the LZP dependency. The spec leaves the exact cleaned TDM and
  defaults edits to live adjudication, but it must at least prescribe the
  behavior needed by this acceptance criterion: make TDM's effective bare
  source YF and suppress or otherwise remove LZP-bearing registry tails for
  every collected universe/reference role, including risk-free and benchmark,
  without damaging the backfill examples that intentionally retain them. Add a
  dry-run/model-hydration assertion that the resolved TDM graph contains no PV
  or LZP nodes, followed by the real CLI run.

- Blocking - deleting `.claude/skills/pv-refresh/` leaves a tracked dangling
  engine-side reference. `.claude/settings.json` still allows
  `Bash(bash .claude/skills/pv-refresh/save_and_pace.sh:*)`, but that settings
  file is absent from the tassall-side scope and Files list. Add it and remove
  the stale permission. Also make removal of the `/pv-refresh` instruction in
  the public `configs/assets.ini` cleanup explicit if that comment remains
  after adjudication. `docs/notes.md` has another reference, but its planned
  retirement or lab migration can resolve that one. No other active `.claude/`
  skill depends on `pv-refresh`; historical specs need not be rewritten.

- Confirmed - the core zero-engine-code claim is correct. `load_app_config()`
  discovers only `Path("tassall.toml")` in the process CWD and preserves
  relative paths; the CLI injects the configured config, cache, output, PV,
  LZP, and CUSTOM paths. Model Store checks `private_dir.exists()` before its
  recursive scan. Constructing the CUSTOM, PV, and LZP adapters does not require
  their directories to exist; missing data fails only if a model actually
  fetches from that source. Thus omission of `private_dir` is safe for the lab,
  and omission of `custom_data_dir` is safe only after the first blocking item
  is resolved.

- Confirmed - `.gitignore`, root `tassall.toml`, and `configs/test/` need not
  change for the inversion itself. Keeping `data/`, `output/`, and
  `configs/private/` ignored preserves the in-place persona, and the unchanged
  root app config preserves current engine-root behavior. No layer behavior or
  boundary changes are implied, so no `docs/layers/*.md` edit is required.

- Acceptance/privacy gap - the current committed branch diff contains only the
  issue artifacts and no `configs/private/` or `data/custom/` path, but final
  criterion 6 is too narrow to catch private text accidentally pasted into a
  normally tracked config or document during cleanup. Require a final human
  review of the complete tassall diff for personal model/research content, in
  addition to the path check. Because ignored source assets have no public-repo
  recovery history and their contents may not be read in-session, add a
  migration manifest check based on names, counts, sizes, or hashes before
  deleting source copies, and verify the lab commit contains the complete
  inventory.

- Workflow gap - Tier 1 performs two outward mutations, private GitHub repo
  creation and a lab push. State explicitly that both wait for Matt's go, as
  required by the repository workflow. This can coexist with the interactive
  adjudication already required by the spec.

NO-GO (resolve the CUSTOM-data layout, make the YF/no-LZP TDM configuration explicit, and remove all active engine-side `pv-refresh` references).

## Spec-review request #2 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/70-chore-tassall-lab-inversion/spec.md (on branch
chore/tassall-lab-inversion, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All findings were
accepted; what changed in v2:
- Lab layout gains custom_data/ (copies of the tracked engine CSVs; engine
  copies stay), lab tassall.toml now declares custom_data_dir, and a
  CUSTOM-backed lab acceptance run was added (criterion 1).
- New Design section "Public examples run YF-only": designated example models
  (TDM + one CUSTOM banking model) must hydrate with no PV/LZP/TIINGO/FRED
  nodes, via the trailing-> suppression token or YF-only inline chains;
  riskfree.ini goes YF-only; backfills.ini registry chains stay untouched;
  acceptance criterion 2 rewritten as hydration assertion + real no-key runs.
- pv-refresh removal now includes the stale .claude/settings.json permission
  and the assets.ini /pv-refresh comment; settings.json added to scope/Files.
- Privacy criterion split into path check + Matt's full-diff human review;
  new criterion 7 requires a migration manifest (names/counts/sizes/hashes)
  verified against the lab commit before engine-side source copies are
  deleted.
- Tier 1's outward mutations (gh repo create, lab push) now explicitly wait
  for Matt's go.
Verify each fold is complete and consistent with the current code, and that no
new contradiction was introduced (in particular: the YF-only mechanism against
the ticker grammar in model_store.py, and the custom_data duplication against
the in-place persona guarantees).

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

- Blocking - the prescribed `configs/riskfree.ini` example is invalid under
  the current registry grammar. `RiskFreeRegistry._validate_mapping()` rejects
  a source prefix on the primary mapping value, and the existing test suite
  explicitly treats `YF = YF|BIL` as invalid. The source is supplied by the
  mapping key and `_rewrite_riskfree_token()` adds it during hydration. To
  suppress the backfill registry while remaining YF-only, the file entry must
  be `YF = BIL>`, not the spec's example `YF|BIL>`. Correct the prescription
  and its config comment so implementation does not fail at Model Store
  construction.

- Blocking - the no-key designated-model graph still has no prescribed
  solution for inflation. `MarketData._collect_configs()` always collects
  `model.inflation_ticker`, but the spec's "every collected role" list omits
  both `model.tickers` and inflation, and the current global default is the
  explicit `FRED|CPIAUCSL>FRED|CPIAUCNS` chain. With `FRED_API_KEY` unset,
  `build_registry()` omits FRED and Fetcher fails on the missing registry key;
  the narrow nominal fallback catches only `FileNotFoundError`, not that
  missing-source failure. Therefore the required real no-key TDM and banking
  runs cannot succeed merely by cleaning universe, risk-free, and benchmark
  nodes. Specify a semantically acceptable no-key inflation configuration for
  each designated example (or deliberately revise the no-FRED/no-key bar),
  include `model.tickers` and `inflation_ticker` in the enumerated roles, and
  require the hydration assertion to traverse them and all recursive tails.

- Blocking - Tier 1 still contradicts the new migration-manifest safety gate.
  It says to **move** PV/LZP data before recording the manifest and before the
  lab commit exists, while criterion 7 requires the manifest to be verified
  against that lab commit before any engine-side source copy is deleted.
  Change Tier 1 to copy PV/LZP into the lab, create the lab commit, verify the
  source-versus-commit manifest, and only then remove the engine copies in
  Tier 3. The parity run must likewise be captured before deletion or performed
  while both copies still exist; as currently sequenced, Tier 2 cannot run the
  same private model from the original tassall paths after Tier 1 has moved its
  data away.

- Confirmed - the CUSTOM fold is complete and preserves both personas. The lab
  now declares and tracks `custom_data/`, copies the four tracked engine CSVs,
  points `custom_data_dir` at the lab-local copy, and leaves the public copies
  unchanged. The added CUSTOM-backed acceptance run exercises the corrected
  path.

- Confirmed - the `pv-refresh` fold is complete. The deletion now includes the
  stale `.claude/settings.json` permission and the active
  `configs/assets.ini` instruction, with `docs/notes.md` handled by its
  adjudicated disposition and historical audit references intentionally left
  untouched.

- Confirmed - the privacy review, migration inventory concept, and explicit-go
  gates are correctly added. The full-diff human review closes the tracked-path
  privacy gap, and both GitHub repo creation and lab push now wait for Matt's
  explicit approval.

- Test-strengthening note - run the no-key acceptance commands with an empty
  lab/public cache or `--force-refresh`; otherwise a populated cache weakens
  the fresh-clone claim. The recursive hydration assertion remains the primary
  proof that prohibited source nodes are absent.

- No engine or layer change is needed to resolve these findings. CWD app-config
  discovery, relative output/cache paths, the absent-private-dir scan guard,
  and the unchanged public `custom_data/`, `.gitignore`, root `tassall.toml`,
  and `configs/test/` remain consistent with the repository guardrails.

NO-GO (use the valid source-less risk-free mapping, resolve the always-collected inflation source for no-key runs, and copy/verify before deleting PV/LZP data).

## Spec-review request #3 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/70-chore-tassall-lab-inversion/spec.md (on branch
chore/tassall-lab-inversion, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. All findings were
accepted (the inflation resolution chose the review's revise-the-bar option,
per Matt); what changed in v3:
- riskfree.ini prescription corrected to the file's grammar: `YF = BIL>`
  (mapping key supplies the source; source-qualified values rejected by
  _rewrite_riskfree_token()).
- The behavior bar is now "no private sources, no optional market-data keys;
  the free FRED key is the one documented requirement". The public
  defaults.ini keeps the FRED|CPIAUCSL>FRED|CPIAUCNS inflation chain; FRED
  nodes are permitted in the inflation role only; the enumerated collected
  roles now include model.tickers and inflation_ticker, and the hydration
  assertion must traverse all roles and recursive tails. Acceptance runs use
  only FRED_API_KEY, with empty cache or --force-refresh. Making inflation
  optional/suppressible is recorded as deferred (Matt's likely future
  direction).
- Tier sequencing corrected: Tier 1 is copy-only (nothing moved or deleted);
  Tier 2 verifies manifest-vs-lab-commit and runs the parity spot-check while
  both copies exist; engine-side gitignored source deletion happens only in
  Tier 3 after that verification.
Verify each fold is complete and consistent with the current code, and that no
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

- Blocking - the hydration assertion still enumerates the Model roles
  incorrectly and can miss the exact TDM nodes it is meant to police. In the
  current contract, `model.tickers` is only the ASSET/PORTFOLIO traded list;
  TAA uses the separate `model.offensive_tickers`,
  `model.defensive_tickers`, and `model.possession_tickers` lists. Both the
  Design prescription and acceptance criterion 2 instead describe
  `model.tickers` as the offensive/defensive universe and omit the actual
  offensive and defensive fields. Correct both locations to require all seven
  roots: `tickers`, `offensive_tickers`, `defensive_tickers`,
  `possession_tickers`, `risk_free_ticker`, `benchmark_ticker`, and
  `inflation_ticker`, recursively traversing every root's backfill tail. Without
  that correction the assertion can pass while TDM still contains prohibited
  LZP/TIINGO nodes.

- Blocking consistency cleanup - two v2 phrases conflict with the accepted v3
  scope. The Constraints section still says migration "moves files" even
  though Tier 1 is now explicitly copy-only; change it to filesystem copying
  without reading private contents. The Stage-by-path constraint allows only
  the issue folder, docs, configs, and skill deletion, but the Design and Files
  list now also require `.claude/settings.json`; add that exact settings path to
  the allowed branch paths so the commit boundary does not forbid a required
  change.

- Confirmed - `YF = BIL>` is valid `RiskFreeRegistry` syntax. The source-less
  mapped value passes `_validate_mapping()`, `_rewrite_riskfree_token()` adds
  the YF source, and its trailing separator suppresses the LZP-bearing
  BackfillRegistry chain.

- Confirmed - the revised FRED bar matches current runtime behavior. Inflation
  remains the documented FRED-only exception, the required key is explicit,
  other FRED nodes are forbidden, and an empty cache or `--force-refresh`
  prevents cached data from weakening the runtime acceptance proof. Deferring
  optional inflation is appropriately outside this zero-engine-code issue.

- Confirmed - the migration sequence now satisfies the data-safety and parity
  requirements: Tier 1 copies only, Tier 2 verifies the lab commit and compares
  both still-present copies, and Tier 3 alone deletes the ignored engine-side
  originals after those gates pass.

- All review #1 folds remain sound: lab-local copied CUSTOM data preserves the
  in-place persona, active `pv-refresh` references are removed with the skill,
  privacy includes path and human full-diff checks, and outward GitHub actions
  wait for Matt's explicit go. No engine or layer change is needed.

NO-GO (enumerate the actual seven Model ticker/reference fields in the recursive assertion, and align the copy/stage constraints with v3).

## Spec-review request #4 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/70-chore-tassall-lab-inversion/spec.md (on branch
chore/tassall-lab-inversion, now at draft v4).
Scrutinize especially:
This is a re-review to confirm review #3 folded cleanly. Both blockers were
accepted; what changed in v4 (mechanical, no substantive-design change):
- The hydration-assertion role enumeration now names all seven Model
  ticker/reference roots (tickers, offensive_tickers, defensive_tickers,
  possession_tickers, risk_free_ticker, benchmark_ticker, inflation_ticker)
  in both the Design prescription and acceptance criterion 2, each traversed
  recursively through its backfill tail.
- The Constraints section now says migration copies (not moves) files without
  reading private contents, and the stage-by-path allowlist explicitly
  includes the .claude/skills/pv-refresh/ deletion and .claude/settings.json.
Verify the folds are complete and that no inconsistency remains anywhere in
the spec.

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

- No blocking findings. The review #3 role-enumeration fold is complete in both
  Design and acceptance criterion 2. The seven named roots match the `Model`
  contract and `MarketData._collect_configs()`: `tickers`,
  `offensive_tickers`, `defensive_tickers`, `possession_tickers`,
  `risk_free_ticker`, `benchmark_ticker`, and `inflation_ticker`. Requiring
  recursive traversal of each root's backfill tail closes the prior gap that
  could have missed TDM's actual universe chains.

- The YF/FRED prescription is consistent with current parsing and runtime
  behavior. `YF = BIL>` is a valid source-less risk-free mapping whose trailing
  separator suppresses the BackfillRegistry tail. PV, LZP, and TIINGO are
  forbidden throughout the designated graphs; FRED is confined to the
  explicitly retained inflation chain. The real runs require only
  `FRED_API_KEY` and use an empty cache or `--force-refresh`, so the fresh-clone
  behavior is meaningfully exercised.

- The review #3 constraint fold is complete. Migration is copy-only until the
  lab commit, manifest comparison, acceptance runs, and parity check have
  passed. Deletion is isolated to Tier 3 afterward. The branch-path allowlist
  now includes both `.claude/skills/pv-refresh/` and
  `.claude/settings.json`, matching the Design and Files sections while still
  excluding lab-bound data and output.

- The earlier CUSTOM, privacy, and skill-relocation findings remain fully
  resolved. Lab `custom_data/` is an explicit tracked copy and the public copy
  remains intact; active engine-side `pv-refresh` references are removed;
  migration completeness is verified without reading private config contents;
  and Matt retains the per-file adjudication, full-diff privacy review, and
  explicit approval gates for GitHub repo creation and push.

- The zero-engine-code boundary remains credible. CWD app-config discovery,
  relative run-root paths, the missing-private-directory scan guard, and
  existing source/token grammar provide the requested behavior without a
  source, contract, registry-key, or layer-boundary change. The specified docs
  and full local gate set are proportionate to the operational migration.

GO (ready to implement as specced)

## Implementation note (Claude, 2026-08-28)

Implementer decided at GO: Claude direct, per Matt (the tiers require live
per-file adjudication, which does not fit the Codex request model). No Codex
implement request follows; next Codex-facing artifact, if any, would be a fix
request. Tier 1 started with Matt's explicit go, including the private
`tassall-lab` repo creation.

## Implementation report (Claude, 2026-08-28)

Implemented per spec GO v4, all four tiers complete.

- Tier 1: private repo github.com/mattsmith321/tassall-lab created and seeded
  (116 files, initial commit 62b4c4f pushed with Matt's go): full config
  catalog (10 public + 12 ex-private INIs, zero collisions), custom_data
  copies, PV (76) / LZP (1) data, adapted pv-refresh + open-issue skills,
  CLAUDE.md, tassall.toml, cache copy. Workbench sort adjudicated with Matt
  (notes.md, AssetBackfills.xlsx, Top-20, Model_Backtest -> lab;
  ARCHITECTURE/CHEATSHEET edits -> public commits; output/reference 160M
  archive -> lab output/, promotion left to Matt).
- Tier 2: migration manifest (93 gitignored files) SHA-1-verified source vs
  lab, committed as lab docs/migration-manifest.md. Lab runs verified
  (MJS-Sixth-Sense-Best + Excel to lab output/, SAVINGS via lab custom_data,
  PV/LZP registry wiring). Parity: byte-identical summaries both roots
  (pinned window + --force-refresh; a transient 2e-4 US-Mkt-Correlation delta
  was cache vintage, eliminated by aligned fetch).
- Tier 3: engine-side sources deleted after verification (configs/private/,
  data/custom/); personal docs retired; public configs re-scoped to frozen
  no-key examples (defaults source YF + blank end_date finalized with
  MODEL-CONFIG.md update; tdm.ini paper-faithful possession SPY restored;
  adm.ini EP lineage kept, tuned variants stripped; assets.ini HEAD minus
  pv-refresh/CASHX block; riskfree.ini YF = BIL>; banking.ini benchmark
  suppression + 2008 floor). Seven-root hydration assertion PASS (TDM 8
  nodes, SAVINGS 5; no PV/LZP/TIINGO; FRED inflation-only). No-key runs PASS
  (TIINGO key unset, --force-refresh). pv-refresh skill + stale settings
  permission removed. CLAUDE.md, USAGE.md (Workspaces section), DECISIONS.md
  addendum written. Tree clean (criterion 4). Privacy path check PASS
  (criterion 6a).
- Tier 4: Claude project memory split-copied to the lab project key
  (16 research/preference memories + lab MEMORY.md + lab open-threads).

DEVIATION from spec (approved by Matt in-session): the spec asserted the test
suite would be unchanged, but four integration tests pinned the committed
example configs as fixtures (riskfree YF chain, TDM backfill chains, TIINGO
default source, riskfree override path). Their assertions were updated to the
new frozen no-key examples (commit a0c5aee); engine source untouched. Suite:
2212 passed, 1 skipped. CI gates (ruff format/check, mypy, xenon) green.

Remaining before merge: Matt's full-diff privacy review (criterion 6b) at
/close-issue.
