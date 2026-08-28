# Rename custom_data/ to data/ and custom_data_dir to data_dir (#251)

**Type:** mod - renames the CUSTOM-source home directory and its config key
**Files:** `custom_data/` -> `data/` (git mv, 4 CSVs), `src/tassall/config.py`,
`src/tassall/contracts.py`, `src/tassall/market_data/__init__.py`,
`src/tassall/market_data/sources/custom_source.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `tassall.toml`, `.gitignore`, `CLAUDE.md`,
`docs/AGENTS.md`, `docs/USAGE.md`, `docs/layers/market-data.md`,
`docs/DECISIONS.md`, `configs/banking.ini`, tests; lab (separate repo, not in
this PR): `git mv custom_data data`, `tassall.toml`, `CLAUDE.md`
**Prerequisite:** #246 (merged, PR #253). Sequenced before #252.
**Branch:** mod/data-dir-rename  (this PR closes #251)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`custom_data/` exists as a separate top-level folder only because `data/` was
historically the blanket-gitignored home of user-supplied data and the legacy
cache. That constraint is fully dissolved: the engine's `data/` is empty
(legacy `data/cache/` deleted 2026-08-28) and, post-#246, nothing defaults
under `data/` - `pv_dir`/`lzp_dir` left the config surface entirely. The
tracked CUSTOM CSVs move to `data/` and the config key renames to match:
`custom_data_dir` -> `data_dir`, default `data`. No CUSTOM behavior changes.

## Scope

**In (engine repo, this PR):**
- `git mv custom_data data` (4 tracked CSVs: CASH, CD, CHECKING, SAVINGS;
  history preserved).
- Remove the blanket `data/` line from `.gitignore` - nothing defaults under
  `data/` anymore, so no carve is needed; `data/` becomes an ordinary tracked
  directory.
- Rename the key/field `custom_data_dir` -> `data_dir` across the config
  surface (inventory below), default `Path("data")`.
- CLAUDE.md / AGENTS.md hard-rule update; docs; tests; stale-key migration
  test.

**Out (lab repo, done alongside, not in this PR):** lab
`git mv custom_data data` (CSVs join `data/` beside `PV/`, `LZP/`,
`scraped/`), lab `tassall.toml` sets `data_dir = "data"`, lab CLAUDE.md
layout note.

**Out entirely:** any CUSTOM source behavior change (loading, frequency
inference, registry key); `private_dir` (#252, next in the chain);
`docs/DECISIONS.md` historical entries (including the one that established
the old `data/` split - narratively superseded, never edited).

## Design

### The rename inventory (verified against current code, post-#246)

Engine code - every `custom_data_dir` occurrence renames to `data_dir`; the
directory default `Path("custom_data")` becomes `Path("data")`:

| File | Touchpoints |
|------|-------------|
| `src/tassall/config.py` | `_DEFAULTS` entry (line 22), `_KNOWN_KEYS` name (35), `_path_value` load (159-162) |
| `src/tassall/contracts.py` | `AppConfig.custom_data_dir` (89), `OrchestratorConfig.custom_data_dir` (106) |
| `src/tassall/market_data/__init__.py` | `build_registry(custom_data_dir=...)` signature (52), docstring (70), CUSTOM construction (85-86) |
| `src/tassall/market_data/sources/custom_source.py` | constructor default `Path("custom_data")` -> `Path("data")` (62); module docstring paths (9, 15) |
| `src/tassall/orchestrator.py` | `__init__` param + attr (124, 132), `build_registry` call (141), `_worker_config` (166), `from_config` (179) |
| `src/tassall/presentation/cli.py` | the one `_create_orchestrator()` pass-through (1192) |
| `tassall.toml` | `custom_data_dir = "custom_data"` -> `data_dir = "data"` |

The `CustomSource` constructor parameter is already named `data_dir`; only
its default value changes.

Migration semantics (same as #246, verified mechanism): a stale
`custom_data_dir` in an older `tassall.toml` becomes an ordinary unknown key -
`load_app_config()` calls `_warn_unknown()` then constructs `AppConfig` from
known keys only - so it is warned and ignored, never an error. The existing
`test_removed_source_path_keys_warn_and_ignore` pattern gains the
`custom_data_dir` case (or a sibling test).

### Gitignore and hard rules

`.gitignore` drops the `data/` line ("Runtime outputs" block keeps
`.tassall_cache/` and `output/`). `CLAUDE.md`'s hard rule currently reads
"**`.tassall_cache/`, `data/`, and `output/`** are fully gitignored - never
commit their contents"; it becomes cache+output only, with a clause that
`data/` is the tracked home of the CUSTOM return-series CSVs.
`docs/AGENTS.md` line 152 has the same triple and updates identically.
The `configs/private/` rules in both files are untouched (#252's business).

Consequence accepted at review: anything a user drops under `data/` now shows
as untracked in `git status` (ordinary git behavior). A user-sources
installation running in-place would surface its `data/PV` workbooks that way -
visible, harmless, and not a real persona today (the package is private to
the owner, who runs from the lab).

### Tests

All current-code expectations rename mechanically:

- `tests/test_config.py`: full-file fixture key + assert (30, 49), known-keys
  type list (171), committed-toml exact-defaults mapping (221 - becomes
  `"data_dir": "data"`), plus the stale-key case: `custom_data_dir` in a toml
  is warned and ignored (extend the #246 stale-key test or add a sibling).
- `tests/market_data/test_registry.py`: CUSTOM default assert
  (`Path("custom_data")` -> `Path("data")`, line 114) and the forwarding test
  kwarg (116-119).
- `tests/market_data/test_custom_source.py`: `REPO_ROOT / "custom_data"`
  fixtures (124, 132, 139) -> `REPO_ROOT / "data"`; module docstring path (6).
- `tests/model_store/test_riskfree.py`: `CustomSource(data_dir=Path("custom_data"))`
  (237) -> `Path("data")`.
- `tests/test_orchestrator.py`: forwarding-test kwarg (502-511),
  `OrchestratorConfig` fixtures (3545, 3782), the CUSTOM batch fixture's
  `Path("custom_data")` source label (3597) and kwarg key (3660).
- `tests/presentation/test_cli_sweep.py`: toml fixture key (2878) and expected
  Orchestrator kwarg (2911).

## Implementation

1. **Engine (this branch):** `git mv custom_data data`; apply the rename
   inventory; `.gitignore`; docs; tests.
2. **Lab (alongside):** `git mv custom_data data`; `tassall.toml`
   `data_dir = "data"`; CLAUDE.md layout note. Push on the owner's go.
3. **Verify** (below).

## Tests / Acceptance

1. Engine suite green; full CI gate set green.
2. **Runtime (engine root):** `tassall SAVINGS` runs and resolves
   `data/SAVINGS.csv` (the designated CUSTOM no-key example still works with
   only `FRED_API_KEY` set).
3. **Runtime (lab root):** `tassall SAVINGS` resolves the lab's `data/` CSVs;
   one MJS smoke run unaffected.
4. **Stale-key migration:** the focused test proves `custom_data_dir` in a
   toml is warned and ignored.
5. **Static check:** `custom_data` appears nowhere on the live surface -
   grep over `src/`, `tests/`, `tassall.toml`, `CLAUDE.md`, `docs/USAGE.md`,
   `docs/AGENTS.md`, `docs/layers/`, `configs/`, `utilities/README.md` -
   except prescribed mentions that exist to name the stale key (the migration
   test and any USAGE migration line). Excluded as intentionally historical:
   `issues/**`, `docs/DECISIONS.md`.
6. `git log --follow data/SAVINGS.csv` shows pre-rename history (mv
   preserved).

## Constraints

- Zero CUSTOM behavior change: loading, frequency inference, `"CUSTOM"`
  registry key, CSV format all untouched. Only the directory and the config
  key rename.
- Xenon gate: max-absolute B, CC <= 10 (trivially unaffected - renames only).
- Prose in plain hyphens, no em-dashes.

## Docs

- `CLAUDE.md` + `docs/AGENTS.md`: the gitignore hard-rule triples (above).
- `docs/USAGE.md`: the `tassall.toml` surface block gains `data_dir = "data"`
  (it never documented `custom_data_dir` - fixing the omission at the new
  name) and a one-line stale-key migration note alongside the existing
  pv_dir/lzp_dir one.
- `docs/layers/market-data.md`: tree line (44), CLI-resolution line (187),
  adapter table row (204), CUSTOM section path (233).
- `configs/banking.ini`: header comment path `custom_data/<TICKER>.csv` ->
  `data/<TICKER>.csv`.
- `docs/DECISIONS.md`: short addendum (rename + rationale: the historical
  `data/`-gitignored constraint dissolved via #70/#246; narratively
  supersedes the old data-split entry).
- Lab `CLAUDE.md`: layout line for `data/` holding the CSVs.

## Files

Engine: per the inventory and docs lists above, plus
`issues/251-mod-data-dir-rename/` (spec + hand-off).
Lab (not in PR): `custom_data/` -> `data/` (4 CSVs), `tassall.toml`,
`CLAUDE.md`.

## Deferred

- `private_dir` removal - #252, next in the chain.
- Any wider `data/` layout conventions (subdirectories per source live in the
  lab, not the engine).
