# Skip `status: excluded` models from implicit batch runs (#134)

**Type:** mod - implicit batches (`--all`, filename expansion) skip `status: excluded` models by default; `--with-excluded` opts them back in.
**Files:** `src/tassall/model_store/model_store.py`, `src/tassall/presentation/cli.py`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`, tests.
**Branch:** mod/skip-excluded-batch  (this PR closes #134)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`status: excluded` is annotation-only today: excluded models still run when
gathered by `--all` or filename expansion, and the tag only color-codes output
(`docs/MODEL-CONFIG.md`). Excluded models exist precisely because they were not
carried forward, so running them on every implicit batch wastes time and
clutters the batch summary that ranking is done against.

This change makes implicit batches skip `status: excluded` models by default,
with a `--with-excluded` flag to include them. Explicitly-named targets are
unaffected: naming a model is an intent signal that always runs it.

## Scope

In scope:

- New `--with-excluded` CLI flag (argparse dest `with_excluded`).
- Skip `status: excluded` models for the two *implicit* resolution paths:
  `--all` (`resolve_all()`) and bare-filename expansion (the `.ini` branch of
  `resolve()`).
- `--dry-run` reflects the filtered set (filter happens at resolve time, before
  RunSpec construction, so dry-run and the real run agree).
- Doc updates: `docs/MODEL-CONFIG.md` status row, `docs/USAGE.md` target/flag
  reference, `docs/layers/model-store.md` resolution grammar.
- Tests.

Out of scope:

- No change to explicit-by-name (`VFINX`) or file:section (`file.ini:SECTION`)
  resolution: excluded still runs there, with or without the flag.
- No change to `--sweep` semantics beyond the incidental effect that its
  single-target restriction is checked against the post-filter resolved set
  (see Design → Edge cases).
- No change to `benchmark` handling: benchmark models always run in batches.
- No change to output color-coding of excluded/benchmark models.
- No new model status values; `ALLOWED_MODEL_STATUSES` is unchanged.

## Design

### Naming

The CLI flag and the internal parameter use the same word for consistency:
`--with-excluded` (argparse dest `with_excluded`) threads through as a
`with_excluded: bool = False` parameter on the resolution methods. Default
`False` = skip excluded in implicit batches.

### Where the filter lives

The filter lives in the **model_store resolution layer**, which owns INI
parsing and the implicit-vs-explicit grammar distinction. This keeps `status`
reading inside the layer that already parses the INI, and keeps the CLI free of
grammar knowledge.

The four resolution kinds and their disposition:

| Target form | Entry point | Kind | Skip excluded by default? |
|---|---|---|---|
| `--all` | `resolve_all()` | implicit | yes |
| `adm.ini` | `resolve()` `.ini` filename branch | implicit | yes |
| `VFINX` | `resolve()` bare-name index lookup | explicit | no |
| `adm.ini:VFINX` | `resolve()` file:section branch | explicit | no |

Only the two implicit entry points gain a `with_excluded` parameter and apply
the filter. The bare-name and file:section branches are never filtered, even
when `with_excluded=False` — naming a specific model always runs it.

### Reading status without hydrating a Model

`_sections_in_file()` already builds a `ConfigParser` (with the `defaults.ini`
baseline) per file and returns its section names. Reading each section's
`status` is available from that same parse — no Model hydration, no market-data
fetch.

Add a small private helper that returns section-name -> normalized status for a
file, e.g.:

```python
def _section_statuses(self, file_path: Path) -> dict[str, str]:
    """Map section name -> normalized `status` for one file, reusing the
    same defaults-baselined ConfigParser as _sections_in_file()."""
