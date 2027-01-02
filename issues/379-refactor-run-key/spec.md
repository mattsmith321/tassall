# Call the run's key `key` and the load target `target_model` (#379)

**Type:** refactor - the last fields that hold a model's key under another word are renamed
**Files:** `src/tassall/contracts.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `src/tassall/presentation/excel.py`,
`src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`, tests, docs (see Files)
**Prerequisite:** #377 and #378 (both merged; `main` is `9f5abcc`)
**Branch:** refactor/run-key  (this PR closes #379)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Step 3, the last, of a three-step naming cleanup. Steps 1 and 2 left two
words for a model, used the same way in the INI, the code and the docs:

- `key` is the model's identity: the INI section header, held in `Model.key`.
- `name` is the label a person reads: the INI `name:` value, or the key
  when there is none, held in `Model.name`.

One more value still goes by other words. It is **the key a run is shown
under**, called "the run's key" below. Nearly always it is the model's own
key. When a batch holds the same section key more than once, most often
because two files share it, the CLI adds the file, as in
"VFINX (assets.ini)". D1 gives the exact rule. It is used as an identity: it is the
Model column of the run summary, it builds each report's file name and page
address, and it is what `[publish] trading` refers to. Today it is called:

| Where | Word today |
|-------|------------|
| `RunSpec` | `display_name` |
| `RunSummaryRecord` | `model_name` |
| `VerifyResult` | `model_name` |
| `Constituent` (a blend's published sleeve) | `published_name` |
| The docs, and parameters and local variables | "summary name", `summary_name` |
| Site models page row (page data) | `name` |

None of those says it is the key, and `display_name` reads as if it were
the model's name.

**The decision (owner): no third term.** The value is a key, so it is
called `key`. "Summary name" leaves the code and the docs. Where the
qualified form matters, the docs say "the key, with the file added when the
batch holds that key more than once".

Three smaller decisions ride with it:

- **`RunSpec.model_name` becomes `RunSpec.target_model`.** It is the
  instruction for which model to load, and it would otherwise sit beside
  the new `RunSpec.key`.
- **The site's page data uses the same two words**, `key` and `name`.
- **One run of a sweep is a "variant"** in the docs, the word the field and
  the summary column already use.

This change renames things. No output changes: the console, the workbook,
the run summary, file names and the rendered site are the same before and
after.

## Scope

In scope:

- Five field renames in `contracts.py` (D1) and every read of them (D2).
- The parameters and local variables that carry the same value (D3).
- The page data and `site.js` (D5).
- Tests.
- Docstrings, comments and docs (see Docs).

Out of scope:

- `MetricsResult.model_name`. It is not always a model: it can hold a
  benchmark ticker or an asset ticker.
- The Model Store's `model_name` parameters and everything else inside
  `model_store.py`. They are internal to one layer, in 136 places.
- `excel.py`'s own "display name" helpers and the `display_name` parameter
  of `build_summary_row` (D4). That is a different thing.
- Any output.
- Forbidding the same key in two files. It would remove the file-qualified
  form altogether, but it is a behaviour change, not a rename.
- `examples/site/`. It is rebuilt in #380.
- The INI files.

## Design

### D1. The fields

In `src/tassall/contracts.py`. Each field keeps its position, its type and
its default. None of the types gets an alias, property or shim under the
old word.

| Type | Field today | Becomes |
|------|-------------|---------|
| `RunSpec` | `model_name: str` | `target_model: str` |
| `RunSpec` | `display_name: str = ""` | `key: str = ""` |
| `RunSummaryRecord` | `model_name: str` | `key: str` |
| `VerifyResult` | `model_name: str` | `key: str` |
| `Constituent` | `published_name: str = ""` | `published_key: str = ""` |

What each holds, which the docstrings must say. All of this is how the
code behaves today, and none of it changes:

- **`RunSpec.target_model`**: which model to load. From the CLI it is
  always the file and section, `path/to/file.ini:SECTION`. A direct caller
  may pass a bare key and let the Model Store resolve it. It is a lookup
  token.
- **`RunSpec.key`**: the key to show this run under. It is optional; empty
  means "use the loaded model's own key". Who sets it:
  - The CLI, for a normal batch, sets it to `SECTION (file.ini)` on every
    spec whose section key appears more than once among the targets
    resolved for the batch, compared without regard to case. Two files that
    share a key are the usual cause, but the same target given twice
    qualifies too: `tassall TDM TDM` gives two specs with the key
    "TDM (tdm.ini)". Otherwise the CLI leaves it empty.
  - Publish sets it on every spec: the section key, or the qualified form.
  - A direct caller may set any text. The existing published-sweep tests
    give two runs of one model the keys "Blend-50" and "Blend-70".
- **`RunSummaryRecord.key`**: the run's key, by this precedence:

  | Case | The record's key |
  |------|------------------|
  | `RunSpec.key` is set | that text, whether or not the model loaded |
  | it is empty and the model loaded | the loaded model's `Model.key` |
  | it is empty and the model failed to load | the `target_model` token, as given |

- **`VerifyResult.key`**: a copy of the record's key.
- **`Constituent.published_key`**: the run's key of the sleeve's published
  report, or empty when the sleeve has no published report.

**Which identity is used where.** This does not change either, and the
docstrings and docs must not blur it:

| Use | Identity |
|-----|----------|
| Run summary rows, verify rows, the per-run completion line | the run's key |
| Report file names and page addresses, `[publish] trading`, sleeve links and tags | the run's key |
| Run ids, each model's own workbook file names, log labels of a loaded model | the hydrated `Model.key`, never the run's key and never `target_model` |
| The batch summary workbook's file name | the batch id |
| The console label of a run whose model has not loaded | the run's key if set, otherwise the `target_model` token |

`RunSummaryRecord`'s hook, added in #378, follows the rename:

```python
    def __post_init__(self) -> None:
        """Fill the name from the key when none was given."""
        if not self.name:
            self.name = self.key
