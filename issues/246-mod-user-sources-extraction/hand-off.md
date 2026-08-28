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

## Spec review #1 (Codex, 2026-08-28)

Findings:

1. **BLOCKING - acceptance item 6 is not satisfiable as written.** A tracked-tree
   search will continue to find `pv_dir`/`lzp_dir` in the permanent issue
   artifacts, including this spec and hand-off plus
   `issues/70-chore-tassall-lab-inversion/spec.md`; those are neither git history
   nor `issues/legacy-specs/`. Define the check over the live product surface and
   explicitly exclude `issues/**` (and any intentionally historical decision
   prose), or enumerate the allowed roots. The no-`sources/private/` half is
   unambiguous.

2. **BLOCKING - the lab package dependency contract is internally ambiguous.**
   The package imports `tassall.market_data.sources.base_source`, and the spec
   correctly calls the engine a hard dependency, but the proposed `pyproject.toml`
   says only "no deps beyond the engine's already-installed stack." Specify
   whether the distribution declares `tassall` as a runtime dependency (and its
   version floor) or deliberately relies on the shared-venv prerequisite without
   declaring it. Otherwise two conforming implementations have materially
   different install behavior; a fresh `pip install -e` can produce an installed
   but unusable package if the engine is not already present.

3. **Scope gap - one live vocabulary reference is omitted.**
   `utilities/README.md:45` still says "local/private-source-only symbols." Add it
   to the documentation scope and change that current prose to "user-source-only"
   (historical specs and old decision entries should remain untouched). The
   `configs/private/` guardrails in `CLAUDE.md` and `docs/AGENTS.md` concern model
   discovery, not this source seam, and correctly remain for #252.

4. **The config-surface inventory otherwise matches current code.** The only live
   product touchpoints are `config.py` defaults, known keys, and two loads;
   `AppConfig` and `OrchestratorConfig`; `Orchestrator.__init__` parameters and
   attributes, its registry call, worker-config construction, and
   `from_config()` consumption; the one CLI `Orchestrator(...)` construction
   containing the two field pass-throughs; root `tassall.toml`; the named tests;
   and the named docs. The phrase "both cli.py pass-through sites" should be
   tightened to "both field pass-throughs at the one `_create_orchestrator()`
   call" so implementers do not search for a nonexistent second CLI call site.

5. **The stale-TOML stance is correct, with a warning.** `load_app_config()` calls
   `_warn_unknown()` and then constructs `AppConfig` from known keys only. Once
   the two names leave `_KNOWN_KEYS`, stale `paths.pv_dir`/`paths.lzp_dir` entries
   are ignored and logged as unknown-key warnings; they do not raise. The USAGE
   migration text should say "warned and ignored," and a focused stale-key test
   would pin the promised migration behavior more directly than the existing
   generic unknown-key test.

6. **The engine test-dependency claim holds.** Only
   `test_private_sources.py` imports the adapter package; `test_registry.py`
   reaches its registration function through patch targets. Removed-field
   expectations occur only in `test_config.py`, `test_orchestrator.py`, and
   `tests/presentation/test_cli_sweep.py`, in addition to the two Market Data
   tests being moved/rewritten. Other PV/LZP strings are parser/backfill or golden
   nomenclature tests and do not require adapters. The unmocked Orchestrator tests
   exercise built-in/CUSTOM paths, not PV/LZP. Current collection succeeds with
   2,213 tests.

7. **The proposed seam and fake-module strategy are sound.** A top-level module
   placed in `sys.modules` can supply `register_user_sources`, mutate/observe the
   exact registry, and be restored by `monkeypatch`. For the narrow-guard test,
   make the fake registration call raise
   `ModuleNotFoundError(..., name="some_inner_dependency")` (or patch import
   equivalently); merely inserting a fake module cannot make that module's import
   body execute. The proposed `exc.name != "tassall_user_sources"` check correctly
   suppresses only true package absence and propagates internal missing
   dependencies.

8. **The lab-side convention needs no hidden engine plumbing.** The existing lab
   layout is exactly `data/PV` and `data/LZP`; its `[RISK_FREE]` catalog maps
   `PV = CASHX`, and its backfill catalog uses source-qualified `LZP|...` tails.
   Both resolve through stable registry keys once the package registers its
   adapters. CWD-relative defaults and inherited `TASSALL_<KEY>_DIR` environment
   overrides work in serial and spawned workers, while Fetcher caching is already
   generic under `.tassall_cache/<KEY>/`. The verification sequence should end by
   reinstalling the editable lab package after the engine-only uninstalled gate,
   so the shared research environment is not handed back in the absent state.