```

Normalize with the existing rule (`raw.get("status", "").strip().lower()`);
do NOT call `validate_model_status()` here — resolution must not raise on a bad
status value that hydration will report with a better message. Treat any value
whose normalized form is exactly `"excluded"` as excluded; everything else
(including `benchmark`, blank, or an unrecognized value) is kept. Reuse the
existing per-file parse where practical so a file is not parsed twice in one
resolution.

A section is skipped when: `with_excluded` is `False` **and** its normalized
status is exactly `"excluded"`.

### `resolve_all()` and the filename branch

- `resolve_all(config_dir=None, with_excluded=False)`: after gathering all
  `(path, section)` pairs, drop those whose status is `excluded` unless
  `with_excluded`. Group the status lookups by file so each file is parsed once.
  Preserve the existing deterministic sort.
- `resolve(target, config_dir=None, with_excluded=False)`: the parameter is
  accepted on the method but only consulted in the `.ini` filename-expansion
  branch. In that branch, filter `_sections_in_file(file_path)` by status.
  The file:section and bare-name branches ignore `with_excluded` entirely.

Public return types are unchanged (`list[tuple[Path, str]]`): status is read
and consumed internally for filtering, never surfaced in the return, so nothing
ripples into the CLI, RunSpec construction, or the dry-run display.

### CLI wiring

- Register `--with-excluded` (`action="store_true"`), help text: "Include
  `status: excluded` models in implicit batch runs (`--all`, filename
  expansion); explicitly-named targets always run regardless."
- Thread `args.with_excluded` into `_resolve_targets(...)`, which passes it to
  `resolve_all(..., with_excluded=...)` and `resolve(target, ...,
  with_excluded=...)`. Passing it to `resolve()` for every target is safe: it
  is a no-op for bare-name and file:section targets.

### No skip notice

Skipping is silent by decision: the tag literally reads `excluded`, so a dropped
model is self-explanatory, and a per-run notice would be unwanted noise. Do NOT
print or log a "skipped N" message.

### Edge cases

- `--with-excluded` without an implicit batch (e.g. `tassall VFINX
  --with-excluded`): harmless no-op — bare-name resolution never filters. No
  error, no warning.
- `--sweep` on a filename target: the `--sweep` single-target restriction
  (`_check_sweep_restriction`) already runs against the resolved set, which is
  now the post-filter set. This is consistent (sweep operates on what actually
  resolved) and needs no special handling. `--sweep` is normally used with an
  explicit single model, where the filter is a no-op anyway.
- A file whose sections are *all* excluded, targeted by filename without
  `--with-excluded`: resolves to an empty list. The existing
  `if not resolved: parser.error("No models resolved ...")` guard in the CLI
  fires. Acceptable — the user can add `--with-excluded` or name a section.
  Confirm this path in tests.
- `--all` with everything excluded: same empty-resolution path; acceptable.

### Supersession

No `docs/DECISIONS.md` entry is superseded; this is a new behavior. Add a short
DECISIONS addendum at close recording that `status: excluded` moved from
annotation-only to skipped-in-implicit-batches with a `--with-excluded` escape
hatch (see Docs).

## Implementation

Single tier:

1. `model_store.py`: add `_section_statuses()` (or equivalent single-parse
   status reader); add `with_excluded` to `resolve_all()` and `resolve()`;
   apply the filter at the two implicit sites only.
2. `cli.py`: register `--with-excluded`; thread it through `_resolve_targets()`
   into the two resolution calls.
3. Docs + tests.

## Tests

Model-store resolution (unit, no market data):

- `resolve_all()` default drops `status: excluded` sections; keeps blank and
  `benchmark`.
- `resolve_all(with_excluded=True)` returns the full set including excluded.
- `resolve("file.ini")` (filename) default drops excluded; `with_excluded=True`
  keeps them.
- `resolve("file.ini:EXCLUDED_SECTION")` returns the excluded section regardless
  of `with_excluded` (explicit always runs).
- `resolve("BARE_EXCLUDED_NAME")` returns the excluded model regardless of
  `with_excluded` (explicit always runs).
- A file whose every section is excluded: `resolve("file.ini")` returns `[]`
  by default, full set with `with_excluded=True`.
- Status normalization: mixed-case / whitespace `status` (e.g. `  Excluded `)
  is treated as excluded; an unrecognized status value is kept (not skipped)
  and does not raise from resolution.
- Deterministic sort of `resolve_all()` is preserved after filtering.

CLI (use the existing CLI test harness / dry-run path):

- `tassall --all --dry-run` omits excluded models from the printed run list;
  `tassall --all --with-excluded --dry-run` includes them.
- `tassall <file>.ini --dry-run` omits excluded; `--with-excluded` includes.
- `tassall <BARE_EXCLUDED> --dry-run` runs it (present in the list) without the
  flag.
- Filename target resolving to only-excluded sections without `--with-excluded`
  triggers the existing `No models resolved` parser error.

Acceptance: full suite green; the CI gate set (see Constraints) passes; a real
`tassall --all --dry-run` shows excluded models dropped and `--with-excluded`
restores them.

## Constraints

- Layer boundaries (CLAUDE.md): resolution/filtering stays in the model_store
  layer; the CLI only threads the flag through. No status peeking added to the
  Orchestrator or later layers.
- `ALLOWED_MODEL_STATUSES` and `validate_model_status()` are unchanged; do not
  validate status during resolution.
- Registry/behavioral contracts: `--all`, bare-name, filename, and file:section
  grammar are otherwise unchanged.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 on touched
  functions. Watch `resolve()` and `resolve_all()` complexity when adding the
  branch; extract the status filter into a helper rather than inflating them.
- No em-dashes in prose, code, comments, or log strings (house style).
- Run the full CI gate set locally before the branch is handed to `/close-issue`.

## Docs

Update in the same session as the code:

- `docs/MODEL-CONFIG.md`: rewrite the `status` row - `excluded` now skips the
  model in implicit batch runs (`--all`, filename expansion) unless
  `--with-excluded` is passed; explicitly-named / `--sweep` targets still run;
  `benchmark` and blank unchanged.
- `docs/USAGE.md`: note the skip in the target-resolution / `--all` section and
  add `--with-excluded` to the flag reference; add a usage example
  (`tassall --all --with-excluded`).
- `docs/layers/model-store.md`: document that `resolve_all()` and the filename
  branch of `resolve()` filter `status: excluded` by default (with
  `with_excluded`), and that bare-name / file:section never filter.
- `docs/DECISIONS.md`: short addendum recording the behavior change (newest
  first; never edit old entries).

## Files

- `src/tassall/model_store/model_store.py` - status reader + `with_excluded`
  param on `resolve_all()` and `resolve()`; filter at the two implicit sites.
- `src/tassall/presentation/cli.py` - `--with-excluded` flag; thread through
  `_resolve_targets()`.
- `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
  `docs/DECISIONS.md` - doc updates.
- `tests/model_store/test_model_store.py` (resolution tests) and the CLI test
  module - new cases per Tests.

## Deferred

- Any per-run "skipped N excluded" notice (explicitly declined).
- Filtering on any status other than `excluded` (e.g. a future `deprecated`
  tag) - not in scope; `benchmark` always runs.
- Surfacing `status` in the resolution return type for other consumers - not
  needed; the filter consumes it internally.