```

`RunSummaryRecord` then mirrors `Model`: `key` for the identity, `name` for
the label. The docstring sentence "name holds the model label, or the
summary name when loading failed" becomes "... or the key when loading
failed".

`RunSpec.variant` keeps its name. Its docstring says "Human-readable label
for the sweep combination"; reword it to "The text that says which values
this run of a sweep used".

`Constituent.published_key` is not in the issue's list. It is included
because it holds exactly this value and the decision is that the value is
called `key` wherever it is held.

`SiteRequest.published` stays a tuple of tuples with no field names. Add a
comment on the field saying each entry is the file path, the section key and
the run's key.

`RunContext.run_id`'s docstring gives its format as
`"{model_name}_Results_{timestamp}_{submission_index}"`. It becomes
`"{key}_Results_{timestamp}_{submission_index}"`, with a clause saying the
key is the hydrated `Model.key`. The value does not change.

### D2. Reads of the fields

Rename by type, never by text search. `model_name` is also the name of a
`MetricsResult` field and of many Model Store parameters, and none of those
changes.

The method is the one #377 and #378 used: rename the fields in
`contracts.py` first and let `mypy src/` list what breaks. On `main` at
`9f5abcc`, renaming the first four gives 34 errors in 5 files:

| File | Lines (at `9f5abcc`) |
|------|----------------------|
| `contracts.py` | 345 (the hook above) |
| `orchestrator.py` | 227, 359 (twice), 365, 369, 649, 657, 1118 (twice), 1382, 1962, 2092, 2093, 2109, 2110, 2127, 2163, 2169 |
| `presentation/cli.py` | 961, 1010, 1302 (twice), 1499 (twice), 1547, 1548, 1585, 1640 |
| `presentation/excel.py` | 4238, 4248 |
| `presentation/web.py` | 1175, 1214, 1221 |

`Constituent.published_name` adds six reads, all in `presentation/web.py`:
lines 495, 497, 685, 687, 1165 and 1167. Its one construction, in
`orchestrator.py` line 680, is positional and needs no change.

`cli.py` line 1547 is an assignment, `spec.display_name = ...`. The type
check reports it, so it cannot be missed.

`mypy` checks `src` only. Tests are covered in the Tests section.

### D3. Parameters and local variables that carry the value

The type check cannot see these. They are renamed so that no code in the
five files calls this value a name. This list is complete; nothing else
needs to change for this reason.

`orchestrator.py`:

- `Orchestrator.run`: the parameter `model_names` becomes `target_models`,
  with its docstring line.
- `_dump_debug_excel`: the parameter `model_name` becomes `model_key`, at
  its definition, at its one call (`model_name=config.key` becomes
  `model_key=config.key`) and in its log line. It holds the bare
  `Model.key`, not the run's key, and the qualified word keeps the two
  apart. The value and the log text do not change.
- `_run_one_spec`: the local `summary_name` becomes `key` (four lines).
- `_build_failure_record`: the parameter `summary_name` becomes `key`.
- `_build_summary_record`: the parameter `display_name` becomes `key`, with
  its docstring entry. Its caller in `src` passes it by keyword, and so do
  two tests in `tests/test_orchestrator.py` (near lines 2512 and 2523).
- `_published_constituents`: the local `name`, and the loop variable of the
  same name that builds `published`, become `key`.
- `_run_label`: the docstring says "model name plus variant"; it becomes
  "the run's key plus its variant".

`presentation/web.py`:

- `render_report`: the parameter `summary_name` becomes `key`. Its one
  caller passes it by position.
- `report_file_name(name)`: the parameter becomes `key`.
- `validate_models(names, trading)`: `names` becomes `keys`, and the loop
  variables that walk it and `trading` become `key`.
- `_trading_tags`: the loop variable `name` becomes `key`.
- `assemble_site`: the loop variable `name` over `successful.items()`
  becomes `key`.

`presentation/cli.py`:

- The local `display_name` in the verify path (near line 1284) and in
  `_build_run_specs` (near line 1494) becomes `key`.
- The load target, which is called `model_name` in four functions, becomes
  `target_model`: the parameter of `_build_sweep_spec`, of `_expand_sweeps`
  (with the two lines of its docstring that name it) and of
  `_expand_parsed_sweeps`, and the local in both branches of
  `_build_run_specs` (near lines 1461 and 1491).
- The comment block near lines 1054 to 1061, which says
  `model_store.load(spec.model_name, ...)`, `RunSpec.model_name`,
  `RunSpec.display_name` and "sweep labels", and the comment near line 1488.

**A check on this list.** When the change is complete:

- `model_name` does not appear in `orchestrator.py`, `cli.py` or `web.py`.
- `display_name` appears in `src` only in `excel.py`.
- `summary_name` and `published_name` do not appear in `src`.

### D4. What keeps its word

- **`excel.py`'s display names.** `build_summary_row` has a parameter
  `display_name`, and `_model_display`, `_benchmark_display` and
  `_tab_display` produce "display names" for workbook surfaces (#277). That
  is the text of a workbook cell, which can be "Benchmark (VFINX)". It is
  not the run's key and it is not renamed. `excel.py` changes on two lines
  only, the two `r.model_name` reads in the summary sheet.
- **`MetricsResult.model_name`** and every use of it, including
  `wb.set_properties({"title": metrics.model_name})`.
- **Everything in `model_store.py`.**
- **`SiteRequest.published`.** It is a tuple of tuples with no field names.
- **The words in the output.** The workbook's Parameters sheet row is still
  labelled "Name", the summary sheet column is still "Model", and the
  console strings are unchanged.

### D5. The page data and `site.js`

`web.py` writes a block of data into each page for `site.js` to read. Four
fields in it change, so that the page data uses `key` and `name` as the
contracts do:

| Place | Field today | Holds | Becomes |
|-------|-------------|-------|---------|
| Models page row | `name` | the run's key | `key` |
| Models page row | `title` | the model's name | `name` |
| Sleeve row of a blend's signal card | `title` | the sleeve's name | `name` |
| Failed model page | `title` | the model's name | `name` |

The values do not change, only the field names.

Fields that do not change, because they already say what they hold or are
headings:

- Report page, `meta.name` (the model's name).
- Error list entry, `name` (the model's name).
- Rows of a blend's parts, `name` (a ticker); calculator funds, `name` (a
  fund); metric rows and chart series, `name`.
- Every card's `title`, and the HTML page title.

In `web.py` the changes are in `_models_row` (two keys), `_sleeve_row` (one
key) and the failed-page payload in `assemble_site` (one key).

In `site.js`, at `9f5abcc`, exactly these lines change and no others:

| Line | Today | After |
|------|-------|-------|
| 553 | `[m.title, m.name, m.category, m.family]` | `[m.name, m.key, m.category, m.family]` |
| 556 | `state.sort === 'name' ? a.title : a[state.sort]` | `a[state.sort]` |
| 557 | `state.sort === 'name' ? b.title : b[state.sort]` | `b[state.sort]` |
| 569 | `text: m.title` | `text: m.name` |
| 679 | `row.title` (twice) | `row.name` (twice) |
| 979 | `DATA.title` | `DATA.name` |

Lines 556 and 557 lose their special case because the Model column's id is
already `name`, and that now reads the field of the same word. The search
on line 553 matches the same two texts as before.

The rendered pages must be the same: the same text, in the same order, with
the same links, and the same search and sort behaviour.

### D6. The word for a sweep's runs

The docs already say "variant" for one run of a sweep, about 50 times. Two
leftovers are brought into line:

- `docs/USAGE.md`: "sweep labels preserve the casing entered on the command
  line" becomes "the `Variant` column preserves the casing entered on the
  command line".
- `cli.py`, the comment "RunSpec.variant is reserved for sweep labels only"
  becomes "... is set for a sweep's runs only".

No longer phrase, such as "variant description", is introduced.

### D7. One side effect that is not an output

A dataclass's `repr` names its fields, so the `repr` of the four types
changes. No output prints one. If a debug log line does, its text changes;
that is accepted.

## Implementation

Two commits, in this order. Each has its own check, and the first check is
only possible if the first commit does not touch the page data.

1. **The Python renames** (D1 to D4, D6), with their tests and docs.
   Rename the fields, fix `src` until `mypy src/` is clean, make the D3
   changes, then update the tests. `web.py` changes only the right-hand
   sides here, for example `name=record.model_name` becomes
   `name=record.key`. `site.js` is not touched.
2. **The page data and `site.js`** (D5), with their tests and docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Mechanical updates.** Tests are not type-checked, so the suite is the
check:

- `RunSpec(model_name=...)` becomes `RunSpec(target_model=...)`, and
  `display_name=` becomes `key=`. A `RunSpec` built by position needs no
  change.
- `RunSummaryRecord(model_name=...)` and `VerifyResult(model_name=...)`
  become `key=`. `Constituent(..., published_name=...)` becomes
  `published_key=`.
- Reads of those fields follow, for example `record.model_name` becomes
  `record.key` and `spec.display_name` becomes `spec.key`.
- A test helper whose parameter feeds one of the fields is renamed with it.
  `_make_summary_record(model_name=...)` in
  `tests/presentation/test_excel.py` becomes `key=`, and its callers
  follow.
- `tests/analytics/test_batch.py` builds `RunSummaryRecord` by keyword and
  is part of this list.
- The two tests in `tests/test_orchestrator.py` that pass `display_name=`
  to `_build_summary_record` pass `key=`, and
  `test_empty_display_name_falls_back_to_model_name` is renamed to say what
  it now checks.
- `MetricsResult(model_name=...)`, `metrics.model_name`, and every
  `model_name` passed to or read from the Model Store are not touched.

**Misses that do not fail loudly.** A missed read of a real object raises
`AttributeError` and a missed keyword raises `TypeError`. Three things do
not:

- An assignment to the old attribute on a plain dataclass, which quietly
  creates a new attribute. At `9f5abcc` there is none in `tests` or
  `utilities` for these fields.
- A `Mock` or `MagicMock` standing in for a spec or a record, which accepts
  any attribute.
- `model_name` itself, which remains a valid word on other types, so a text
  search cannot tell a miss from a field that is meant to stay.

So after the suite passes, search `tests` and `utilities` for the remaining
`model_name`, `display_name`, `published_name` and `summary_name`, and
check each one by what it is called on. Include calls to test helpers and
the arguments a test reads back from a mock, such as
`args["runs"][0].display_name`. List in the implementation report how many
were inspected, and for those that remain, which type they belong to. No `display_name` may remain outside calls to `excel.build_summary_row`
and tests of it, and no `summary_name` or `published_name` may remain at
all.

**Changed and new tests.**

- `tests/test_contracts.py`:
  - `RunSpec` has fields `target_model` and `key`, in positions one and
    four, and no field `model_name` or `display_name`.
  - `RunSummaryRecord`'s first field is `key`; it has `name` and no
    `model_name`. `VerifyResult`'s first field is `key`. `Constituent` has
    `published_key` and no `published_name`.
  - The record's hook: built with no name, the name is the key.
- `tests/test_orchestrator.py`: the existing tests that assert the
  file-qualified value, such as `record.model_name == "compat_test
  (assets.ini)"` and `records[0].model_name == "NOPE (a.ini)"`, assert the
  same strings on `.key`. They are the proof that the record's key still
  carries the file. The verify tests assert the same printed block as
  before.
