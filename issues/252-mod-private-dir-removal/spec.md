# Remove private_dir from code and tests (#252)

**Type:** mod - deletes the private-model scan path and its config surface;
"private" stops being a term of art in the engine
**Files:** `src/tassall/config.py`, `src/tassall/contracts.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `tassall.toml`, `.gitignore`, `CLAUDE.md`,
`docs/AGENTS.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
`docs/DECISIONS.md`, tests (5 files). No lab-repo work (it never declared the
key).
**Prerequisite:** #246 and #251 (both merged). Last of the `[paths]` chain.
**Branch:** mod/private-dir-removal  (this PR closes #252)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`private_dir` (`configs/private/`, the recursively scanned gitignored
personal-model root) lost its purpose in the #70 inversion - the owner's
models are first-class files in the lab workspace, and the setting is inert
there (`exists()` guard). The owner decided its in-place convenience does not
justify a dedicated `AppConfig` entry, scan path, and config surface. This
removal leaves `[paths]` at exactly `output_dir`, `cache_dir`, `config_dir`,
`data_dir`, and completes the #246 vocabulary cleanup: after this change
"private" appears nowhere in the engine's live surface.

**Pure removal (decided):** `config_dir` scanning stays top-level-only - no
compensating recursion (that would be an unrequested behavior change). An
in-place user keeping personal models drops untracked `.ini` files into
`configs/`; a one-line USAGE note says so.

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
| `src/tassall/model_store/model_store.py` | `_DEFAULT_PRIVATE_DIR` (134); `_default_scan_files(config_dir, private_dir)` loses its second parameter and the `private_dir.exists()` recursive-scan branch (137-143); class docstring `configs/private/<n>.ini` example lines (~160, ~171); constructor param + attr (180, 185); scan-scope docstrings (317, 456); both `_default_scan_files` call sites (404, 472); the error-message helper naming both roots (486) becomes config-dir-only; `_file_label`'s `"private" in parts` special case (1096-1097) is removed - files can no longer come from a private root |
| `src/tassall/orchestrator.py` | `__init__` param + attr, `ModelStore(...)` construction kwarg, `_worker_config`, `from_config` (same five-spot shape as #246/#251) |
| `src/tassall/presentation/cli.py` | BOTH pass-throughs: `_create_orchestrator()` (1191) and the direct `ModelStore(...)` construction (1647); the `--all` help text "every scanned config/private file" (1520) becomes "every scanned config file" |
| `tassall.toml` | `private_dir = "configs/private"` line removed |
| `.gitignore` | `# Private configs (proprietary models)` block + `configs/private/` entry removed |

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
- `tests/model_store/test_model_store.py`: fixtures/tests exercising the
  private scan, `_file_label` private-prefix expectations, and any
  private-dir kwargs - private-scan behavior tests are deleted (the behavior
  is gone), resolution tests keep their config-dir halves.
- `tests/model_store/test_riskfree.py`: any `private_dir` kwarg drops.
- `tests/presentation/test_cli_sweep.py`: toml fixture line, expected
  `Orchestrator`/`ModelStore` kwargs, the `_file_label` doc comment (~13)
  and `test_private_file_keeps_private_prefix` (864-865) - deleted with the
  special case.

Implementer note: the table lists the anchors found by inventory grep
(67 occurrences, 16 files); the acceptance grep is the completeness
backstop - anything the table missed still has to be cleaned to pass it.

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
4. **Static check:** case-insensitive grep for `private` over the live
   surface - `src/`, `tests/`, `tassall.toml`, `.gitignore`, `CLAUDE.md`,
   `docs/AGENTS.md`, `docs/USAGE.md`, `docs/layers/` - returns only: the
   prescribed stale-key migration mentions (test + USAGE migration line),
   and `docs/layers/model-store.md` historical/deferred passages updated per
   Docs (no live claim that a private scan exists). Excluded as
   intentionally historical: `issues/**`, `docs/DECISIONS.md`.
5. Lab regression: one MJS smoke run from `tassall-lab/` (its toml never
   declared the key; the run proves nothing engine-side broke the lab).

## Constraints

- Zero behavior change to `config_dir` scanning (top-level-only, unchanged).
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
