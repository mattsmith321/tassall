# Rename `Model.title` to `Model.name` and keep it always filled (#378)

**Type:** refactor - the label gets the same word as its INI key, and is never empty
**Files:** `src/tassall/contracts.py`, the Model Store line that fills the
field, the three `src` files that read it, `src/tassall/presentation/cli.py`
and `src/tassall/orchestrator.py` for the override handling, tests, docs
(see Files)
**Prerequisite:** #377 (merged as `75ba176`)
**Branch:** refactor/model-name  (this PR closes #378)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Step 2 of a three-step naming cleanup. The table shows where the names stand
on `main` at `75ba176`, after step 1:

| Concept | In the INI | In code today |
|---------|------------|---------------|
| Section key (the model's identity) | `[Sector]` | `Model.key` (#377) |
| Label | `name: Sector Rotation` | `Model.title` |
| Sweep label | none (set by a sweep) | `RunSpec.variant` |
| Text of the summary's Model column | none | `RunSpec.display_name`, "summary name" in the docs |

Two things are wrong with the label:

1. **The word.** The INI key is `name` and the field is `title`.
2. **It can be empty.** Each place that shows a model to a reader therefore
   works out "label, or else something" for itself, and they do not all use
   the same rule:

   | Place | Rule it applies today |
   |-------|-----------------------|
   | `analytics.py`, a blend's sleeve rows | label, else key |
   | `web.py`, report page heading | label, else summary name |
   | `web.py`, models page row, error list and sleeve tag | label, else summary name |

This change renames the field to `Model.name` and makes it always filled: it
holds the `name:` value, or the key when there is none. After it there are
two fields to think about: `Model.key` when the identity is needed and
`Model.name` when a person reads it. No display works out a fallback.

The three steps:

1. **#377 (merged):** `Model.name` became `Model.key`.
2. **This change (#378):** `Model.title` becomes `Model.name`, always filled.
3. **#379:** one term for the summary's Model column text.

The owner's research workspace was updated for step 1 before this step
started. Nothing there reads the label field.

## Scope

In scope:

- The field rename on `Model` and the rule that fills it (D1).
- The same rename on the three records that carry a copy of the label (D2).
- Every read of those four fields in `src` and `tests` (D3).
- The places that reach the field by its name as text (D4).
- The override handling for `title` and `name` (D5).
- The display sites, which stop working out a fallback (D6).
- Docstrings, comments and docs that name the field (see Docs).

Out of scope:

- The INI files and the INI keys. `name:` stays `name:`.
- **Excel.** `excel.py` is not touched. The workbook keeps showing the key
  (`_model_display` returns `model.key`). Using the name in Excel stays
  deferred, as recorded in the #346 spec.
- **The field names inside the site's page data**, and `site.js`. The page
  data keeps its shape (D7). The tidy is in #379.
- `examples/site/`. It is not rebuilt here.
- Every `model_name` field and parameter, `RunSpec.display_name` and the
  term "summary name". That is #379.
- Any output other than the two things listed under "What a user can see
  change" below.

**What a user can see change.** Only these:

1. The override errors for `title` (D5).
2. One display case that no catalog has today: a key that exists in two
   files (D6).

## Design

### D1. The field on `Model`, and the rule that fills it

In `src/tassall/contracts.py`, class `Model`, the field keeps its position
and its default:

```python
    name: str = ""  # the label: the INI name value, or the key when there is none
```

`Model` gains a hook:

```python
    def __post_init__(self) -> None:
        """Fill the name from the key when no label was given."""
        if not self.name.strip():
            self.name = self.key
```

Rules:

- **Empty or only whitespace counts as no label.** The name becomes the key.
- **A label is stored as given.** The hook does not trim it. The Model Store
  already trims the INI value before it builds the `Model`.
- **The rule holds for every `Model`**, including the ones tests build by
  hand. That is why it lives on the dataclass and not in the Model Store
  (owner decision). `contracts.py` already has one hook of this kind, on
  `PriceData`.
- **`Model` stays a plain, non-frozen `@dataclass`.** No alias, property or
  compatibility shim named `title` is added.
- **The fill happens once, when the object is built.** `dataclasses.replace`
  runs the hook again, but by then the name is filled, so a copy keeps its
  name. In particular a copy made with a new key keeps the old name. No code
  in `src` copies a model under a new key or assigns to `model.key`, and
  `--set key=` is refused (#377), so this cannot happen in a run. Add one
  sentence to the `Model` docstring that says so.

**Accepted consequence (owner decision).** Code can no longer tell "no
`name:` was set" from "the name equals the key". Nothing needs the
difference.

**A blank `name:`.** A section that sets `name:` to nothing still cancels a
label inherited from `[DEFAULT]` (#346, D11). The Model Store passes the
empty string and the hook fills the key. No output changes, because every
display already showed a blank label as the key.

### D2. The three records that carry a copy of the label

| Field today | Becomes | Notes |
|-------------|---------|-------|
| `RunSummaryRecord.title: str = ""` | `name: str = ""` | same position; gains the hook below |
| `SleeveSignal.title: str` | `name: str` | same position, still required |
| `SleeveMove.title: str` | `name: str` | same position, still required |

Two comments in `contracts.py` say "sleeve title": on
`FundAllocation.owners` and on `BlendAllocation.blocked_sleeve`. Each
becomes "sleeve name".

**`RunSummaryRecord` is always filled too.** It is a plain, non-frozen
`@dataclass` and gains:

```python
    def __post_init__(self) -> None:
        """Fill the name from the summary name when none was given."""
        if not self.name:
            self.name = self.model_name
```

Why: a model that fails to load has no `Model`, so its record has no label
to copy. Today the record's label is empty in that case and the site falls
back to the summary name. The owner decided the record's name is filled with
the summary name instead, so the site reads a field that is always filled.
Putting the rule on the record, as D1 does for `Model`, also covers the
records tests build by hand.

How the Orchestrator fills it:

- `_build_summary_record` passes `name=config.name`. That is never empty, so
  the hook does nothing.
- `_build_failure_record` passes `name=config.name if config is not None
  else ""`. With no model the hook fills the summary name.

Add one sentence to the `RunSummaryRecord` docstring: `name` is the model's
name, or the summary name for a model that failed to load.

`RunSummaryRecord` then holds `model_name` (the summary name) beside `name`
(the model's name). That pair is awkward and is accepted for one step: #379
renames the first.

`SleeveSignal` and `SleeveMove` are frozen, their field is required, and
Analytics always passes a value. They get no hook.

### D3. Reads of the four fields

Rename by type, never by text search. `title` is an ordinary word and many
other things use it (D8).

The method is the one #377 used: rename the four fields in `contracts.py`
first and let `mypy src/` list what breaks. On `main` at `75ba176` that
gives 19 errors in 3 files:

| File | Lines (at `75ba176`) | What |
|------|----------------------|------|
| `analytics/analytics.py` | 442 | `run.model.title or run.model.key` (D6) |
| `analytics/analytics.py` | 624, 735 | `row.title` on a `SleeveSignal` |
| `analytics/analytics.py` | 651 | `position.move.title` on a `SleeveMove` |
| `orchestrator.py` | 1382 and 1403, 1967 and 1974 | the `title=` keyword of the two `RunSummaryRecord(...)` calls, and `config.title` on its right-hand side (D2) |
| `presentation/web.py` | 479 | `sleeve.title` on a `SleeveSignal` |
| `presentation/web.py` | 579, 581, 590, 609, 614, 627 | `.title` on a `SleeveMove` |
| `presentation/web.py` | 865 | `model.title or summary_name` (D6) |
| `presentation/web.py` | 1168, 1176, 1220 | `.title` on a `RunSummaryRecord` (D6) |

Each `.title` becomes `.name`. The lines marked D6 also lose their fallback.

Local variables that are called `title` because they hold a heading may keep
that name. For example in `render_report` the local `title` is passed to
`_page` as the page title. In `_sleeve_signal` in `analytics.py` the local
that holds the sleeve's name is renamed to `name`.

`mypy` checks `src` only. Tests are covered in the Tests section.

### D4. Uses that reach the field by its name as text

The type check cannot see these. Each is listed with its required end state.

1. **`model_store/model_store.py`, line 911.** The loader builds a dict of
   keyword arguments that is later passed to `Model(...)` as `**core`. Its
   entry `title=raw.get("name", "").strip()` becomes
   `name=raw.get("name", "").strip()`. The trim stays here.
2. **`orchestrator.py`, `_partition_overrides`.** `non_overridable_fields`
   becomes `{"key", "name", "family", "open_run", "warmup_days"}`. The
   explicit `if "title" in flat_overrides` refusal is removed (D5). The
   `name` and `key` refusals stay as they are.
3. **`presentation/cli.py`, `_publish_specs`.** `"title"` leaves the
   `forbidden` set, which becomes
   `{"key", "name", "family", "warmup_days", "open_run"}`.
4. **`presentation/cli.py`, `_model_field_types()`.** The two lines #377
   added are removed: the comment and `_MODEL_FIELD_TYPES["name"] = str`.
   `name` is now a real field typed `str`, so `get_type_hints(Model)`
   supplies the entry.

Not changed, although they are text: the dict keys `title` and `name` that
`web.py` writes into the page data (D7).

Checked and found to need nothing: there is no `getattr`, `asdict` or
field-by-field walk over `Model`, `RunSummaryRecord`, `SleeveSignal` or
`SleeveMove` that depends on the old word. `dataclasses.fields(Model)` in
`cli.py` and `orchestrator.py` builds lists of valid override names (D5).

### D5. Override handling

After the rename `title` is not a `Model` field. It gets no special
treatment anywhere: on every path it behaves exactly like any other unknown
name. `name` is a real field and behaves as it does today.

**`name`: nothing changes.** `--set name=X` parses and a real run is refused
with "Model field 'name' is display annotation read from the INI 'name' key
and cannot be overridden; edit the INI instead." `--sweep name=...` stops at
the parser as before, `[publish] set` with `name` is refused with "[publish]
set cannot override name", and an override dict with `name` is refused with
the wording above.

**`title`: every observable change.** Each "Today" cell was run against
`main` at `75ba176`. Each "After" cell is what the same input gives today
for a name that is not a field, such as `bogus`, and was run that way.

**The rule for any shape the table does not list:** the outcome is whatever
the same value gives today for a name that is not a field. The sweep parser
has several diagnostics that depend on the value's shape; `title` gets each
of them exactly as an unknown name does.

| Input | Today | After |
|-------|-------|-------|
| `--set title=X` | parses; the run is refused with "Model field 'title' is display annotation ..." in the failure summary, exit 0 | `Unknown Model field: 'title'` at parse time, exit 2, no summary |
| `--dry-run --set title=X` | previews "1 run(s) would be executed.", exit 0 | the same parse error, exit 2 |
| `[publish] set` with `title` | `[publish] set cannot override title`, exit 2 | `Unknown Model field: 'title'`, exit 2 |
| override dict with `title` | refused with the "display annotation" wording | refused with "Unknown Model field(s) in sweep overrides: ['title']" |
| `--sweep title=X` | "not sweepable via the numeric glob grammar", exit 2 | "No glob tokens found", exit 2 |
| `--sweep title={A,B}` | "not sweepable", exit 2 | `invalid literal for int()`, exit 2 |
| `--sweep title=[1-2]` or `title={1,2}` | "not sweepable", exit 2 | produces run specs; a real run starts the batch and every run fails with "Unknown Model field(s) in sweep overrides" |
| `--dry-run --sweep title=[1-2]` | "not sweepable", exit 2 | previews "2 run(s) would be executed.", exit 0 |
| `--sweep title=[2-1]`, an empty range | "not sweepable", exit 2 | produces no run spec. A real run hands the batch an empty list, prints a run summary with no rows and no failure row, exit 0 |
| `--dry-run --sweep title=[2-1]` | "not sweepable", exit 2 | previews "0 run(s) would be executed.", exit 0 |
| `--sweep title=[bad]`, a malformed token | "not sweepable", exit 2 | "Unrecognised sweep glob token: '[bad]'", exit 2 |
| `--sweep title=[1-2:0]`, a zero step | "not sweepable", exit 2 | "range() arg 3 must not be zero", exit 2 |
| `--sweep title=` with a special syntax, such as a tuple set `{1 2,3 4}` | that syntax's own error, exit 2 | unchanged: the special dispatch runs first |

In no row, before or after, does a run complete with the override applied.
The empty range is the one row where nothing fails and nothing runs. The
sweep parser is not changed.

**The "Valid fields" lists.**

- The parse-time list (`cli.py`, built from `dataclasses.fields(Model)`)
  shows `name` where it showed `title`. It already lists fields that cannot
  be overridden, such as `key` and `family`. This list is printed for any
  unknown name, on the command line and in `[publish] set`, so the change
  shows for inputs that have nothing to do with `title`.
- The run-time list (`orchestrator.py`) leaves out the fields that cannot be
  overridden. It showed neither word before and shows neither after.

### D6. The display sites

Each of these reads the name and nothing else. No `or` fallback remains on
any of the four fields in `analytics.py` or `web.py`.

| Site | Today | After |
|------|-------|-------|
| `analytics.py`, `_sleeve_signal` | `run.model.title or run.model.key` | `run.model.name` |
| `web.py`, `render_report` | `model.title or summary_name` | `model.name` |
| `web.py`, `_trading_tags` | `record.title or name` | `record.name` |
| `web.py`, `_models_row` | `record.title or record.model_name` | `record.name` |
| `web.py`, `assemble_site`, a failed record | `r.title or r.model_name` | `r.name` |

`render_report` keeps its `summary_name` parameter. It still builds the
report's file name from it, and that must not change.

The text `render_report` works out is used in three places on a report
page, and all three follow it: the HTML page title, the heading
(`meta.name`), and the Name column of the report's own summary row. The last
one is reached through `_report_results`, which passes the text to
`excel.build_summary_row` as its display name. `build_summary_row` itself is
not edited, and the workbook's summary is built on a separate path that this
change does not touch.

For a sleeve that is a plain ticker, or a model reference that could not be
run, Analytics passes the reference text as the sleeve's name, as it does
today.

**Why the published pages do not change.** For a model with a `name:` every
site shows it, before and after. For a model without one, the three `web.py`
sites showed the summary name. In a publish run the summary name is the
section key, unless the key is ambiguous. So "name, else summary name" and
"name, filled with the key" give the same text for every model whose key is
unique.

**Accepted consequence: a key that exists in two files (owner decision).**
When the same key is in two files, a publish run gives each the summary name
"KEY (file.ini)". If neither section has a `name:`, the site shows them
today as "KEY (a.ini)" and "KEY (b.ini)". After this change both show the
bare key in the page title, the page heading, the Name column of the
report's own summary row, on the models page and in a sleeve tag, until
each is given a `name:`. Their page addresses stay different, because those
are built from the summary name. The console summary and Excel are not
affected. The engine's example catalog has no duplicate key (0 in 89
sections), and neither does the owner's research workspace.

### D7. The page data keeps its shape

`web.py` writes a block of data into each page for `site.js` to read. Its
field names are not changed in this step, although they use both words:

| Place | Key | Holds |
|-------|-----|-------|
| Report page, `meta` | `name` | the model's name |
| Models page row | `name` | the summary name |
| Models page row | `title` | the model's name |
| Sleeve row of a blend's signal card | `title` | the sleeve's name |
| Failed model page | `title` | the model's name |
| Error list entry | `name` | the model's name |

Only the right-hand sides change, for example
`dict(title=sleeve.title, ...)` becomes `dict(title=sleeve.name, ...)`.
`site.js` is not edited. The reason is that the models row cannot call the
label `name` until the summary name stored there has its own word, and #379
chooses that word.

### D8. What keeps the word "title"

These are headings, not a model's label, and stay:

- `SignalContext.title` (the heading of a signal table).
- The page title passed to `_page`, every card's `title` in the page data,
  and the `title` attributes `site.js` sets.
- `wb.set_properties({"title": ...})` and the other uses in `excel.py`.
- Local variables that hold a heading.

### D9. One side effect that is not an output

A dataclass's `repr` names its fields, so `repr(model)` shows `name='...'`
where it showed `title='...'`, and the value is never empty. No output
prints it. If a debug log line does, its text changes; that is accepted.

## Implementation

One commit. Order of work:

1. Rename the four fields and add the two hooks (D1, D2). Fix `src` until
   `mypy src/` is clean (D3).
2. Make the text-based changes (D4, D5) and remove the fallbacks (D6).
3. Update the tests (below) until the suite passes.
4. Update the docstrings and docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Mechanical updates.** Tests are not type-checked, so the suite is the
check:

- Every hand-built `Model(...)`, `RunSummaryRecord(...)`, `SleeveSignal(...)`
  or `SleeveMove(...)` that passes `title=` passes `name=`. The same goes for
  `dataclasses.replace(..., title=...)`.
- Every read of `.title` on one of those four types becomes `.name`.
- A test helper whose parameter feeds one of the fields is renamed with it.
  For example `_move(title, weight, ...)` in `tests/presentation/test_web.py`
  becomes `_move(name, weight, ...)`.
- Assertions on the page data keep their keys (D7): `data["title"]`,
  `row["title"]` and the like are not touched.
- Fields and parameters called `model_name` are not touched.

**A miss that does not fail loudly.** A missed read raises `AttributeError`
and a missed keyword raises `TypeError`. An assignment does neither:
`RunSummaryRecord` and `Model` are plain dataclasses, so `record.title = "X"`
quietly creates a new attribute and leaves `name` alone. At `75ba176` there
is exactly one such assignment in `src`, `tests` and `utilities`:
`tests/presentation/test_web.py` line 780, `records[0].title = "Core blend"`.
It becomes `records[0].name = ...`. There is no `getattr(..., "title", ...)`
with a default that could hide a miss; do not add one.

**A copy under a new key.** A test that copies a model with
`replace(model, key=...)` and then expects the name to follow the new key
must pass `name=` as well (D1). Such a test fails on its assertion. Fix the
test; do not change the hook.

A green suite does not prove that every line ran. After the suite passes,
search `tests` and `utilities` for the remaining `.title` reads, `.title =`
assignments and `title=` keywords, and check each one by what it is called
on. List in the implementation report how many were inspected and that none
is one of the four fields.

**Changed and new tests.**

- `tests/test_contracts.py`:
  - `Model`'s first field is `key`; `Model` has a field `name` and no field
    `title`. (This replaces the `"name" not in field_names` assertion that
    #377 added on purpose.)
  - The `Model` hook: built with no name, the name is the key; built with a
    label, the name is the label, unchanged; built with a name of spaces
    only, the name is the key; a copy made with `replace(model, key=...)`
    keeps its name.
  - The `RunSummaryRecord` hook: built with no name, the name is
    `model_name`; built with a name, it is kept.
  - `RunSummaryRecord`, `SleeveSignal` and `SleeveMove` each have a field
    `name` and no field `title`.
- `tests/model_store/test_model_store.py`: `test_title_inheritance` is
  renamed `test_name_inheritance` and reads `model.name`. Its expected
  values become: inherited from `[DEFAULT]` gives "Inherited"; a section
  value with spaces around it gives the trimmed text; a blank `name:` gives
  the key. Add a case with no `name:` anywhere, which gives the key.
- `tests/test_orchestrator.py`:
  - `test_title_override_is_rejected_as_annotation` is replaced by a test
    that an override dict with `title` is refused as an unknown field, with
    `title` named in the message. The existing parametrized test for `key`
    and `name` stays and passes unedited.
  - `_build_failure_record`: with no model the record's name is the summary
    name; with a model that has a label it is the label; with a model that
    has none it is the key.
  - `_build_summary_record`: the record's name is the model's name.
- `tests/presentation/test_cli_sweep.py`, through the CLI entry point where
  the existing tests do that:
  - `test_unknown_set_lists_real_fields`: parse the "Valid fields" list and
    assert on its elements: `key` and `name` are in it and `title` is not.
  - `--set title=X` exits 2 with `Unknown Model field: 'title'` on stderr,
    and the batch runner is never called. `--dry-run --set title=X` does the
    same.
  - `--sweep title=...`, parametrized over `title` and an arbitrary unknown
    name so that the two are shown to behave the same. Each case asserts the
    exit status and the text in the D5 table:
    - parse errors, exit 2, batch runner never called: `X`, `{A,B}`, `[bad]`,
      `[1-2:0]`, and one special syntax (the tuple set `{1 2,3 4}`);
    - `--dry-run` with `[1-2]`: previews two runs, exit 0;
    - `--dry-run` with `[2-1]`: previews "0 run(s) would be executed.",
      exit 0;
    - a real run with `[2-1]`: returns normally, the batch runner receives an
      empty list, and no failure row is printed.
  - A real run of `--sweep title={1,2}` against a model that loads, in the
    form of the existing `test_cli_refuses_fixed_identity_and_label`: it
    returns normally, prints the run summary, and the summary has two
    failure rows that each say "Unknown Model field(s) in sweep overrides"
    and name `title`. Run it with one worker (`--workers 1`), and count the
    rows after the "=== Run Summary ===" marker: each run also prints its
    own error line before the summary, and those lines must not be able to
    satisfy the assertion. This is the check on the failure stage and the
    summary output, which the dry-run and the direct override-dict tests
    cannot see.
  - The existing tests for `key` and `name` (`--set`, `--sweep`,
    `--dry-run`) pass unedited. They are the proof that removing the entry
    from `_model_field_types()` changed nothing for `name`.
- `tests/presentation/test_cli_publish.py`:
  - The `forbidden` case of the existing parametrized test uses `title=b`.
    Change it to a field that is still forbidden, `warmup_days=5`, and
    assert "[publish] set cannot override warmup_days".
  - `test_publish_identity_and_unknown_overrides`: add `title` to the names.
    It gives `Unknown Model field: 'title'`. The "Valid fields" assertion
    becomes: `key` and `name` are in the list and `title` is not.
- `tests/presentation/test_web.py`:
  - `render_report` for a model with no label and a summary name that
    carries the file ("KEY (file.ini)"): the HTML page title, `meta.name`
    and the Name column of the report's summary row are the bare key, and
    the report's file name is still built from the summary name. This is the
    accepted consequence in D6, asserted on purpose.
  - `assemble_site` with a record whose `name` differs from its
    `model_name`: the models row's `title`, the sleeve tag and, for a failed
    record, the error list entry and the failed page's title all show the
    record's name. This is the proof that `web.py` no longer falls back to
    the summary name.
  - A hand-built failed record with no name shows its `model_name` (through
    the record's hook).
- `tests/analytics/test_analytics.py`: a blend's sleeve row for a model with
  no label carries the model's key as its name, and for a model with a label
  carries the label. Existing tests cover the second; add the first if no
  test asserts it.

**No output change.** Acceptance for this refactor is that outputs are
identical to `main` at `75ba176`, apart from the two things listed under
Scope:

- `tassall TDM` prints the same summary line.
- `tassall --publish` from the engine root exits 0 with the same number of
  reports (35), and every model's summary line is the same.
- Every page of that publish run is identical to `main`: the page data and
  the page shell, ignoring only the "Run of ..." stamp. Run both with a warm
  cache.
- Every existing assertion on workbook text, file names, run ids, summary
  rows and site page data passes without being edited for anything but the
  `title` to `name` spelling of the four fields.

## Constraints

- **No output changes** other than the D5 table and the D6 consequence.
  Read each D5 row in full: it covers the error text, the stage at which the
  input fails, the exit status, and whether a failure summary is printed.
- **Rename by type, not by text.** No search-and-replace of `title`.
- **No shim.** None of the four types gets a `title` alias, property or
  fallback.
- **No display fallback.** No `or` on any of the four fields in
  `analytics.py` or `web.py`.
- **The page data keeps its shape, and `site.js` and `excel.py` are not
  edited** (D7, Scope).
- **`model_name`, `display_name` and the term "summary name" are left
  alone** everywhere.
- **The INI files are not touched.**
- **The sweep parser is not changed.**
- **All dataclasses stay in `contracts.py`.**
- **Presentation does zero computation.** Removing the fallbacks from
  `web.py` moves it closer to that rule; nothing new is worked out there.
- **xenon:** max-absolute B, cyclomatic complexity <= 10. Current readings:
  `_coerce_value` 10 (not touched), `_partition_overrides` 9 (loses one
  branch), `_apply_overrides` 9, `_publish_specs` 5.
- **Registry keys are unaffected.** This renames dataclass fields, not a
  strategy or source key.
- **No em-dashes** in anything written. Existing comments that contain one
  are left as they are.

## Docs

Update in this change:

- `src/tassall/contracts.py`: the `Model` field comment and the docstring
  sentence on the fill (D1); the `RunSummaryRecord` docstring sentence and
  the two "sleeve title" comments (D2).
- `docs/layers/model-store.md`, the Responsibility paragraph that begins
  "The INI `name` annotation hydrates `Model.title`": it hydrates
  `Model.name`; the value is trimmed; an explicit blank still clears an
  inherited value; and with no value, or a blank one, `Model` fills the name
  with the key.
- `docs/MODEL-CONFIG.md`, the `name` row of the field table. Today it reads
  "Display title on the static site. ... An explicitly blank value displays
  the summary name. Edit the INI to change the title." Reword it: the
  model's name as shown on the static site; inherits as before; when unset
  or blank the name is the model key; edit the INI to change it. State the
  default as "the model key".
- `docs/layers/presentation.md`:
  - "Search matches title, summary name, type and display family" becomes
    "matches the model's name, its summary name, ...".
  - `"Sleeve of <title>, <weight>%"` becomes `"Sleeve of <name>, <weight>%"`.
  - Where the site section describes the report heading or the models page
    cell, state once that they show `Model.name`, which is always filled,
    and that a key that exists in two files therefore shows as the bare key
    until each section has a `name:` (D6).
- `docs/USAGE.md`, the line "search by title, name, type or model family":
  it becomes "search by name, summary name, type or model family".
- `docs/layers/analytics.md`: if the blend signals section says how a sleeve
  row is named, it says the sleeve model's `name`. If it does not, add
  nothing.

At close (`/close-issue`): a decision-log entry in `docs/decisions/2026-12.md`
with its `docs/DECISIONS.md` line, recording that the name is always filled,
where the rule lives and why, the two accepted consequences, and that the
page data and Excel were left alone. The "Model key" paragraph in `CLAUDE.md`
is updated then too. Earlier entries that say `Model.title` are not edited.

## Files

- `src/tassall/contracts.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/cli.py`
- `src/tassall/presentation/web.py`
- `tests/test_contracts.py`, `tests/test_orchestrator.py`,
  `tests/model_store/test_model_store.py`,
  `tests/analytics/test_analytics.py`,
  `tests/presentation/test_web.py`, `tests/presentation/test_cli_sweep.py`,
  `tests/presentation/test_cli_publish.py`, and any other test that builds
  or reads one of the four fields
- `docs/layers/model-store.md`, `docs/layers/presentation.md`,
  `docs/MODEL-CONFIG.md`, `docs/USAGE.md`

## Deferred

- **#379:** one term for `RunSpec.display_name` and "summary name",
  including `RunSummaryRecord.model_name`, and the field names inside the
  site's page data (D7).
- **Using the name in Excel output.** Still deferred, as recorded in the
  #346 spec.
- **Showing the key beside the name on the site, and giving the remaining
  example models a `name:`.** Discussed and parked until these names are
  settled.
- **Rebuilding `examples/site/`.** Tracked in #380.

## Review log

- v1 (2026-12-28): first draft, from the direction agreed on the issue.
- v2 (2026-12-28): review #1 (NO-GO, one blocking finding and two gaps), all
  accepted. No design change; D5, D6 and the tests are completed.
  1. The empty numeric sweep. `--sweep title=[2-1]` goes from a parse error
     to no run spec at all: a dry run previews zero runs and a real run
     prints an empty summary, both exit 0. D5 now lists it, with the
     malformed token and the zero step, and states the rule for any shape
     not listed. Each new row was run on `main` for an unknown name.
  2. A real numeric sweep. The tests now run `--sweep title={1,2}` to the
     end and assert the two failure rows, and cover a special syntax beside
     the ordinary parse errors.
  3. The report's own summary row. For a key that exists in two files with
     no label, its Name column changes with the heading. D6 says so and the
     `render_report` test asserts it.
  Confirmed by the review, no change needed: the Model Store is the only
  place `src` builds a `Model` and no path copies one under a new key; both
  record constructors are covered and nothing outside the site reads the
  record's label; the four text-based uses in D4 are complete; the one
  silent assignment in the tests is the only one; a unique key's summary
  name never differs from the key by spelling or case.
- v3 (2026-12-28): review #2, GO. One refinement folded, with no change to
  the design: the real-run sweep test uses one worker and counts failure
  rows after the run summary marker, so a per-run error line cannot satisfy
  it.