- The precedence table in D1, through `run_batch`. Keep or add a test for
  each row: a spec with a key keeps it on a successful run and on a run
  whose model fails to load; a spec with no key gets `Model.key` on
  success and the `target_model` token on a load failure. Where an existing
  test already covers a row, it is enough that it passes with only the
  field names changed.
- The run id of a run whose spec has a key is still built from `Model.key`.
- `tests/presentation/test_cli_sweep.py` and `test_cli_publish.py`: the
  existing assertions on `display_name` (a spec's value when two files
  share a key, empty otherwise, and the section name on every publish spec)
  assert the same values on `.key`. Add the repeated-target case if no test
  has it: the same target resolved twice gives both specs the
  file-qualified key. The assertions on `spec.model_name`
  assert the same values on `.target_model`.
- `tests/presentation/test_web.py`, `test_cli_publish.py` and
  `tests/test_model_blend_integration.py`, in commit 2:
  - A models page row has `key` (the run's key) and `name` (the model's
    name) and has no `title`. Use a record whose key and name differ, so
    the two cannot be swapped unnoticed.
  - A sleeve row has `name` and no `title`.
  - A failed model's page has `name` and no `title`; the error list entry
    keeps `name`.
  - The existing assertions that key the rows by `r["name"]` to check tags
    and families key them by `r["key"]`.

