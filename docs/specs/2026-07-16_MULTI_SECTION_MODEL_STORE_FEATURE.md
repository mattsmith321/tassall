# Multi-Section Model Store Resolution — FEATURE

## Context

`ModelStore` currently requires a 1:1:1 mapping of filename, INI section name,
and model name (`configs/reference/tdm.ini` must contain `[TDM]`). This forces
one file per model, which has produced significant file sprawl for large
families of similar configs (individual assets, static portfolios, and
strategy variants).

This feature relaxes that mapping for specific config categories while
preserving one-file-per-model for proprietary/private models, where the
1:1 mapping still matters for future DB-row migration and gitignore hygiene.

## Decision Supersession

This supersedes part of the "One INI file per model" decision in
`docs/DECISIONS.md` (2026-03, Configuration and Data Management). The
**rejected** alternative in that entry — "one giant INI file with all
models" — is still rejected. What changes: **multiple, purpose-scoped
multi-section files are now allowed for reference collections** (e.g.
`assets.ini`, `portfolios.ini`), while individual evolving strategy models
and everything under `configs/private/` remain one file per model.

Add a follow-up entry to `docs/DECISIONS.md` documenting this refinement
before closing out this feature. Do not silently edit the original entry —
append a dated addendum.

## Scope

### In scope
1. `ModelStore` resolution rewrite: scan-and-index instead of filename match.
2. File-local `[DEFAULT]` inheritance (already supported by `configparser`,
   just needs per-file-scoped parsing to avoid cross-file leakage).
3. CLI grammar changes in `presentation/cli.py` for bare name / filename /
   `file:section` addressing, plus `--all` and `--dry-run`.
4. `--sweep` restricted to exactly one resolved model — hard error otherwise.
5. Reorganize `configs/reference/` per the new convention (see "Config Layout").

### Out of scope (do not touch)
- `configs/private/` stays one file per model — no resolution changes needed
  there beyond being included in the scan.
- `configs/test/` stays excluded from default resolution scope entirely,
  as it is today.
- No changes to `Model`, `RunSpec`, or any layer beyond `presentation/cli.py`
  and `model_store/model_store.py`.
- Do not implement the `instrument_set` concept, model registry/DB, or
  benchmark-relative metrics in this doc — separate features.

## Config Layout (target state)

```
configs/
  reference/
    assets.ini          # multi-section: one [SECTION] per tracked instrument
    portfolios.ini       # multi-section: one [SECTION] per static portfolio
    tdm-variants.ini     # multi-section: TDM-ETF, TDM-PV, TDM-VMF, etc.
    adm-variants.ini
    baa-variants.ini
    (other standalone single-model files remain as-is if not part of a family)
  private/
    <model-name>.ini      # unchanged — one file per model, gitignored
  test/
    <STRATEGY>-TEST.ini    # unchanged
  defaults.ini
  backfills.ini
```

Migration of existing files into this layout is part of this feature's
acceptance criteria, but do it as a mechanical last step after the code
works against the old layout in tests — don't couple the file reorg to the
resolution logic landing correctly.

## Resolution Semantics

### Index construction
On first resolution call (lazy, cached for the process lifetime — do not
rebuild per lookup):

1. Enumerate all `*.ini` files under `configs/reference/` and
   `configs/private/` (skip `defaults.ini`, `backfills.ini`; skip
   `configs/test/` entirely).
2. For each file, parse it **independently** — `configparser.ConfigParser()
   .read([DEFAULTS_PATH, this_file])` — one parser instance per file. Do
   **not** read multiple target files into a single shared `ConfigParser`;
   that would let one file's `[DEFAULT]` section leak into another's
   sections.
3. Record every non-DEFAULT section name (lowercased) → list of
   `(file_path, original_section_name)`. A section name may legitimately
   appear in more than one file — that's a supported case, not an error
   (see Ambiguity below).

### Bare name resolution — `tassall VFINX`
- Look up `vfinx` in the index.
- Zero matches → `ModelError`, same as today's missing-file error.
- One match → resolve normally.
- **Multiple matches → run all of them**, each as an independent
  `RunSpec`, each labeled with its source file for disambiguation in
  output (e.g. `VFINX [assets.ini]`, `VFINX [private/vfinx-live.ini]`).
  This is intentional, not an error — the user may deliberately maintain
  the same model name in more than one file (e.g. a private override of a
  reference model).

### Filename resolution — `tassall assets.ini`
- Detected by `.ini` suffix on the positional argument.
- Resolves to **every section** in that file (excluding `[DEFAULT]`).
- Search `configs/reference/` then `configs/private/` for a file with that
  name if no path separator is given; support a relative/absolute path if
  one is given.

### Explicit file:section — `tassall assets.ini:VFINX`
- Resolves to exactly one model, unambiguous. This is the required form
  when `--sweep` is combined with a name that would otherwise be ambiguous
  across files.

### `--all`
- Resolves to every section in every file in scope (per index construction
  above). No sweep allowed in combination (see below).

### Case sensitivity
- All resolution (filenames and section names) is case-insensitive.
- File contents (section header casing as written, e.g. `[TDM-ETF]`) are
  preserved as-is for display/logging — only the lookup key is lowercased.

## `--sweep` Restriction

