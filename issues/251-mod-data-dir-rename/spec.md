# Rename custom_data/ to data/ and custom_data_dir to data_dir (#251)

**Type:** mod - renames the CUSTOM-source home directory and its config key
**Files:** `custom_data/` -> `data/` (git mv, 4 CSVs), `src/tassall/config.py`,
`src/tassall/contracts.py`, `src/tassall/market_data/__init__.py`,
`src/tassall/market_data/sources/custom_source.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `tassall.toml`, `.gitignore`, `CLAUDE.md`,
`docs/AGENTS.md`, `docs/USAGE.md`, `docs/layers/market-data.md`,
`docs/DECISIONS.md`, `configs/banking.ini`, tests; lab (separate repo, not in
this PR): explicit per-file `git mv` of the four CSVs into the existing
`data/`, `tassall.toml`, `CLAUDE.md`
**Prerequisite:** #246 (merged, PR #253). Sequenced before #252.
**Branch:** mod/data-dir-rename  (this PR closes #251)
**Status:** GO v4 (approved for implementation; review #4 clean)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`custom_data/` exists as a separate top-level folder only because `data/` was
historically the blanket-gitignored home of user-supplied data and the legacy
cache. That constraint is fully dissolved: the engine's `data/` is empty
(legacy `data/cache/` deleted 2026-08-28) and, post-#246, no engine runtime
output writer targets `data/` and no gitignored engine data defaults under
it - `pv_dir`/`lzp_dir` left the config surface entirely. The
tracked CUSTOM CSVs move to `data/` and the config key renames to match:
`custom_data_dir` -> `data_dir`, default `data`. No CUSTOM behavior changes.

## Scope

**In (engine repo, this PR):**
- Move the 4 tracked CSVs (CASH, CD, CHECKING, SAVINGS) to `data/` with
  history preserved. Sequence matters: `data/` already exists on disk (empty,
  currently ignored), so a bare `git mv custom_data data` would nest into
  `data/custom_data/`. First assert `data/` has NO entries at all
  (including hidden ones, not merely no regular files), remove the empty
  directory, then `git mv custom_data data` (verified: `git mv -n` then
  reports `data/*.csv` destinations).
- Remove the blanket `data/` line from `.gitignore` - no engine runtime
  output writer targets `data/` (the precise invariant, Design), so no carve
  is needed; `data/` becomes an ordinary tracked directory.
- Rename the key/field `custom_data_dir` -> `data_dir` across the config
  surface (inventory below), default `Path("data")`.
- CLAUDE.md / AGENTS.md hard-rule update; docs; tests; stale-key migration
  test.

**Out (lab repo, done alongside, not in this PR):** the lab's `data/` is
NON-empty (`PV/`, `LZP/`, `scraped/`), so the engine's remove-then-rename
sequence does not apply there - instead the explicit per-file command
(PowerShell passes wildcards literally and `git mv` does not expand them, so
no glob): `git mv custom_data/CASH.csv custom_data/CD.csv
custom_data/CHECKING.csv custom_data/SAVINGS.csv data/`, then remove the
empty `custom_data/`; assert the tracked destinations are exactly the four
`data/*.csv` beside the existing subdirs, no nested `data/custom_data/`.
Lab `tassall.toml` sets `data_dir = "data"`; lab CLAUDE.md layout note.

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
known keys only - so it is warned and ignored, never an error. A sibling of the #246
`test_removed_source_path_keys_warn_and_ignore` test covers it (Tests).

### Gitignore and hard rules

`.gitignore` drops the `data/` line ("Runtime outputs" block keeps
`.tassall_cache/` and `output/`). `CLAUDE.md`'s hard rule currently reads
"**`.tassall_cache/`, `data/`, and `output/`** are fully gitignored - never
commit their contents"; it becomes cache+output only, with a clause that
`data/` is the tracked home of the CUSTOM return-series CSVs.
`docs/AGENTS.md` line 152 has the same triple and updates identically.
The `configs/private/` rules in both files are untouched (#252's business).

The precise invariant justifying the no-carve removal: **no engine runtime
output writer targets `data/`** - cache goes to `.tassall_cache/` and results
to `output/`. Readers DO default under `data/`: the renamed `CustomSource`
reads `data/` and the optional user-sources convention reads `data/<KEY>`;
that is exactly why the directory becomes tracked. Consequence accepted at
review: anything a user drops under `data/` (e.g. an in-place user-sources
installation's `data/PV` workbooks) shows as untracked in `git status` -
visible, harmless, and not a real persona today (the package is private to
the owner, who runs from the lab).

### Tests

All current-code expectations rename mechanically:

- `tests/test_config.py`: full-file fixture key + assert (30, 49), known-keys
  type list (171), committed-toml exact-defaults mapping (221 - becomes
  `"data_dir": "data"`), plus a **sibling** stale-key test (clearer than
  extending the #246 removal test, since this key is renamed rather than
  removed): a toml carrying `custom_data_dir` asserts the unknown-key
  warning, absence of the old attribute, and `data_dir` falling back to
  `Path("data")`.
- `tests/market_data/test_registry.py`: CUSTOM default assert
  (`Path("custom_data")` -> `Path("data")`, line 114) and the forwarding test
  kwarg (116-119). Test function names and local variables carrying
  `custom_data` rename with the field (here and in `test_orchestrator.py`)
  so the acceptance grep runs clean.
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

1. **Engine (this branch):** the move per the Scope sequence (assert
   `data/` has no entries of any kind including hidden ones, rmdir, then
   `git mv custom_data data`); apply the rename inventory; `.gitignore`;
   docs; tests.
2. **Lab (alongside):** per the Scope lab sequence - the explicit
   per-file `git mv` of the four CSVs into the existing non-empty `data/`,
   remove the empty `custom_data/`, assert the exact destinations; `tassall.toml`
   `data_dir = "data"`; CLAUDE.md layout note. Push on the owner's go.
3. **Verify** (below).

## Tests / Acceptance

1. Engine suite green; full CI gate set green.
2. **Runtime (engine root):** `tassall SAVINGS --force-refresh` runs and
   resolves `data/SAVINGS.csv` (a cached run would not prove the renamed
   file was read; force-refresh makes the fetch real). The designated CUSTOM
   no-key example still works with only `FRED_API_KEY` set.
3. **Runtime (lab root):** `tassall SAVINGS --force-refresh` resolves the
   lab's `data/` CSVs; one MJS smoke run unaffected.
4. **Stale-key migration:** the focused test proves `custom_data_dir` in a
   toml is warned and ignored.
5. **Static check:** `custom_data` appears nowhere on the live surface -
   grep over `src/`, `tests/`, `tassall.toml`, `CLAUDE.md`, `docs/USAGE.md`,
   `docs/AGENTS.md`, `docs/layers/`, `configs/`, `utilities/README.md` -
   except prescribed mentions that exist to name the stale key (the migration
   test and any USAGE migration line). Excluded as intentionally historical:
   `issues/**`, `docs/DECISIONS.md`.
6. `git log --follow data/SAVINGS.csv` shows pre-rename history (mv
   preserved), and the tracked destinations are exactly `data/CASH.csv`,
   `data/CD.csv`, `data/CHECKING.csv`, `data/SAVINGS.csv` - no nested
   `data/custom_data/`.
7. **Stale-language check:** over the live doc surface (`CLAUDE.md`,
   `docs/AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/USAGE.md`,
   `docs/layers/`): (a) a grep for `data/` + gitignored claims
   (`data.*gitignored`, `gitignored.*data/`) returns only true statements
   (cache/output); (b) a direct grep for `data/custom` returns nothing -
   catching the four known stale passages (ARCHITECTURE tree line + BYOD
   bullet; market-data BYOD bullet + cache-section line) and any others.
8. **Lab layout assertion:** lab tracked destinations are exactly the four
   `data/*.csv` beside `PV/`, `LZP/`, `scraped/`; no `data/custom_data/`;
   `custom_data/` gone.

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
- `docs/ARCHITECTURE.md` (repo-tree line ~149): `data/` is no longer
  "fetched + user-supplied market data (gitignored)" - it becomes the
  tracked home of the CUSTOM return-series CSVs (user-source data lives in
  workspaces per the user-sources convention).
- `docs/ARCHITECTURE.md` (~432): the Deferred BYOD/BYOT bullet still assigns
  future files to `data/custom/` - reword to the user-sources `data/<KEY>`
  convention, matching the layer doc.
- `docs/layers/market-data.md`: tree line (44), CLI-resolution line (187),
  adapter table row (204), CUSTOM section path (233), and the deferred
  BYOD/BYOT bullet (~448): "files in `data/custom/` (gitignored)" is stale
  twice over (the path and the ignore) - reword to the tracked-root policy:
  future user-supplied data rides the user-sources `data/<KEY>` convention
  (workspace-tracked, or untracked in-place). Also the cache section (~333):
  "force-refresh never touches `data/custom/`" names the obsolete path -
  reword to the current reader roots (`data/`, user-source dirs).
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