**No output change.** Acceptance, against `main` at `9f5abcc`, with a warm
cache:

- After commit 1:
  - `tassall TDM` prints the same summary line.
  - `tassall --publish` from the engine root exits 0 with the same number
    of reports (35) and an identical run summary.
  - Every page of that publish run is identical to `main`: the page data
    and the page shell, ignoring only the "Run of ..." stamp.
- After commit 2:
  - **Page data.** The same publish run gives page data equal to `main`'s
    once the renamed fields are mapped back. Compare the parsed data, by
    page kind, and map only these: on the models page, each row's `key` and
    `name`; on a report page, the rows of the blend's final card and of its
    current card; on a failed model's page, the top-level `name`. Row order
    must be the same and every other value must be equal.
  - **Rendered pages.** Checked at review with a headless browser, by
    comparing the document each page builds, with the embedded data block
    and the run stamp removed, against `main`'s:
    - all 36 pages of the example catalog as they first load;
    - a blend's report opened on its Signals tab;
    - the models page sorted by the Model column, both ways, and searched
      once by a key and once by a name, using a model whose key and name
      differ;
    - a failed model's page and the models page that lists it, built from a
      small fixture catalog in which one model fails, since the example
      catalog has no failure. A failed page repeats the run stamp in its
      body text as well as in the page header, so give both builds the same
      run label, or remove the stamp from both places before comparing.
  - `git diff` of `site.js` shows the six lines in D5 and nothing else.
