# Rename `Model.name` to `Model.key` (#377)

**Type:** refactor - the section key gets a field name that says what it is
**Files:** `src/tassall/contracts.py`, the eight `src` files that read the
field, `src/tassall/presentation/cli.py` and `src/tassall/orchestrator.py`
for the override refusals, tests, docs (see Files)
**Branch:** refactor/model-key  (this PR closes #377)
**Status:** GO v4 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

A model is referred to by several names, and the words do not line up with
what they hold:

| Concept | In the INI | In code today |
|---------|------------|---------------|
| Section key (the model's identity) | `[Sector]` | `Model.name` |
| Label | `name: Sector Rotation` | `Model.title` |
| Sweep label | none (set by a sweep) | `RunSpec.variant` |
| Text of the summary's Model column | none | `RunSpec.display_name`, "summary name" in the docs |

The INI key `name` does not fill the field `name`. The owner wants this
cleaned up in three steps, one at a time:

1. **This change (#377):** `Model.name` becomes `Model.key`.
2. **#378:** `Model.title` becomes `Model.name`, always filled.
3. **#379:** one term for the summary's Model column text.

This change is a pure rename. The field still holds the INI section key and
nothing changes meaning.

**Why it lands alone.** After this change `Model` has no `.name` attribute at
all, so any use that was missed fails the type check or a test. If steps 1
and 2 were one change, a missed `model.name` would silently switch from the
key to the label, and nothing would flag it because both are strings. For
the same reason #378 must not merge until this change is merged and the
owner's research workspace, which reads these fields, has been updated.

## Scope

In scope:

- The field rename on `Model` (D1).
- Every read of that field in `src`, `tests` and `utilities` (D2).
- The three places that reach the field by its name as text (D3).
- The text of a few override errors and, for the new field name `key`, when
  they are raised (D4). These are the only things a user can see change, and
  D4 lists every one.
- Docstrings, comments and docs that name the field (see Docs).

Out of scope:

- The INI files and the INI keys. `name:` stays `name:`.
- `Model.title`, the loader line that fills it from `name:`, and every use
  of it. That is #378.
- Every `model_name` field and parameter (D5).
- `RunSpec.display_name` and the term "summary name". That is #379.
- Any output: workbooks, the console, the run summary, the site, file names,
  run ids and log lines are identical before and after, apart from D4.

## Design

### D1. The field

In `src/tassall/contracts.py`, class `Model`:

```python
    key: str  # the INI section key; the model's identity
    description: str
```

The comment line above the field is left as it is.

The field keeps its position (first), its type and its meaning. `Model` stays
a plain `@dataclass`. No alias, property or compatibility shim named `name`
is added to `Model`: the point of this step is that `.name` stops existing.

### D2. Reads of the field

Rename by type, never by text search. `.name` on other objects is everywhere
and must not change: `Path.name`, a dataclass `Field.name`, pandas `Series`
and `Index` names, enum members, loggers, and so on.

The reliable method is to rename the field in `contracts.py` first and let
`mypy src/` list what breaks. On `main` at `45c00af` that gives 66 errors in
8 files: 64 attribute reads, the one constructor call in the Model Store
(`Model(name=model_name, ...)`, which becomes `key=model_name`), and one
knock-on error in `excel.py`.

| File | Lines (at `45c00af`) |
|------|----------------------|
| `analytics/analytics.py` | 177, 192, 259, 376, 442 |
| `indicators/indicators.py` | 114, 119, 150, 162, 172 |
| `market_data/market_data.py` | 217, 369, 469, 830 |
| `model_store/model_store.py` | 117, 152, 239, 824, 1795, 1800, 1825, 1837, 1839, 1845, 1909, 1914, 1933, 1980, 1993, 1995, 2002, 2004 |
| `orchestrator.py` | 369, 370, 373, 617, 649, 988, 997, 1030, 1318, 1327, 1343, 1439, 1441, 1449, 1458, 1471, 1506, 1519, 1560, 1565, 1575, 1584, 1603, 1748, 1785, 1867, 1881, 1957 |
| `presentation/cli.py` | 1443 |
| `presentation/excel.py` | 832 (`_model_display`) |
| `strategies/buy_and_hold.py` | 65, 116, 409 |

Each becomes `.key`. Nothing else on those lines changes. In particular
`analytics.py` line 442 stays `run.model.title or run.model.key`, and
`_model_display` in `excel.py` returns `model.key`: the workbook shows what
it shows today.

`mypy` checks `src` only. Tests are covered in the Tests section.

### D3. Uses that reach the field by its name as text

The type check cannot see these. There are three, and each is listed with
its required end state.

1. **`orchestrator.py`, `_partition_overrides`.**
   `non_overridable_fields` becomes
   `{"key", "name", "title", "family", "open_run", "warmup_days"}`. `"name"`
   stays in the set although it is no longer a field, so that it is never
   treated as overridable. The explicit refusals follow D4.
2. **`presentation/cli.py`, `_publish_specs`.** The `forbidden` set for
   `[publish] set` gains `"key"` and keeps `"name"`.
3. **`presentation/cli.py`, the override coercion.** `_coerce_value` rejects
   any parameter that is not in the map returned by `_model_field_types()`
   with "Unknown Model field". After the rename `name` would fall into that
   branch from the command line and never reach the Orchestrator's refusal.
   `_model_field_types()` therefore adds one entry, `name` typed `str`, to
   the map it returns, with a comment saying it is the INI label key and that
   #378 removes the entry when `name` becomes a real field. `_coerce_value`
   is at cyclomatic complexity 10 and must not gain a branch.

   The same map is read on the sweep path, by `_parse_sweep_arg` and
   `_is_scalar_int_sweep_field`. The entry keeps `--sweep name=...` on the
   path it takes today (D4). Both `name` and `key` must survive coercion as
   plain strings, because `[publish] set` coerces first and applies its
   `forbidden` check afterwards.

No other code reads `Model`'s field names as text in a way that depends on
`name`: `dataclasses.fields(Model)` in `cli.py` and `orchestrator.py` builds
the list of valid override names, which will now list `key`.

### D4. Override errors: what changes and what does not

Today `--set name=...` is refused with "Model field 'name' is the model's
identity and cannot be overridden; rename the INI section instead." After the
rename that sentence would be wrong.

**The two refusals in `_partition_overrides`.** They fire for `--set` and
for an override dict passed to the Orchestrator directly. The explicit checks
already run before the unknown-field check, and that order is kept.

| Override | Refusal |
|----------|---------|
| `key` | `Model field 'key' is the model's identity and cannot be overridden; rename the INI section instead.` |
| `name` | `Model field 'name' is display annotation read from the INI 'name' key and cannot be overridden; edit the INI instead.` |
| `title` | unchanged |

The `name` wording is the one `title` already uses. It is loosely worded for
the short time between this change and #378, when `name` is an INI key and
not yet a field, and exactly right afterwards, so it is written once.

`_partition_overrides` is at complexity 8 and gains one branch.

**Sweeps are not given the D4 wording, and the sweep parser is not
changed.** `--sweep` never reaches `_partition_overrides` for these
parameters. `_parse_sweep_arg` first hands the value to
`_parse_special_sweep`, and then stops any known field that is not a scalar
integer with "`--sweep '<param>' is not sweepable via the numeric glob
grammar; use --set for a single value.`", before a run spec exists. `name`
is a known string field today, so it already ends there. `key` is unknown
today, so the parser treats it as a numeric sweep; after the rename it is a
known string field and ends where `name` does.

**Every observable change, by surface.** Each "Today" cell was run against
`main` at `45c00af`.

`--set`, `[publish] set` and a direct override dict:

| Input | Today | After |
|-------|-------|-------|
| `--set name=X` | parses; a real run is refused with the identity wording | parses; a real run is refused with the annotation wording |
| `--set key=X` | `Unknown Model field: 'key'` at parse time, exit 2 | parses; a real run is refused with the identity wording |
| `--set <unknown>=X`, and an unknown name in `[publish] set` (both go through `_collect_base_overrides`) | `Unknown Model field`, and its "Valid fields" list includes `name` | same error; the list shows `key` where it showed `name` |
| `[publish] set` with `name` | `[publish] set cannot override name` | unchanged |
| `[publish] set` with `key` | `Unknown Model field: 'key'` | `[publish] set cannot override key` |
| override dict with `name` | refused, identity wording | refused, annotation wording |
| override dict with `key` | refused as an unknown field | refused, identity wording |

`--sweep`, by the shape of the value:

| Input | Today | After |
|-------|-------|-------|
| `name` with a plain value, a numeric range `[1-2]` or a brace list | "not sweepable via the numeric glob grammar", exit 2 | unchanged |
| `key` with a numeric range `[1-2]` or a numeric brace list `{1,2}` | produces run specs: a real run starts the batch and every run fails with "Unknown Model field(s) in sweep overrides" | "not sweepable via the numeric glob grammar", exit 2, no run spec |
| `key` with a plain value `X` | "No glob tokens found", exit 2 | "not sweepable via the numeric glob grammar", exit 2 |
| `key` with a non-numeric brace list `{A,B}` | `invalid literal for int()`, exit 2 | "not sweepable via the numeric glob grammar", exit 2 |
| `name` or `key` with a special syntax, such as a tuple set `{1 2,3 4}` or `EV(...)` | that syntax's own error, for example "explicit length tuple-set is supported only for lbp_lengths", exit 2 | unchanged for both: the special dispatch runs before the generic guard |

After this change no value shape of `--sweep name=...` or `--sweep key=...`
produces a run spec. In no row, before or after, does a run complete with
the override applied.

**`--dry-run`.** It does not apply overrides, so it previews any command
line that parses. Two outcomes change as a result, and both are accepted:

| Command | Today | After |
|---------|-------|-------|
| `--dry-run --set key=X` | parse error, exit 2 | previews "1 run(s) would be executed.", exit 0 |
| `--dry-run --sweep key=[1-2]` | previews "2 run(s) would be executed.", exit 0 | "not sweepable" parse error, exit 2 |

The first now behaves as `--dry-run --set name=X` already does: the preview
succeeds and the real run is refused.

The "Valid fields" list is built from the dataclass's fields and already
includes fields that cannot be overridden (`title`, `family`, `open_run`,
`warmup_days`). Showing `key` there in place of `name` is accepted; the
synthetic `name` entry from D3 is not added to that list.

### D5. What deliberately keeps the word "name"

None of the `model_name` fields is simply the section key, so none is
renamed here:

| Field | What it holds |
|-------|---------------|
| `RunSpec.model_name` | what to load: a bare key, or a file-and-section target |
| `MetricsResult.model_name` | the name of whatever the metrics describe: the model's key, a benchmark ticker or an asset ticker |
| `RunSummaryRecord.model_name` | the summary name, which can carry the file |
| `VerifyResult.model_name` | the same summary name |

The Model Store's lookup parameters named `model_name` are load targets too.
All of these stay. The two summary-name fields are taken up in #379.

Where one of them is filled from the model, only the right-hand side
changes: `model_name=config.name` becomes `model_name=config.key`.

### D6. One side effect that is not an output

A dataclass's `repr` names its fields, so `repr(model)` now starts
`Model(key='TDM', ...)`. No output prints it. If a debug log line does, its
text changes; that is accepted.

## Implementation

One commit. Order of work:

1. Rename the field (D1) and fix `src` until `mypy src/` is clean (D2).
2. Make the three text-based changes (D3) and the refusals (D4).
3. Update the tests (below) until the suite passes.
4. Update the docstrings and docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Mechanical updates.** Tests are not type-checked, so the suite is the
check:

- Every hand-built `Model(...)` that passes `name=` passes `key=`. The same
  goes for `dataclasses.replace(model, name=...)`.
- Every read of `.name` on a `Model` becomes `.key`.
- A test helper whose parameter feeds the field is renamed with it. For
  example `_make_model(name: str = "Test Model", ...)` in
  `tests/presentation/test_excel.py` becomes `key: str = ...`, and its
  callers follow. Leaving such a parameter called `name` would be actively
  misleading once #378 gives `Model.name` a different meaning.
- Parameters and fields called `model_name` are not touched (D5).

A missed read raises `AttributeError` and a missed keyword raises
`TypeError`, so an executed miss fails loudly. There is no `getattr(model,
"name", ...)` with a default anywhere in `src` or `tests` that could hide
one; do not add one.

A green suite does not prove that every line ran. After the suite passes,
search `tests` and `utilities` for the remaining `.name` reads and `name=`
keywords and check each one by what it is called on. List in the
implementation report how many were inspected and that none is a `Model`.

**Changed and new tests.**

- `tests/test_contracts.py`: `Model`'s first field is `key`, and `Model` has
  no field named `name`. (#378 will change the second half on purpose.)
- `tests/test_orchestrator.py`: the existing
  `test_name_override_is_rejected_as_identity` is replaced by two tests. An
  override of `key` is refused with the identity wording. An override of
  `name` is refused with the "display annotation" wording.
- `--set` parsing (`tests/presentation/test_cli_sweep.py` or the file that
  already holds the `--set` parsing tests): `name=X` coerces to the string
  `X` and does not raise "Unknown Model field"; `key=X` coerces to a string;
  a genuinely unknown parameter still raises "Unknown Model field". Parse
  the "Valid fields" list out of the message and assert on its elements:
  `key` is one of them and `name` is not. A substring check is not enough,
  because other field names contain those letters. Assert the same for an
  unknown name in `[publish] set`.
- `--sweep`, through the CLI entry point and not only the parsing helper,
  for both `name` and `key`: a plain value, a numeric range `[1-2]` and a
  brace list each fail with the "not sweepable via the numeric glob grammar"
  error, and one special-syntax value (a tuple set or `EV(...)`) fails with
  that syntax's own error. Parameterize the brace list over both `{A,B}`
  and `{1,2}`, because the two behave differently for `key` today. In every
  case assert that the batch runner was never called.
- `--dry-run`, through the CLI entry point, asserting stdout and the exit
  status: `--dry-run --set key=X` previews one run and exits 0;
  `--dry-run --sweep key=[1-2]` exits 2 with the "not sweepable" error.
  Read the preview from stdout and the argparse error from stderr.
- `tests/presentation/test_cli_publish.py`, beside the existing
  `[publish] set cannot override family` test: `key` and `name` are each
  refused.

**No output change.** Acceptance for this refactor is that outputs are
identical:

- `tassall TDM` prints the same summary line as on `main`.
- `tassall --publish` from the engine root exits 0 with the same number of
  reports, and every model's summary line is the same as on `main` (run
  both with a warm cache; the run-time stamp in page headers differs and
  nothing else should).
- Every existing assertion on workbook text, file names, run ids, summary
  rows and site page data passes without being edited for anything but the
  `name=` to `key=` spelling.

## Constraints

- **No output changes** other than what the D4 tables list. Read each row
  in full: it covers the error text, the stage at which the input fails,
  the exit status, and whether a failure summary is printed. For example a
  numeric sweep of `key` used to print failed summary rows and return
  normally, and now exits 2 before a summary exists; a fixed `--set key=X`
  used to stop at the parser and now reaches the run-time failure report.
  The output of a successful run is unchanged.
- **The sweep parser is not changed.** No check is added to it.
- **Rename by type, not by text.** No search-and-replace of `.name`.
- **No shim.** `Model` gets no `name` alias, property or fallback.
- **`model_name` is left alone** everywhere (D5).
- **The INI files, the loader's `name:` to `title` line and `Model.title`
  are not touched.**
- **All dataclasses stay in `contracts.py`.**
- **xenon:** max-absolute B, cyclomatic complexity <= 10. Current readings:
  `_coerce_value` 10 (must not gain a branch), `_apply_overrides` 9,
  `_partition_overrides` 8 (gains one), `_publish_specs` 5.
- **Registry keys are unaffected.** This renames a dataclass field, not a
  strategy or source key.
- **No em-dashes** in anything written. Existing comments that contain one
  are left as they are.

## Docs

Update in this change:

- `src/tassall/contracts.py`: the `Model` field comment (D1), and the
  `RunSpec` docstring line "Empty string means use the hydrated Model.name."
- Three more stale references to the identity field, in docstrings:
  `src/tassall/analytics/analytics.py` near line 167 ("synthesised from
  model.name"), `src/tassall/orchestrator.py` near line 1949 ("Empty =
  config.name") and `tests/test_orchestrator.py` near line 2887 ("the
  hydrated config.name").
- `docs/layers/model-store.md`: the five places that say `Model.name`
  (the identity paragraph near the top, the two in the resolution and
  override sections, and the two notes on identifiers and file names). Each
  becomes `Model.key`. The override paragraph also states the D4 refusals.
- `docs/layers/presentation.md`: the one `Model.name` in the run-id passage.
- `docs/MODEL-CONFIG.md`, "Identity and annotation": the opening paragraph
  calls the section header "the model name" and ends "The name is identity,
  not a parameter: `--set name=...` is rejected, so rename the INI section
  instead." Reword it so the section header is the model's key, `--set
  key=...` is rejected as identity, and `--set name=...` is rejected because
  `name` is display annotation edited in the INI. The `name` row of the
  field table is unchanged.

At close (`/close-issue`): a decision-log entry in `docs/decisions/2026-12.md`
with its `docs/DECISIONS.md` line, recording the three-step cleanup, why the
steps are separate, and that the `model_name` fields were left alone. Earlier
entries that say `Model.name` are not edited.

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/indicators/indicators.py`
- `src/tassall/market_data/market_data.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/cli.py`
- `src/tassall/presentation/excel.py`
- `src/tassall/strategies/buy_and_hold.py`
- `tests/` (hand-built models and helpers across the suite; the four files
  named under Tests for new cases)
- `docs/layers/model-store.md`, `docs/layers/presentation.md`,
  `docs/MODEL-CONFIG.md`

## Deferred

- **#378:** `Model.title` becomes `Model.name`, always filled. It removes the
  `name` entry D3 adds to `_model_field_types()`.
- **#379:** one term for `RunSpec.display_name` and "summary name", including
  the two summary-name fields in D5.
- **`RunSpec.model_name`, `MetricsResult.model_name` and the Model Store's
  lookup parameters.** They keep their names.
- **The research workspace.** Its scripts and source adapters read these
  fields. They are updated after this change merges and before #378 does. It
  is a separate repository and not part of this PR.
- **Using the label in Excel output.** Still deferred, as recorded in the
  #346 spec.

## Review log

- v1 (2026-12-26): first draft, from the direction agreed on the issue.
- v2 (2026-12-26): review #1 (NO-GO, two blocking findings and four notes),
  all accepted.
  1. Sweeps. v1 said the D4 refusals also apply to `--sweep`. They do not:
     the sweep parser stops a non-integer field before a run spec exists.
     D4 now keeps that generic "not sweepable" error for `name` and `key`
     and adds no check to the sweep path. Tests exercise both through the
     CLI sweep entry point.
  2. The unknown-field diagnostic. Its "Valid fields" list shows `key` where
     it showed `name`. Accepted and tested. D4 now has a table of every
     observable change by input surface, including what `key` printed
     before.
  3. Both names must survive coercion for the `[publish] set` refusal
     (stated in D3).
  4. A green suite does not prove every line ran: remaining `.name` reads
     and `name=` keywords in tests are inspected by receiver and reported.
  5. Three more stale docstring references are in the Docs list.
- v3 (2026-12-26): review #2 (NO-GO, two blocking findings and two notes),
  all accepted. No design change; D4 and the tests are corrected.
  1. `--dry-run`. `--dry-run --set key=X` goes from a parse error to a
     successful preview, and `--dry-run --sweep key=[1-2]` from a preview to
     a parse error. Both are stated, accepted and tested on stdout and exit
     status.
  2. Sweeps by value shape. The sweep table is split: numeric shapes of
     `key` produce run specs today and stop doing so; special syntaxes keep
     their own errors for both fields. The acceptance wording no longer
     says every shape gives the "not sweepable" error.
  3. The unknown-field row covers `[publish] set` as well, and the test
     asserts on the list's elements.
  4. The sweep tests assert that the batch runner was never called.
- v4 (2026-12-26): review #3, GO. Two refinements folded, with no change to
  the design: the brace-list sweep tests are parameterized over `{A,B}` and
  `{1,2}` and say which stream to read, and the output constraint says that
  each D4 row covers the failure stage, the exit status and whether a
  failure summary is printed.
