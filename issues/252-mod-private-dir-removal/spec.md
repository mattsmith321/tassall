# Remove private_dir from code and tests (#252)

**Type:** mod - deletes the private-model scan path and its config surface;
"private" stops being a term of art in the engine
**Files:** `src/tassall/config.py`, `src/tassall/contracts.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `tassall.toml`, `.gitignore`, `CLAUDE.md`,
`docs/AGENTS.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
`docs/DECISIONS.md`, `docs/reference/pv-weekly-parity.md`,
`utilities/sync_assets.py`, `utilities/README.md`, tests (6 files incl.
`utilities/tests/test_sync_assets.py`). No lab-repo work (it never declared
the key).
**Prerequisite:** #246 and #251 (both merged). Last of the `[paths]` chain.
**Branch:** mod/private-dir-removal  (this PR closes #252)
**Status:** GO v3 (approved for implementation; review #3 clean)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`private_dir` (`configs/private/`, the recursively scanned gitignored
personal-model root) lost its purpose in the #70 inversion - the owner's
models are first-class files in the lab workspace, and the setting is inert
there (`exists()` guard). The owner decided its in-place convenience does not
justify a dedicated `AppConfig` entry, scan path, and config surface. This
removal leaves `[paths]` at exactly `output_dir`, `cache_dir`, `config_dir`,
`data_dir`, and completes the #246 vocabulary cleanup: "private" stops being
an engine term of art - no scan path, config entry, special-casing, or
present-tense doc claim remains (ordinary-language uses, like calling
tassall-lab the private sibling repo, survive per acceptance 4b).

**Pure removal (decided):** the `private_dir` scan path is deleted with no
compensating behavior change. Precisely, `config_dir` scanning today has TWO
distinct paths, and BOTH are preserved exactly as they are: the
constructor-configured/default scope stays top-level `glob()`, and explicit
per-call `config_dir` overrides stay recursive `rglob()` (in `_build_index`
and `_resolve_file`; pinned by
`TestResolveAll::test_includes_nested_subdirectories`). This spec does not
authorize touching either. An in-place user keeping personal models drops
untracked `.ini` files into `configs/`; a one-line USAGE note says so.

## Scope

**In:** the code/test removal (inventory below), the stale-key migration
test, `.gitignore` entry removal, hard-rule removal in CLAUDE.md and
docs/AGENTS.md, doc follow-through, DECISIONS addendum.

**Out:** any `config_dir` scan-behavior change; #254 (CUSTOM CSV-source
rework); the lab repo; historical `docs/DECISIONS.md` entries and
`issues/**` artifacts (never edited).

## Design

### Removal inventory (verified against current code, post-#251)