- Every existing assertion on workbook text, file names, run ids, summary
  rows and console output passes without being edited for anything but the
  renamed fields.

## Constraints

- **No output changes.**
- **Rename by type, not by text.** No search-and-replace of `model_name`.
- **No shim.** None of the types gets an alias, property or fallback under
  an old word.
- **No new term.** Nothing in the code or docs is called a "summary name",
  a "summary key" or a "display name" for this value. It is the key.
- **`MetricsResult.model_name`, `model_store.py` and `excel.py`'s display
  names are left alone** (D4).
- **The first commit does not change the page data or `site.js`.**
- **`site.js` changes on the six lines in D5 only.**
- **Who sets `RunSpec.key`, and when, does not change.**
- **All dataclasses stay in `contracts.py`.**
- **Presentation does zero computation.** Nothing new is worked out in
  `web.py` or `site.js`.
- **xenon:** max-absolute B, cyclomatic complexity <= 10. Nothing here adds
  a branch. `_coerce_value` is at 10 and is not touched.
- **Registry keys are unaffected.** This renames dataclass fields and page
  data fields, not a strategy or source key.
- **This repository is public.** Keep machine paths and personal details
  out of code, commit messages and the hand-off log.
- **No em-dashes** in anything written. Existing comments that contain one
  are left as they are.