`--sweep` requires the resolved target set to contain **exactly one**
model. Enforce this as a single check performed *after* resolving all
positional arguments, before any run begins:

```
if args.sweep and len(resolved_targets) != 1:
    parser.error(
        "--sweep requires exactly one resolved model. "
        "Use file.ini:SECTION to disambiguate or target a single model."
    )
```

This applies uniformly regardless of *why* there were multiple targets —
ambiguous bare name, filename expansion, or `--all`. Do not special-case
any of these paths differently; one check covers all of them.

This is a behavior change from the current CLI epilog example
(`tassall TDM ADM --sweep lbp_lengths=[1-12]` → 24 runs across two named
models). Update the epilog text in `cli.py` to remove that example and
replace it with a single-model sweep example. Also update or remove the
corresponding test(s) in `test_cli_sweep.py` that assert multi-model sweep
expansion — replace with a test asserting the new error is raised.

## `--dry-run`

New flag. When present:
- Resolve all positional args + `--sweep` expansion into the final list of
  `RunSpec` objects, exactly as `run_batch()` would.
- Print the resolved list (model name, source file, variant label) and the
  total count.
- Do **not** call `Orchestrator.run_batch()` — no market data fetch, no
  simulation, no Excel output.
- Exit 0.

This is independent of the `--sweep` restriction — `--dry-run` works with
`--all`, filename expansion, or ambiguous bare names, since none of those
are illegal on their own (only in combination with `--sweep`).

## `ModelStore` API Changes

`ModelStore.load(model_name, config_dir=None)` signature and behavior for
the single-unambiguous-model case should remain backward compatible with
existing callers and tests where possible. Add:

- `ModelStore.resolve(target, config_dir=None) -> list[tuple[Path, str]]`
  — new method implementing the bare-name / filename / file:section
  grammar above. Returns a list of `(file_path, section_name)` pairs (list
  because bare names can be ambiguous).
- `ModelStore.load_section(file_path, section_name) -> Model` — loads and
  hydrates one specific section from one specific file, reusing the
  existing `_hydrate()` logic unchanged.
- Existing `ModelStore.load(model_name, config_dir=None)` becomes a thin
  wrapper: resolve, and if exactly one match, load it; if zero or multiple,
  raise `ModelError` with a message pointing at the new explicit forms.
  (Callers needing multi-match behavior — i.e. `cli.py` — should call
  `resolve()` + `load_section()` directly instead of `load()`.)

`config_dir` parameter behavior (explicit override) is unchanged — when
passed, resolution is scoped to just that directory, same as today.

## Acceptance Criteria / Tests

Add to `test_model_store.py`:
- Multi-section file: `[DEFAULT]` in a file cascades to its own sections
  but not to sections in a different file parsed in the same test.
- Bare name with one match resolves correctly.
- Bare name with zero matches raises `ModelError`.
- Bare name with matches in two files returns both, each tagged with its
  source file.
- Filename resolution returns all sections in a file, correct count.
- `file.ini:SECTION` resolves to exactly one model regardless of ambiguity
  elsewhere.
- Case-insensitivity: `TDM-ETF`, `tdm-etf`, `Tdm-Etf` all resolve
  identically.
- Global `defaults.ini` → file-local `[DEFAULT]` → section override order
  is respected (section wins over file-DEFAULT wins over global-DEFAULT).

Add to `test_cli_sweep.py`:
- `--sweep` with a filename target → `parser.error` / SystemExit.
- `--sweep` with `--all` → `parser.error` / SystemExit.
- `--sweep` with an ambiguous bare name (matches 2 files) → `parser.error`.
- `--sweep` with `file.ini:SECTION` → still works as before.
- `--dry-run` prints resolved list and does not invoke
  `Orchestrator.run_batch` (mock/spy the orchestrator call).
- Remove or rewrite the old multi-model-plus-sweep expansion test that
  contradicts the new restriction.

Add to `test_orchestrator.py` if `run_batch`/`RunSpec` construction from
resolved multi-match targets needs coverage beyond what `cli.py` tests
already cover.

## Config Migration (last step)

After tests pass against the new resolution logic:
1. Consolidate individual asset files into `configs/reference/assets.ini`
   (one `[SECTION]` per instrument, shared `[DEFAULT]` for common fields
   like `source`, `start_date`, `benchmark_ticker`).
2. Consolidate static portfolio files into `configs/reference/portfolios.ini`
   similarly.
3. Consolidate TDM/ADM/BAA variant families into their respective
   `*-variants.ini` files.
4. Leave `configs/private/` untouched — one file per model, as today.
5. Update `docs/ARCHITECTURE.md` and `AGENTS.md` project structure section
   to reflect the new `configs/reference/` contents and the resolution
   grammar (bare name / filename / `file:section` / `--all`).
6. Append the DECISIONS.md addendum described above.

## Explicitly Deferred

- The `buy_and_hold.py` / `model.tickers` `IndexError` bug reported
  separately is NOT part of this doc. It should resolve itself once
  `assets.ini` sections explicitly declare `offensive_tickers`, but verify
  this — do not assume it is fixed without running the reproduction case
  from the bug report.
- `instrument_set` abstraction, model registry/DB, PV-vs-Tiingo config
  consolidation — all separate, later features.
