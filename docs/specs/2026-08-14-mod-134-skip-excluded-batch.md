# Skip `status: excluded` models from implicit batch runs (#134)

**Type:** mod - implicit batches (`--all`, filename expansion) skip `status: excluded` models by default; `--with-excluded` opts them back in.
**Files:** `src/tassall/model_store/model_store.py`, `src/tassall/presentation/cli.py`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`, `docs/layers/presentation.md`, tests.
**Branch:** mod/skip-excluded-batch  (this PR closes #134)
**Status:** draft v3 (review #2 folded); awaiting re-review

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
  reference, `docs/layers/model-store.md` resolution grammar,
  `docs/layers/presentation.md` (the CLI flag and its effect on target
  resolution / dry-run / sweep target counting).
- Tests.

Out of scope:

- No change to explicit-by-name (`VFINX`) or file:section (`file.ini:SECTION`)
  resolution: excluded still runs there, with or without the flag.
- No change to `--sweep` semantics beyond the incidental effect that its
  single-target restriction is checked against the post-filter resolved set
  when the swept target is an *implicit* form (filename or `--all`); see
  Design -> Edge cases.
- No change to `benchmark` handling: benchmark models always run in batches.
- No change to output color-coding of excluded/benchmark models.
- No new model status values; `ALLOWED_MODEL_STATUSES` is unchanged.

## Design

### Naming and parameter default

The CLI flag and the internal parameter use the same word for consistency:
`--with-excluded` (argparse dest `with_excluded`) threads through as a
`with_excluded` parameter on the resolution methods.

The resolution-method default is **non-filtering** (`with_excluded: bool =
True`), which preserves the current behavior of every existing caller,
including `ModelStore.load()`. Only the CLI passes the actual flag value:
`args.with_excluded` defaults to `False` (argparse `store_true`), so an
implicit batch without the flag filters, and `--with-excluded` includes. The
argparse default (`False`) and the library default (`True`) differ on purpose:
`False` = "the user did not ask to include excluded", `True` = "a library
caller that did not opt into filtering gets the legacy full set". This is what
dissolves the `load()` zero-match hazard below.

Why the default matters (finding: `load()` zero-match): `ModelStore.load()`
delegates to `resolve()` and immediately indexes `matches[0]`. If `resolve()`
filtered by default, `load("file.ini")` on a file whose sole section is
`excluded` would resolve to `[]` and raise `IndexError`, breaking `load()`'s
documented `ModelError` contract. With the non-filtering default, `load()` and
the Orchestrator (which loads via the explicit `file.ini:SECTION` form) are
completely unaffected: `load()` never filters, so its contract is unchanged and
no zero-match guard is added to it. Filtering is exclusively a CLI-batch
behavior.

### Where the filter lives

The filter lives in the **model_store resolution layer**, which owns INI
parsing and the implicit-vs-explicit grammar distinction. This keeps `status`
reading inside the layer that already parses the INI, and keeps the CLI free of
grammar knowledge.

The four resolution kinds and their disposition. The last column is
**CLI-batch behavior with the flag absent** (i.e. the CLI passing
`with_excluded=False`) — it is *not* the resolution-method default. A
no-argument library call to `resolve()` / `resolve_all()` never filters
(library default `with_excluded=True`); filtering only happens when a caller
passes `with_excluded=False`, which the CLI does for an implicit batch when
`--with-excluded` is absent.

| Target form | Entry point | Kind | Excluded skipped in a CLI batch (no `--with-excluded`)? |
|---|---|---|---|
| `--all` | `resolve_all()` | implicit | yes |
| `adm.ini` | `resolve()` `.ini` filename branch | implicit | yes |
| `VFINX` | `resolve()` bare-name index lookup | explicit | no |
| `adm.ini:VFINX` | `resolve()` file:section branch | explicit | no |

Both `resolve()` and `resolve_all()` gain the `with_excluded` parameter, but
only the two *implicit* branches (`resolve_all()` aggregation and the `.ini`
filename branch of `resolve()`) consult it and apply the filter. The bare-name
and file:section branches ignore the parameter entirely — naming a specific
model always runs it, whatever `with_excluded` is. The index built for
bare-name lookups stays the complete, unfiltered map (see "Reading status"
below); filtering is never baked into the index.

### Reading status without hydrating a Model

`_sections_in_file()` already builds a `ConfigParser` (with the `defaults.ini`
baseline) per file and returns its section names. Reading each section's
`status` is available from that same parse — no Model hydration, no market-data
fetch. Because the parse is defaults-baselined, a `status` set in a file's
`[DEFAULT]` (or in the global `defaults.ini`) is inherited by its sections,
exactly as hydration reads it (`_parse_core` uses the same `raw.get(...)`
through the same baseline). Resolution-time status reading must therefore
produce the same effective status hydration would — an inherited
`status: excluded` skips the inheriting sections. This parity is a required
test (see Tests).

Normalize with the existing rule (`raw.get("status", "").strip().lower()`);
do NOT call `validate_model_status()` here — resolution must not raise on a bad
status value that hydration will report with a better message. Treat any value
whose normalized form is exactly `"excluded"` as excluded; everything else
(including `benchmark`, blank, or an unrecognized value) is kept.

A section is skipped when: `with_excluded` is `False` **and** its effective
normalized status is exactly `"excluded"`.

**Single-parse invariant (finding: parse-once ambiguity).** The status read
must not build a second `ConfigParser` for any scanned model INI within a
resolution call, and must not alter the index used for bare-name lookups.
Precisely: *each scanned model INI is read into a `ConfigParser` at most once
per resolution call.* The `defaults.ini` baseline read that every file-specific
parse performs (per the existing `config.read([self._defaults_path,
file_path])` pattern) is inherent to that pattern and is not counted — it is not
a per-model-file parse. Concretely:

- The bare-name **index stays the complete, unfiltered** section map. Filtering
  is applied by `resolve_all()` and the filename branch *after* the fact, using
  status data — never by dropping entries from the index.
- Capture status during the **existing** per-file parse rather than adding a
  second parse. The recommended shape: have `_sections_in_file()` (or a sibling)
  yield `(path, section, status)` triples so `_build_index()` can populate both
  the index (dropping status) and a per-file status map in one pass, and the
  filename branch gets status inline from the same call. `_lookup_section_in_file`
  and any other current consumer of `_sections_in_file()` are updated to ignore
  the extra status field. An equivalent single-parse mechanism (e.g. a memoized
  per-file `dict[str, str]` status cache populated during index build) is
  acceptable; Codex picks one. The invariant is what matters: **cold
  `resolve_all()` reads each scanned model INI into a `ConfigParser` exactly
  once, and the bare-name index remains unfiltered.** This is asserted by a
  parse-count test (see Tests).

### `resolve_all()` and the filename branch

- `resolve_all(config_dir=None, with_excluded=True)`: after gathering all
  `(path, section)` pairs from the (unfiltered) index, drop those whose
  effective status is `excluded` unless `with_excluded`. Read status from the
  status data captured during index build (no re-parse). Preserve the existing
  deterministic sort.
- `resolve(target, config_dir=None, with_excluded=True)`: the parameter is
  accepted on the method but only consulted in the `.ini` filename-expansion
  branch. In that branch, filter the sections of the file by their effective
  status, reading status from the same parse that lists the sections. The
  file:section and bare-name branches ignore `with_excluded` entirely.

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
- `--sweep` interaction. `--sweep` is *not* a target form; it is a mode applied
  to whatever the positional target resolves to, and its filtering follows the
  underlying target's kind:
  - Sweep over an **explicit** target (bare name or `file.ini:SECTION`): never
    filtered, so an excluded model is swept normally.
  - Sweep over an **implicit** target (a filename, or `--all`): the sections are
    filtered *before* `_check_sweep_restriction` runs. So a filename that would
    resolve to several sections but reduces to exactly one after excluded ones
    are dropped now *passes* the single-target check (and sweeps that one
    model), where previously it failed as multi-target; `--with-excluded`
    restores the pre-filter set and the original count. This is consistent
    (sweep operates on what actually resolved) and needs no special handling;
    it is called out here and covered by a test.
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

1. `model_store.py`: capture per-section status during the existing per-file
   parse (single-parse invariant above); add `with_excluded=True` to
   `resolve_all()` and `resolve()`; apply the filter at the two implicit sites
   only, leaving the bare-name index unfiltered.
2. `cli.py`: register `--with-excluded`; thread it through `_resolve_targets()`
   into the two resolution calls.
3. Docs + tests.

## Tests

Model-store resolution (unit, no market data). Note the argument on every
filtering assertion: filtering happens only when a caller passes
`with_excluded=False`; a no-argument call uses the non-filtering library default
(`with_excluded=True`).

- **Library default is non-filtering:** a no-argument `resolve_all()` and a
  no-argument `resolve("file.ini")` both return the full set including
  `status: excluded` (locks the library/CLI default split).
- `resolve_all(with_excluded=False)` drops `status: excluded` sections; keeps
  blank and `benchmark`.
- `resolve_all(with_excluded=True)` returns the full set including excluded.
- `resolve("file.ini", with_excluded=False)` drops excluded;
  `resolve("file.ini")` (default) and `resolve("file.ini", with_excluded=True)`
  keep them.
- `resolve("file.ini:EXCLUDED_SECTION")` returns the excluded section regardless
  of `with_excluded` (explicit always runs).
- `resolve("BARE_EXCLUDED_NAME")` returns the excluded model regardless of
  `with_excluded` (explicit always runs).
- A file whose every section is excluded: `resolve("file.ini",
  with_excluded=False)` returns `[]`; the no-arg default and
  `with_excluded=True` return the full set.
- Status normalization: mixed-case / whitespace `status` (e.g. `  Excluded `)
  is treated as excluded; an unrecognized status value is kept (not skipped)
  and does not raise from resolution.
- Deterministic sort of `resolve_all(with_excluded=False)` is preserved after
  filtering.
- **Single-parse invariant:** a cold `resolve_all(with_excluded=False)` reads
  each scanned model INI into a `ConfigParser` exactly once — assert via a
  parse-count probe (e.g. patch/spy `configparser.ConfigParser.read` or the
  `_sections_in_file` parse site and assert one call per scanned model file;
  the `defaults.ini` baseline read is not counted as a per-model-file parse).
- **`[DEFAULT]` inheritance parity:** a `status: excluded` set in a file's
  `[DEFAULT]` (or in the global `defaults.ini`) causes the inheriting sections
  to be filtered by `resolve_all(with_excluded=False)` / `resolve("file.ini",
  with_excluded=False)`, and to be kept with `with_excluded=True` — i.e.
  resolution's effective status matches what hydration reads. Also cover a
  section-level status that overrides an inherited default.
- **`load()` is unaffected:** `load("file.ini")` on a file whose sole section is
  `excluded` still returns that Model (no filtering, no `IndexError`) —
  `load()`'s `ModelError`/`Model` contract is unchanged by this change.
- **Index stays unfiltered:** after a `resolve_all(with_excluded=False)` that
  drops excluded sections, a subsequent bare-name `resolve("EXCLUDED_NAME")` on
  the same store instance still returns the excluded model (filtering did not
  mutate the cached index).

CLI (use the existing CLI test harness / dry-run path):

- `tassall --all --dry-run` omits excluded models from the printed run list;
  `tassall --all --with-excluded --dry-run` includes them.
- `tassall <file>.ini --dry-run` omits excluded; `--with-excluded` includes.
- `tassall <BARE_EXCLUDED> --dry-run` runs it (present in the list) without the
  flag.
- `--with-excluded` is a CLI-level no-op for both explicit forms: passing it
  with a bare-name target and with a `file.ini:SECTION` target changes nothing
  (same resolved set as without it).
- Filename target and `--all` resolving to only-excluded sections without
  `--with-excluded` each trigger the existing `No models resolved` parser error.
- **`--sweep` post-filter count:** a filename target with multiple sections that
  reduces to exactly one non-excluded section passes `_check_sweep_restriction`
  and sweeps that one model without `--with-excluded`; with `--with-excluded`
  the pre-filter multi-section set restores the multi-target sweep error.
- **Real-run parity:** the RunSpec set built for a non-dry `--all` (or filename)
  run matches the dry-run filtered set — verify the execution path filters, not
  only the dry-run print. (Assert on the built RunSpec list / stub the run so no
  market data is fetched.)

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
  `--with-excluded` is passed; explicit targets (bare name, `file.ini:SECTION`)
  always run; a `--sweep` follows its underlying target's kind (implicit target
  filters, explicit target does not); `benchmark` and blank unchanged.
- `docs/USAGE.md`: note the skip in the target-resolution / `--all` section and
  add `--with-excluded` to the flag reference; add a usage example
  (`tassall --all --with-excluded`).
- `docs/layers/model-store.md`: document that `resolve_all()` and the filename
  branch of `resolve()` filter `status: excluded` (parameter `with_excluded`,
  default non-filtering `True`; the CLI passes the flag value), that bare-name /
  file:section never filter, that `load()` is unaffected, and the single-parse /
  unfiltered-index invariant.
- `docs/layers/presentation.md`: document the `--with-excluded` CLI flag and its
  effect on `--all` / filename-target resolution, dry-run output, and `--sweep`
  target counting; note explicit targets are unaffected.
- `docs/DECISIONS.md`: short addendum recording the behavior change (newest
  first; never edit old entries).

## Files

- `src/tassall/model_store/model_store.py` - single-parse status capture +
  `with_excluded` param (default `True`) on `resolve_all()` and `resolve()`;
  filter at the two implicit sites; index stays unfiltered.
- `src/tassall/presentation/cli.py` - `--with-excluded` flag; thread through
  `_resolve_targets()`.
- `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
  `docs/layers/presentation.md`, `docs/DECISIONS.md` - doc updates.
- `tests/model_store/test_model_store.py` (resolution tests) and the CLI test
  module - new cases per Tests.

## Deferred

- Any per-run "skipped N excluded" notice (explicitly declined).
- Filtering on any status other than `excluded` (e.g. a future `deprecated`
  tag) - not in scope; `benchmark` always runs.
- Surfacing `status` in the resolution return type for other consumers - not
  needed; the filter consumes it internally.