## Docs

Update in this change:

- `src/tassall/contracts.py`: the `RunSpec` docstring (the three entries in
  D1), the `RunSummaryRecord` docstring sentence and hook docstring, and a
  comment on `VerifyResult.key` and `Constituent.published_key`.
- `docs/ARCHITECTURE.md`, the orchestration sketch:
  `model_store.load(spec.model_name)` becomes
  `model_store.load(spec.target_model)`.
- `docs/layers/model-store.md`, two passages that name `RunSpec.model_name`
  ("Lookup key vs. display" and the guardrail "`RunSpec.model_name` is a
  lookup key only"). Each names `RunSpec.target_model` and calls it a
  "lookup token", so that "key" is kept for the model's identity. Both
  passages say today that display and file names "always" come from the
  hydrated `Model.key`. That blanket wording must not survive. Replace it
  with the distinction in D1's table: run ids, a model's own workbook file
  names and a loaded run's log labels come from `Model.key`; summary rows,
  report addresses and sleeve links use the run's key; and a run whose
  model failed to load with no key set is shown under the token.
- `docs/layers/presentation.md`:
  - "Their page addresses still differ, because those come from the summary
    name" becomes "... from the run's key, which carries the file
    when the batch holds that key more than once".
  - "Search matches the model name, summary name, type and display family"
    becomes "... the model's name, its key, type and display family".
  - The target grammar paragraph: "a `RunSpec` whose `model_name` is the
    explicit `file.ini:SECTION` lookup token; when a section name resolves
    in 2+ files, `display_name` folds ..." becomes "a `RunSpec` whose
    `target_model` is ...; when a section key appears more than once in the
    resolved batch, `key` carries `"NAME (file.ini)"` for the summary's Model column".
  - State once, in the site section, the page data's two words (D5).
  - The contracts paragraph that says `Constituent` carries "a sleeve
    reference, weight and resolved published name": it carries "the key of
    its published report".
- `docs/USAGE.md`:
  - "`trading` contains unique, exact summary names" becomes "... unique,
    exact keys", and "the name listed first decides" becomes "the key
    listed first decides". The sentence about the `Section (file.ini)`
    spelling stays.
  - "search by name, summary name, type or model family" becomes "search by
    name, key, type or model family".
  - The "sweep labels" sentence (D6).

At close (`/close-issue`): a decision-log entry in the current
`docs/decisions/` shard with its `docs/DECISIONS.md` line, recording that
the cleanup ends with two words and no third, why this value is `key` and
not `name`, `target_model`, and what was left alone. The terminology
paragraph in `CLAUDE.md` is updated then too. Earlier entries that say
"summary name" or `display_name` are not edited.

## Files

- `src/tassall/contracts.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/cli.py`
- `src/tassall/presentation/excel.py` (two lines)
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js` (six lines)
- `tests/test_contracts.py`, `tests/test_orchestrator.py`,
  `tests/test_model_blend_integration.py`,
  `tests/presentation/test_web.py`, `tests/presentation/test_excel.py`,
  `tests/presentation/test_cli_sweep.py`,
  `tests/presentation/test_cli_publish.py`, and any other test that builds
  or reads one of the five fields
- `docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/layers/model-store.md`,
  `docs/layers/presentation.md`

## Deferred

- **`MetricsResult.model_name` and the Model Store's parameters.** They
  keep their names.
- **Forbidding the same key in two files.**
- **The owner's research workspace.** Two of its scripts build
  `RunSpec(model_name=...)` and need `target_model`. A miss fails loudly
  when the script runs, so it does not block this change. It is a separate
  repository and is updated after the merge. Nothing there reads the page
  data fields that D5 renames.
- **Rebuilding `examples/site/`.** Tracked in #380. Until then the
  committed sample keeps working, because it carries its own copy of
  `site.js`.
- **Using the name in Excel output, showing the key beside the name on the
  site, and giving the remaining example models a `name:`.** Parked
  earlier.

## Review log

- v1 (2027-01-01): first draft, from the direction agreed on the issue.
- v2 (2027-01-01): review #1 (NO-GO, one blocking finding and three sets of
  additions), all accepted. No change to the direction or to any rename.
  1. What the run's key is (blocking). v1 said it differs from `Model.key`
     only when two files share a key. The code is wider than that: the CLI
     qualifies a key whenever the resolved batch holds it more than once,
     which includes the same target given twice; a direct caller may set
     any text; and on a load failure with no key set the record takes the
     `target_model` token. D1 now states who sets `RunSpec.key`, the
     record's precedence as a table, and which identity is used where (run
     ids and workbook names use `Model.key`). Tests cover each row. All of
     it is existing behaviour and is kept.
  2. D3 was not complete. Added: the load target's four uses in `cli.py`
     under the word `model_name`, `_dump_debug_excel`'s parameter (the bare
     `Model.key`, now `model_key`), the `RunContext.run_id` docstring, a
     comment on `SiteRequest.published`, and the "published name" sentence
     in the presentation doc. D3 ends with a check that can be run: which
     old words may remain in which file.
  3. The commit 2 check. The data comparison is now stated by page kind,
     and the rendered check adds the Signals tab, the sort and search of
     the models page, and a failed page from a fixture catalog, because the
     example catalog as it first loads does not exercise every changed
     line of `site.js`.
  4. Tests. `tests/analytics/test_batch.py` and the two
     `_build_summary_record` keyword calls are named, and the receiver
     audit covers helper calls and values read back from mocks.
  Confirmed by the review, no change needed: the six `site.js` lines are
  sufficient and removing the sort special case changes nothing; the two
  commits can be checked separately; nothing in `utilities/` or the
  committed sample site depends on the renamed fields; `excel.py`'s display
  names and `MetricsResult.model_name` are different things and stay.
- v3 (2027-01-01): review #2, GO. Two refinements folded, with no change to
  the design: the Model Store doc passages must state the D1 distinction
  and drop their blanket "always from `Model.key`" wording (and the identity
  table now names the batch workbook, which uses the batch id); and the
  failed-page comparison must allow for the run stamp in the page body.