9. **Sequencing is clean.** #251 explicitly waits for #246 before reshaping
   `custom_data_dir`/`custom_data/`, and #252 waits for both before removing
   `private_dir`. This spec leaves both surfaces intact and does not pre-empt
   either issue.

NO-GO - revise blocking findings 1 and 2 before implementation.

## Spec-review request #2 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/246-mod-user-sources-extraction/spec.md (on branch
mod/user-sources-extraction, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All findings were
accepted; what changed in v2:
- Acceptance criterion 6 redefined over the live product surface (grep of
  src/, tests/, root tassall.toml, CLAUDE.md, docs/USAGE.md, docs/AGENTS.md,
  docs/layers/, utilities/README.md), with issues/**, legacy specs, and
  docs/DECISIONS.md explicitly excluded as intentionally historical.
- Dependency contract decided: the lab distribution declares NO dependencies
  on purpose (the engine exists only as a local editable install; declaring
  "tassall" would send a fresh pip install to PyPI where the name could
  match an unrelated package); engine-first install order is documented in
  the pyproject comment and lab CLAUDE.md; a package-without-engine venv has
  no tassall CLI at all so the mistake is self-evident.
- utilities/README.md:45 vocabulary change added to Docs and the criterion-6
  grep roots.
- CLI touchpoint tightened to the one _create_orchestrator() call;
  OrchestratorConfig from_config() consumption named.
- Stale-TOML stance now states warned-and-ignored with the code-verified
  mechanism, plus a focused stale-key test in test_config.py.
- Narrow-guard test mechanics folded verbatim (fake's register_user_sources
  raises ModuleNotFoundError with an inner-dependency name; planted module
  import bodies never execute).
- New acceptance criterion 7: reinstall the editable lab package and lab
  smoke run after the engine-only uninstalled gate.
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

1. **BLOCKING - the real-absence unit test conflicts with the required final
   installed environment.** The proposed `test_registry.py` absence case calls
   `build_registry()` against whatever is actually installed and asserts that
   `PV`/`LZP` are absent. Criterion 7 then deliberately hands the shared venv
   back with `tassall-user-sources` installed. From that point onward, an ordinary
   engine test run in the intended development environment will import the real
   package and fail the absence assertion. Keep criterion 1's genuinely
   uninstalled full-suite/runtime gate to prove standalone operation, but make
   the unit test hermetic: force the named import to raise
   `ModuleNotFoundError(..., name="tassall_user_sources")` regardless of ambient
   installation, just as the other seam paths are injected. After criterion 7,
   run at least the registry tests (preferably the engine suite) once with the
   package installed so the handed-back state is itself verified green.

2. **The installed/uninstalled acceptance order should be explicit.** Criterion
   4 also requires the package-absent state, so it must run before criterion 7's
   final reinstall. State that the engine-only gate comprises criteria 1 and 4,
   followed by the installed lab/runtime/env checks and the final installed-state
   engine check. As numbered now, "after criterion 1" can cause a reinstall
   before criterion 4 and another avoidable uninstall/reinstall cycle.

3. **Several review-#1 wording folds remain incomplete, though the intended
   edits are discoverable.** `config.py` has `_KNOWN_KEYS`, not `_PATH_KEYS`.
   Production code has one `build_registry(...)` call in `Orchestrator.__init__`
   plus the function definition/signature, not "both build_registry call sites."
   The Files list still says `cli.py` has "two pass-through sites" even though
   the corrected design text accurately says two fields at one call, and that
   list omits the newly scoped `utilities/README.md`. Correct these so the spec's
   detailed inventory is internally consistent.

4. **The absent runtime's `TDM` description is imprecise.** TDM's market source
   is YF, but `configs/defaults.ini` always collects the FRED CPI inflation chain;
   the #70 decision likewise calls the free FRED key a documented requirement.
   Call this "YF plus the documented FRED inflation source" and name the
   `FRED_API_KEY` prerequisite, rather than "YF-only," so the acceptance run is
   reproducible and a missing FRED key is not mistaken for a user-source-seam
   failure.

5. **The vocabulary rename would benefit from a live-surface assertion.** The
   design correctly requires `market_data/__init__.py` docstrings/comments to
   change, and the Docs scope now includes `utilities/README.md`, but criterion 6
   checks only `pv_dir`/`lzp_dir`. Add a companion grep over the same live roots
   for `private source`, `private-source`, `sources/private`, and
   `register_private_sources`; this catches stale current prose such as the
   existing CUSTOM comment while still excluding historical issue/decision
   text.

6. **All substantive review-#1 resolutions otherwise folded cleanly.** The live
   product grep roots make criterion 6 satisfiable; the no-dependency choice is
   now explicit and internally reasoned for this single-owner editable-install
   workflow; stale TOML keys are correctly specified as warned and ignored with
   a focused test; fake-module mutation and inner-dependency propagation are
   precise; `utilities/README.md` is in Docs; and #251/#252 boundaries remain
   intact. No layer-boundary or registry-key conflict was introduced.

NO-GO - revise blocking finding 1 before implementation; fold findings 2-5 for
a clean, reproducible acceptance plan.

## Spec-review request #3 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/246-mod-user-sources-extraction/spec.md (on branch
mod/user-sources-extraction, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. All findings were
accepted; what changed in v3:
- The registry absence unit test is now hermetic: it forces the named import
  to raise ModuleNotFoundError(name="tassall_user_sources") regardless of
  ambient installation, and must stay green in the handed-back venv where
  the real package is installed; real absence is proven by acceptance Gate A
  only.
- Acceptance restructured into three ordered gates (A: engine standalone
  uninstalled - suite, CI gates, runtime-absent TDM with FRED_API_KEY named
  as the documented prerequisite; B: installed lab suite/runtime/env checks;
  C: final reinstall + engine registry tests green with the package
  installed + lab smoke), one uninstall/reinstall cycle total, plus static
  checks with a companion vocabulary grep (private source / private-source /
  sources/private / register_private_sources) over the same live roots.
- Wording consistency fixes: _KNOWN_KEYS (not _PATH_KEYS); the one
  build_registry call in Orchestrator.__init__ plus the function signature;
  Files list now says two field pass-throughs at the one
  _create_orchestrator() call and includes utilities/README.md.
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

1. **BLOCKING - the ordered gates still contradict the promised single
   reinstall.** Gate A uninstalls the package. Gate B immediately requires the
   package installed but contains no reinstall step. Gate C then says "final
   reinstall," even though Gate B could only have run if a reinstall had already
   occurred. Put the one `pip install -e ../tassall-lab` transition explicitly
   between Gates A and B; Gate B then exercises the newly installed package, and
   Gate C validates/retains that same installed state without reinstalling again.
   This yields the stated one uninstall/reinstall cycle and makes the ordered
   procedure executable literally.

2. **The hermetic absence-test design is sound.** In current Python behavior,
   planting `sys.modules["tassall_user_sources"] = None` makes the `from
   tassall_user_sources import register_user_sources` statement raise
   `ModuleNotFoundError` with `exc.name == "tassall_user_sources"` even if the
   distribution is installed; `monkeypatch` restores the prior module state.
   Patching `builtins.__import__` narrowly would also work. The fake installed
   path and inner-dependency propagation case remain correct, and the final
   installed-state registry run closes the environment-hermeticity gap from v2.

3. **All requested consistency folds are otherwise complete.** `_KNOWN_KEYS`,
   the signature plus single production `build_registry()` call, the one CLI
   construction site/two fields, `utilities/README.md`, the FRED prerequisite,
   and both static live-surface greps now match current code and the intended
   post-change surface. The stale-key behavior, deliberate no-dependency lab
   contract, registry keys, layer boundary, and #251/#252 sequencing remain
   internally consistent. No additional test or scope gap surfaced.

NO-GO - move the single reinstall transition between Gates A and B and make Gate
C validation-only; then the spec is ready to implement.

## Spec-review request #4 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/246-mod-user-sources-extraction/spec.md (on branch
mod/user-sources-extraction, now at draft v4).
Scrutinize especially:
This is a re-review to confirm review #3 folded cleanly. The single blocker
was accepted; what changed in v4 (procedural only):
- The one reinstall transition (`pip install -e ../tassall-lab`) now sits
  explicitly between Gates A and B; Gate B exercises the newly installed
  package; Gate C is validation-only in that same installed state (no
  further install steps). One uninstall/reinstall cycle, literally
  executable in order.
Verify the fold is complete and that the acceptance procedure is now
internally consistent end to end.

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

1. **The review-#3 blocker is fully resolved.** Gate A establishes and verifies
   the uninstalled engine-only state; the single explicit transition installs
   the editable lab package once; Gate B exercises that installed package; and
   Gate C performs validation only in the same installed state. The procedure is
   literally executable in order, contains one uninstall/reinstall cycle, and
   hands the shared venv back installed as intended.

2. **The full acceptance plan remains internally consistent.** The hermetic
   absence unit test is independent of ambient installation, while Gate A proves
   real absence. Gate C verifies the registry tests in the final installed state.
   The FRED prerequisite, installed PV/cache runtime, env override, live-surface
   field/vocabulary greps, and lab smoke collectively cover the changed runtime
   and migration surfaces without conflating optional user sources with built-in
   sources.

3. **No correctness, scope, guardrail, or sequencing gap remains.** The current
   code touchpoint inventory still matches the spec; stable registry keys and
   layer boundaries are preserved; the deliberate lab dependency contract is
   explicit; and #251/#252 surfaces remain deferred and untouched. No new
   contradiction was introduced by v4.

GO

## Implementation note (Claude, 2026-08-28)

Spec GO v4 (re-review #4 clean). Implementer per the issue Plan: Claude
direct - the lab-repo half (package creation, code/test relocation) is
outside the tassall repo the Codex protocol covers. No Codex implement
request follows. Tiers per spec: 1 lab package (lab push gated on Matt's
go), 2 engine extraction on this branch, 3 gated verification (A ->
transition -> B -> C + static checks).

## Implementation report (Claude, 2026-08-28)

Implemented per spec GO v4, all tiers complete, all gates green.

- Tier 1 (lab): tassall_user_sources package created in tassall-lab
  (pyproject with deliberate zero deps, src layout; PV/LZP adapters moved
  with KEY convention + _paths.resolve_data_dir; adapter tests moved/renamed
  + registration/env-override/KEY tests). Lab suite 13 green. Lab
  tassall.toml dropped pv_dir/lzp_dir; lab CLAUDE.md install step. Pushed
  (lab main 2d4576e).
- Tier 2 (engine): sources/private/ and test_private_sources.py deleted;
  seam rewritten (optional import of tassall_user_sources,
  register_user_sources(registry), narrow guard on the new name; user-
  sources vocabulary); pv_dir/lzp_dir stripped from AppConfig,
  OrchestratorConfig, config.py, Orchestrator, cli.py, root tassall.toml;
  seam tests rewritten hermetic (sys.modules None-plant / fake module /
  inner-MNFE propagation); stale-key warn-and-ignore test added; field
  expectations dropped in test_config/test_orchestrator/test_cli_sweep;
  docs (USAGE surface + Optional User Sources section, market-data layer
  doc incl. a CLI-resolution line the spec had not enumerated,
  utilities/README vocabulary, DECISIONS addendum).
- Gate A (uninstalled): engine suite 2204 green; ruff/mypy/xenon/pip-audit
  green (one unused-import fix folded); `tassall TDM --force-refresh` ran
  YF+FRED; `--set "benchmark_ticker=PV|CASHX"` failed fast with the
  unregistered-source error.
- Transition: single `pip install -e ../tassall-lab`.
- Gate B (installed, lab CWD): lab suite 13 green; MJS-Sixth-Sense-Best
  byte-identical regression (363125 / 0.2283 / -0.1308 / 5.7914); PV fetch
  resolved lab data/PV and cached .tassall_cache/PV/CASHX.csv; env override
  covered by lab unit test.
- Gate C (same installed state): full engine suite 2204 green (hermetic
  seam tests hold with the real package installed) + lab smoke run. Venv
  handed back installed.
- Static checks: no sources/private/ dir; live-surface greps clean except
  the two spec-prescribed mentions (the USAGE migration line and the
  test_config stale-key test, both of which exist to name the removed keys)
  and gitignored egg-info build metadata.

No spec deviations beyond one addition in spec spirit: the
docs/layers/market-data.md line 187 CLI-resolution sentence also referenced
pv_dir/lzp_dir and was updated (caught by the criterion-7 grep).
