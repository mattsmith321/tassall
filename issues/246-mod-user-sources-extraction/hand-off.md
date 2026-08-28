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
