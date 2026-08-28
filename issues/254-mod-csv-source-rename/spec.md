# Rename the CUSTOM source to CSV at every layer (#254)

**Type:** mod - rename `custom_source.py`/`CustomSource`/`CUSTOM`/loose `data/` CSVs to `csv_source.py`/`CsvSource`/`CSV`/`data/CSV/`
**Files:** see Files section
**Branch:** mod/csv-source-rename  (this PR closes #254)
**Status:** GO v2 (review #1 folded; approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The engine's tracked-CSV source is named after what it was ("custom" data),
not what it does (read return series from CSV files), and its data sits
loose at `data/` root while every user source follows the `data/<KEY>`
convention (`data/PV/`, `data/LZP/`). Rename the source to what it does at
every layer - file, class, registry key, data folder - so the name and the
layout both say "CSV":

- `src/tassall/market_data/sources/custom_source.py` -> `csv_source.py`
- class `CustomSource` -> `CsvSource`
- registry key `CUSTOM` -> `CSV` (explicit owner instruction per the
  stable-key rule in CLAUDE.md; recorded in issue #254)
- data files move from `data/{ticker}.csv` to `data/CSV/{ticker}.csv`
  (uppercase folder matches the `data/<KEY>` precedent of PV/LZP)

Behavior is unchanged: `date,return` CSVs, cumprod adj_close synthesis,
per-file frequency inference, normal disk/session caching. This is a
rename, not a redesign.

## Scope

**In scope**

- The three renames (file, class, key) and the `data/CSV/` move in the
  engine repo.
- Config, test, and doc updates listed below.
- A `docs/DECISIONS.md` addendum for the key rename.

**Out of scope**

- Any format generalization (price levels, OHLC, multi-key handling).
- Any change to other source keys or to PV/LZP folder casing.
- The lab-repo counterpart (executed separately right after merge; see
  "Lab counterpart" below for the checklist, which is NOT part of this PR).
- Cache-migration code (see Design: cache).

## Design

### Source module and class

`git mv src/tassall/market_data/sources/custom_source.py
src/tassall/market_data/sources/csv_source.py`; rename the class to
`CsvSource`. `BaseSource.__init_subclass__` auto-derives
`source_name = "Csv"` from the class name - that string feeds logging only,
so no override is needed. Literal `"CustomSource:"` prefixes in error
messages and log lines become `"CsvSource:"`. Docstrings update to the new
file layout (`data/CSV/{ticker}.csv`).

### Path resolution

`CsvSource.__init__(api_key=None, data_dir: Path = Path("data"))` keeps
`data_dir` as the ROOT (the `[paths] data_dir` app-config value, semantics
unchanged), and the source itself appends its key segment:
`{data_dir}/CSV/{ticker}.csv`. This mirrors how the lab user sources
resolve their own dir from their registry key. `build_registry` continues
to pass the root `data_dir` through unchanged - it must NOT pre-append
`CSV/` (double-appending is the one easy mistake here; the tests cover it).

### Registry key

In `build_registry` (`src/tassall/market_data/__init__.py`):
`registry["CSV"] = CsvSource(...)`. The `CUSTOM` key is NOT kept as an
alias; after this change an INI still saying `CUSTOM` fails fast through
the existing unregistered-key `ValueError` in `Fetcher._resolve_source`,
which names the available sources. Model INIs change from `source: CUSTOM`
/ `CUSTOM|CASH` to `source: CSV` / `CSV|CASH`.

### Data move

`git mv` the four tracked CSVs from `data/` root to `data/CSV/`:
`CASH.csv`, `CD.csv`, `CHECKING.csv`, `SAVINGS.csv`.

### Cache

The disk cache is keyed by the INI registry key
(`.tassall_cache/{source_key}/{ticker}.csv`, built in
`Fetcher._fetch_cached` from `ticker_config.source`), so post-rename
fetches write to `.tassall_cache/CSV/` with no code change. The old
`.tassall_cache/CUSTOM/` folder simply orphans; there is NO purge code.
Verification includes a one-line manual cleanup: delete
`.tassall_cache/CUSTOM/` in the engine workspace (and in the lab workspace
during the lab counterpart).

## Implementation

Single commit or a small series on this branch; no tiers. Suggested order:

1. `git mv` the source module and the four data files; rename the class
   and update its docstrings/messages.
2. Update `build_registry` (import, key, comments, docstring) and the
   `base_source.py` docstring mentions of CUSTOM.
3. Update configs (`configs/banking.ini` including its header comment,
   `configs/test/assets-test.ini`).
4. Update tests (rename `tests/market_data/test_custom_source.py` ->
   `test_csv_source.py`; mechanical key/class/path updates elsewhere).
5. Update docs + `docs/DECISIONS.md` addendum.

## Tests

Existing coverage is adjusted, not redesigned:

- `tests/market_data/test_custom_source.py` -> `test_csv_source.py`;
  class/key renames applied; any fixture that writes ticker CSVs into a
  tmp `data_dir` now writes them under `{tmp}/CSV/`.
- Mechanical `CUSTOM`->`CSV` / `CustomSource`->`CsvSource` updates in:
  `tests/market_data/test_registry.py`, `test_market_data.py`,
  `tests/test_orchestrator.py`, `tests/test_integration.py`,
  `tests/presentation/test_cli_sweep.py`, `tests/model_store/
  test_riskfree.py`, `test_model_store.py`.
- One test must assert the path-resolution contract directly: a
  `CsvSource(data_dir=root)` reads `{root}/CSV/{ticker}.csv` (guards the
  double-append mistake).
- Registry test asserts `"CSV"` is registered and `"CUSTOM"` is not.

**Acceptance criteria**

- Full suite green: `python -m pytest tests/`.
- Real CLI run of a CSV-backed model from the engine root (e.g.
  `tassall SAVINGS`) completes and its log shows the `CSV` source and
  `.tassall_cache/CSV/` population.
- `grep -rn "CUSTOM\|CustomSource\|custom_source" --exclude-dir=issues
  --exclude-dir=.git .` over the repo returns matches ONLY in
  `docs/DECISIONS.md` historical entries (which are never edited) and
  `.tassall_cache/`/`output/` debris.
- Local CI gate set clean (see Constraints).

## Constraints

- `contracts.py` untouched; no layer-boundary changes; `[paths] data_dir`
  semantics unchanged (root, not the CSV subfolder).
- `docs/DECISIONS.md` history is append-only: the 2026-07-22 `CUSTOM`
  entries and every later mention stay verbatim; supersession is narrative
  in the new entry.
- CI gate set: ruff format, ruff check, mypy src/, pytest, xenon
  (max-absolute B, cyclomatic complexity <= 10), pip-audit.
- Use `git mv` for the module and data files so history follows.

## Docs

Update in this PR:

- `CLAUDE.md` - hard-rule line: `data/` is the tracked home of the CSV
  return-series files (now under `data/CSV/`).
- `docs/AGENTS.md` line ~150 - same data/ description.
- `docs/USAGE.md` line ~60 - `data_dir` description.
- `docs/ARCHITECTURE.md` line ~149 - repo-tree annotation.
- `docs/layers/market-data.md` - source table row (`CSV` | `CsvSource` |
  `data_dir` default `data/`, files under `data/CSV/`), the source-file
  tree, the CUSTOM prose section, the mixed-frequency note, the
  data-roots line (~10 mentions total).
- `docs/DECISIONS.md` - new `[2026-08-28]` entry: CUSTOM renamed to CSV at
  every layer (#254); records the explicit owner authorization for the
  stable-key rename, no alias kept, and narratively supersedes the naming
  in the `[2026-07-22]` CUSTOM entry.
- `docs/MODEL-CONFIG.md` - no CUSTOM mentions exist; no change.

## Files

Engine repo (this PR):

- `src/tassall/market_data/sources/custom_source.py` -> `csv_source.py` (rename + edits)
- `src/tassall/market_data/sources/base_source.py` (docstring mentions)
- `src/tassall/market_data/__init__.py` (import, registry key, comments)
- `data/CASH.csv`, `data/CD.csv`, `data/CHECKING.csv`, `data/SAVINGS.csv` -> `data/CSV/` (moves)
- `configs/banking.ini`, `configs/test/assets-test.ini`
- `tests/market_data/test_custom_source.py` -> `test_csv_source.py` (rename + edits)
- `tests/market_data/test_registry.py`, `tests/market_data/test_market_data.py`,
  `tests/test_orchestrator.py`, `tests/test_integration.py`,
  `tests/presentation/test_cli_sweep.py`, `tests/model_store/test_riskfree.py`,
  `tests/model_store/test_model_store.py`
- `CLAUDE.md`, `docs/AGENTS.md`, `docs/USAGE.md`, `docs/ARCHITECTURE.md`,
  `docs/layers/market-data.md`, `docs/DECISIONS.md` (new entry only)

## Lab counterpart (NOT in this PR; executed right after merge)

Recorded here so the close-out has the checklist; the lab is not PR-gated
and gets a direct commit to its main immediately after the engine
squash-merge (#251/#253 precedent). Until it lands, a lab run naming
`CUSTOM` fails fast with the unregistered-key error - loud and harmless.

- Move `data/CASH.csv`, `CD.csv`, `CHECKING.csv`, `SAVINGS.csv` ->
  `data/CSV/`.
- `configs/banking.ini`: `CUSTOM|` -> `CSV|`; fix the stale
  `custom_data/<TICKER>.csv` header comment to `data/CSV/<TICKER>.csv`.
- Delete `data/scraped/` (empty `.gitkeep` placeholder from the #70 seed;
  owner-confirmed removal) and remove its mentions from the lab
  `CLAUDE.md` (lines ~45 and ~85).
- Update any lab `CLAUDE.md` description of loose `data/` CSVs.
- Delete `.tassall_cache/CUSTOM/` in the lab workspace.

## Deferred

- CSV format generalization (price levels, OHLC, multi-key handling) - a
  future issue against the renamed source if a need materializes.
- Scraped-data adapters (would live in the lab `tassall_user_sources`
  package, not the engine).
- Any lowercasing pass over the `data/<KEY>` folder casing convention.
