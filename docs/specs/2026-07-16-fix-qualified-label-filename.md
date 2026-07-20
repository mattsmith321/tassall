# Qualified Resolution Label Leaking Into Filenames — BUGFIX

## Symptom

```
tassall vfinx --generate-excel
```

fails with `FileNotFoundError` while writing the Excel output. The
generated path is:

```
outputs\configs\reference\assets.ini:VFINX_Results_20260716T204153.xlsx
```

The fully-qualified `configs/reference/assets.ini:VFINX` resolution
string — correct as an internal `ModelStore` lookup key — is being used
verbatim as the `run_id` / output filename / console label. `/` creates
spurious subdirectories and `:` is an invalid Windows filename character,
so the file write fails.

Note that `MarketData` logs `fetching ... for model 'VFINX'` correctly —
the hydrated `Model.name` is right. The bug is confined to whatever
variable carries the *resolved target string* (likely `spec.model_name`
on `RunSpec`, or equivalent — check current `orchestrator.py`, this may
have shifted since the multi-section resolution feature landed) being
reused downstream for filesystem-facing purposes it was never meant for.

## Root Cause

Two related mistakes from the multi-section resolution feature:

1. The qualified `file:section` form is applied **unconditionally** to
   every resolved run, including the single-match / unambiguous case
   shown above. Per the original design, this qualifier should only ever
   be attached when a bare name resolves to matches in **2 or more**
   files — the ambiguous case. A single unambiguous match, or an
   explicit `file:section` invocation, has nothing to disambiguate and
   should display as the plain model name.
2. Even in the genuinely ambiguous case, the intended format was
   `NAME (file.ini)` — short filename only, parenthetical — not a full
   relative path joined with `:`. Locate wherever this label is
   constructed and fix the format regardless of the fix to (1).

## Fix

- **`run_id` and any output filename construction** (Excel output path,
  debug dump path, and the `[label]` used in log lines) must always use
  the hydrated `Model.name` (i.e. `config.name`, available after
  `ModelStore.load()`/`load_section()` returns) — never the raw resolved
  target string the user typed or the resolver produced internally.
  These are filesystem- and log-facing and must always be filesystem-safe.
- **The "Model" column in `RunSummaryRecord` / console summary / Excel
  summary workbook** should show:
  - Just the bare model name when resolution was unambiguous (the common
    case, including explicit `file:section` invocations — there's no
    ambiguity to communicate there either, the user already disambiguated
    it themselves).
  - `NAME (short_filename.ini)` only when a bare name matched sections in
    2+ files — use `Path(file_path).name`, not the full path, and no
    colon separator.
- Confirm whether the qualified form is still needed anywhere internally
  (e.g. as a `ModelStore` cache/lookup key) — if so, keep it scoped to
  that internal use and do not let it flow into `RunSpec.model_name` (or
  wherever it currently lives) if that field is also read for
  display/filesystem purposes elsewhere. If a clean fix requires splitting
  into two fields (e.g. `resolved_key` for internal lookup vs.
  `display_name` for output/filenames), do that rather than overloading
  one field for both purposes — that overloading is what caused this bug.

## Test Coverage

Add to whichever test file covers the resolution feature (`test_cli_sweep.py`
and/or `test_orchestrator.py`, `test_model_store.py`):

- Bare unambiguous name (e.g. `tassall VFINX` where `VFINX` exists in
  exactly one file) produces a `run_id` / output filename equal to
  `VFINX_Results_{timestamp}...` — no path fragments, no colon, no
  qualifier of any kind.
- Explicit `file.ini:SECTION` invocation likewise produces a filename
  using just the bare section name — no path fragments.
- A genuinely ambiguous bare name (matches in 2 files) produces:
  - Filesystem-safe `run_id`/filenames for each of the two runs (must not
    collide silently — confirm current behavior and decide whether a
    file-derived disambiguator is needed in the filename itself, as a
    separate concern from the display label; flag back if this needs a
    design decision rather than guessing).
  - A console/summary "Model" column value in the `NAME (file.ini)` format
    for both runs.
- Re-run the exact reproduction command from this doc's Symptom section
  as a regression test once fixed.

## Out of scope

- No changes to the resolution *logic* itself (which files/sections match
  a given name) — this is purely about what gets done with the resolved
  label afterward.
- No changes to the batch summary Excel feature or its recent color/CF
  tweaks — unrelated, do not touch `excel.py`'s conditional formatting
  code while fixing this.