| File | Touchpoints |
|------|-------------|
| `src/tassall/config.py` | `_DEFAULTS` `private_dir=Path("configs/private")` (line 21), `_KNOWN_KEYS` name (~34), `_path_value` load (~157) |
| `src/tassall/contracts.py` | `AppConfig.private_dir` (~91), `OrchestratorConfig.private_dir` (~105) |
| `src/tassall/model_store/model_store.py` | `_DEFAULT_PRIVATE_DIR` (134); `_default_scan_files(config_dir, private_dir)` loses its second parameter and the `private_dir.exists()` recursive-scan branch (137-143); class docstring `configs/private/<n>.ini` example lines (~160, ~171); constructor param + attr (180, 185); scan-scope docstrings (317, 456); both `_default_scan_files` call sites (404, 472); the error-message helper naming both roots (486) becomes config-dir-only |
| `src/tassall/orchestrator.py` | `__init__` param + attr, `ModelStore(...)` construction kwarg, `_worker_config`, `from_config` (same five-spot shape as #246/#251) |
| `src/tassall/presentation/cli.py` | BOTH pass-throughs: `_create_orchestrator()` (1191) and the direct `ModelStore(...)` construction (1647); the `--all` help text "every scanned config/private file" (1520) becomes "every scanned config file"; `_file_label`'s `"private" in parts` special case (1093-1098) is removed - files can no longer come from a private root |
| `tassall.toml` | `private_dir = "configs/private"` line removed |
| `.gitignore` | `# Private configs (proprietary models)` block + `configs/private/` entry removed |
| `utilities/sync_assets.py` | the recursive `config_dir` scan's skip of any ancestor directory named `private` (121-125) is removed - no private trees exist to skip |
| `utilities/tests/test_sync_assets.py` | the private-tree half of the scan test (88-117) is removed; the source-resolution assertions in the same test are PRESERVED as config-only coverage |
| `utilities/README.md` | the `configs/private/` exclusion prose (9-10) is removed |

Migration semantics (established #246/#251 mechanism): a stale `private_dir`
in an older `tassall.toml` is warned as unknown and ignored; a sibling
focused test pins it (warning text, old-attribute absence - no default
fallback assertion since the field ceases to exist).

### Hard rules and vocabulary

CLAUDE.md's `configs/private/` hard-rule sentence ("gitignored, proprietary:
never read, reference, or commit anything from it") is removed; the
remaining sentence of that bullet (cache/output gitignore + tracked `data/`)
stays. `docs/AGENTS.md`'s equivalent block (~149: "gitignored, proprietary.
Never read it in committed code, never reference specific private model
names...") is removed. The workspace privacy story is already carried by
`docs/USAGE.md` -> Workspaces and the lab CLAUDE.md; nothing replaces the
rules because their object no longer exists.

### Tests

- `tests/test_config.py`: full-file fixture line + assert, type-list entry,
  committed-toml exact-defaults mapping (drops `"private_dir"`), and the
  sibling stale-key migration test.
- `tests/test_orchestrator.py`: `test_configured_model_roots_are_forwarded_to_store`
  becomes config-dir-only (`ModelStore` called with `config_dir` + `today`);
  `OrchestratorConfig` fixtures drop the field.
- `tests/model_store/test_model_store.py`: delete only tests whose SUBJECT
  is the private scan; tests that merely contain private scaffolding keep
  their config-only halves. Named retentions (private setup/assertions or
  kwargs removed, the rest preserved):
  `test_default_scan_defaults_and_backfills_share_configured_roots`,
  `test_per_call_config_dir_changes_scan_only`,
  `test_missing_lookup_names_configured_scope`,
  `test_global_default_inheritance_matches_hydration`.
- `tests/model_store/test_riskfree.py`: any `private_dir` kwarg drops;
  `test_riskfree_ini_is_skipped_by_both_scan_paths` keeps its config-dir
  half (retention rule above).
- `utilities/tests/test_sync_assets.py`: per the inventory row - the
  private-tree skip assertions go, the source-resolution assertions stay.
- `tests/presentation/test_cli_sweep.py`: toml fixture line, expected
  `Orchestrator`/`ModelStore` kwargs, the `_file_label` doc comment (~13);
  `test_private_file_keeps_private_prefix` (864-865) is deleted with the
  cli.py special case, while the plain `_file_label` basename test in this
  file stays.

Implementer note: the table lists the anchors found by inventory grep; the
acceptance checks (criterion 4) are the completeness backstop - anything the
table missed still has to be cleaned to pass them. Do not treat any
occurrence count as normative; the greps decide.

## Implementation

Single tier - mechanical removal, then docs, then verification. Follow the
commit conventions in `docs/AGENTS.md`; branch commits stay engine-side.

## Tests / Acceptance

1. Full engine suite green; full CI gate set green (ruff format/check, mypy,
   pytest, xenon max-absolute B, pip-audit).
2. **Runtime:** `tassall TDM --force-refresh` (no-key example, FRED_API_KEY
   set) runs from the engine root; `tassall --all` resolves the same model
   set as before minus nothing (no private dir existed on disk).
3. **Stale-key migration test** proves `private_dir` in an older toml is
   warned and ignored.
4. **Static check (two parts, both over the live surface** - `src/`,
   `tests/`, `utilities/` (excluding `utilities/specs/`, historical),
   `tassall.toml`, `.gitignore`, `CLAUDE.md`, `docs/AGENTS.md`,
   `docs/USAGE.md`, `docs/layers/`, `docs/reference/`**):**
   (a) a grep for the removed ENGINE vocabulary - `private_dir`,
   `configs/private`, `configs\private` - returns only the prescribed
   stale-key migration mentions (the focused test + the USAGE migration
   line); (b) a case-insensitive grep for `private` is REVIEWED by hand:
   ordinary-language uses survive (e.g. CLAUDE.md and USAGE calling
   tassall-lab the private sibling repo - intended, the workspace privacy
   story remains), but no present-tense claim of a private scan, private
   config root, or private-tree special-casing may remain.
   `docs/reference/pv-weekly-parity.md:74` (describes a model stanza as
   living in the private configs) is reworded to say the lab catalog.
   Excluded as intentionally historical: `issues/**` (incl. legacy specs),
   `utilities/specs/`, `docs/DECISIONS.md`.
5. Lab regression: one MJS smoke run from `tassall-lab/` (its toml never
   declared the key; the run proves nothing engine-side broke the lab).

## Constraints

- ModelStore `config_dir` scanning: BOTH existing paths preserved exactly -
  default/constructor-configured scope stays top-level `glob()`; explicit
  per-call overrides stay recursive `rglob()`. (The deliberate
  `utilities/sync_assets.py` scan change is separate and in scope per the
  inventory.)
- Registry keys, layer boundaries, contracts other than the two field drops:
  untouched.
- Xenon gate: max-absolute B, CC <= 10 (removals only; `_default_scan_files`
  and `_file_label` get simpler).
- Prose in plain hyphens, no em-dashes.

## Docs

- `CLAUDE.md` + `docs/AGENTS.md`: hard-rule removals per Design.
- `docs/USAGE.md`: `private_dir` leaves the toml surface block and prose;
  `--all`/target-resolution wording drops the private mention; add the
  one-line in-place note (untracked `.ini` files in `configs/` work) and the
  `private_dir` stale-key line beside the existing pv/lzp/custom_data ones.
- `docs/layers/model-store.md`: scan-scope prose (53, 77, 81), the
  `private/` tree entry (368), the two narrative passages (438, 443), and
  the deferred DB-migration note (508) reword to the post-removal reality
  (historical references to the former scheme may remain as history, but no
  present-tense claim of a private scan survives).
- `utilities/README.md`: exclusion prose removal (inventory row);
  `docs/reference/pv-weekly-parity.md`: one-word reword per acceptance 4.
- `docs/DECISIONS.md`: addendum - completes the `[paths]` cleanup arc
  (#246 -> #251 -> #252), records the pure-removal decision and the
  in-place-untracked-files story; narratively supersedes the private-dir
  language in earlier entries (never edited).

## Files

Per the inventory table plus `issues/252-mod-private-dir-removal/`
(spec + hand-off).

## Deferred

- #254 (CUSTOM keyed CSV source).
- Any future model-organization features (subfolder scanning, model
  registry/DB) - the deferred list in `docs/layers/model-store.md` keeps
  them, reworded off the private-dir mechanism.
