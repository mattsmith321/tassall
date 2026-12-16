# Models page: Family column, shorter headers, Type and Family dropdowns, no notes (#353)

**Type:** mod - the models page of the published site gets a Family column
read from the config, two shorter headers, dropdown filters in place of the
chips, and no notes text
**Files:** `src/tassall/contracts.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/cli.py`, `src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #352 (merged, PR #354, main `2fb35aa`)
**Branch:** mod/models-page-family-filter  (this PR closes #353)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The models page (`models.html`, or `index.html` when the run root has no home
page) was designed around about 30 models. A real catalog now publishes 111
models from about 25 config files. At that size the page has four problems,
and this change fixes each one:

1. **Notes under the name.** The page prints each model's `notes:` value under
   its title. Most rows have none, and the rest carry owner-facing research
   provenance. The notes come off the models page entirely: not shown, not in
   the page's data, not searched.
2. **No family.** Each config file is one family of models, and the page shows
   only Type. A new optional `family:` config key feeds a new Family column.
3. **Wide headers.** "Max drawdown" becomes "Max DD" and "Market correlation"
   becomes "Mkt corr", with the full name on hover.
4. **Chips do not scale.** The row of Type chips is replaced by two dropdown
   lists, Type and Family.

A model with no `family:` runs exactly as before, and a run in which no model
has a family (the engine's own `configs/`) shows no Family column and no
Family dropdown.

## Scope

In scope:

- The `family:` INI key and its path to the page: `Model.family`,
  `RunSummaryRecord.family`, the models page row.
- The models table: the Family column, the two renamed headers, the name cell
  without notes, the two dropdowns, the search fields, the empty-result line.
- Docs and tests for the above.

Out of scope (do not implement):

- The per-model report pages. They still print `notes` under the title
  (`meta.notes` in the report payload stays).
- The Score, the heat-map colours and the sort rules.
- The tags ("Trading", "Sleeve of ...") and the `[publish] trading` setting.
- Family in the console summary, the summary CSV, the Excel summary or any
  workbook.
- Building any page from the config (for example a families page).
- Choosing more than one type or family at once.
- #262 (asset-class label for buy-and-hold models).
- Any change to the engine's example `configs/*.ini`.

## Design

### D1. Vocabulary: "family" here is a display label

The code base already uses "strategy family" for a group of strategies
(`docs/layers/strategies.md`). The new key is unrelated: it is free display
text that groups models on the models page. Every docstring and doc line added
by this change says "display family" or "model family", never bare "family"
where the two could be confused, and states that it has no effect on how a
model runs.

### D2. Contracts (`src/tassall/contracts.py`)

- `Model` gains `family: str = ""` as its last field, directly after `title`.
  Comment: display family from the INI `family` key; no runtime effect.
- `RunSummaryRecord` gains `family: str = ""` as its last field, after
  `report_file`. Update the class docstring: `family` is the model's display
  family, retained on a failed record when the Model was hydrated before the
  failure, empty otherwise (the same rule the docstring states for `status`
  and `notes`).

Both fields are defaulted and last, so no existing constructor call changes.

### D3. Model Store (`src/tassall/model_store/model_store.py`)

In `ModelStore._parse_core`, next to `title`:

```python
family=raw.get("family", "").strip(),
```

That is the whole rule:

- **Inheritance:** read through the section, the file's own `[DEFAULT]`, then
  the global defaults file, exactly as `name` and `notes` are. Each file is
  parsed on its own (`load_section`), so one file's `[DEFAULT] family:` never
  reaches another file. The normal use is one `family:` line under a file's
  `[DEFAULT]`.
- **Override:** a section's own `family:` wins over its file's default.
- **Blank:** an explicitly blank `family:` on a section clears an inherited
  value. Blank and absent both give `""`, meaning no family.
- **Validation:** none beyond trimming both ends. Case and inner spacing are
  kept as written. There is no list of allowed values. Two spellings are two
  families.

`ModelStore._hydrate` is at cyclomatic complexity 10 and must not gain a
branch; `_parse_core` is at 2.

### D4. Overrides: `family` cannot be overridden

`family` follows `title`: it is annotation read from the INI and is not a run
parameter. Adding the field to `Model` would otherwise make it a valid
override key automatically, because both the CLI and the Orchestrator build
their list of valid keys from `dataclasses.fields(Model)`.

Two code edits:

- `orchestrator._partition_overrides`: add `"family"` to
  `non_overridable_fields` and raise, alongside the existing `title` guard:

  ```
  Model field 'family' is display annotation read from the INI 'family' key and cannot be overridden; edit the INI instead.
  ```

  `_partition_overrides` is at complexity 7; one more guard takes it to 8.
- `cli._publish_specs`: add `"family"` to the `forbidden` set.

No other override code changes. `--verify`, sweep variant naming and grid
expansion need no family guard.

Each public path then fails at its own stage, the same stage `title` fails at
today. These are the contract, and each is pinned by a test:

| Path | Where it stops | Message |
|------|----------------|---------|
| `--sweep family={a,b}` | In the CLI, in `_parse_sweep_arg`, before any run is planned. No code change: the parser's general rule already refuses a `Model` field that has no sweep grammar of its own, as it does `title`. (Fields with a special grammar, such as tickers or `source`, are handled before that rule and are not affected.) | `--sweep 'family' is not sweepable via the numeric glob grammar; use --set for a single value.` |
| `--set family=x` on an ordinary run | The CLI accepts it (`_coerce_value` returns the string). The Orchestrator refuses it in `_partition_overrides` after the model is hydrated, so that model becomes a failed record carrying the message. `--dry-run` only plans the run and does not report it. | The annotation message above |
| `[publish] set = ["family=x"]` | Publish preflight, before any model runs. | `[publish] set cannot override family` |
| A programmatic `RunSpec` with a `family` override | `_partition_overrides`. | The annotation message above |

### D5. Orchestrator records (`src/tassall/orchestrator.py`)

- `_build_summary_record`: `family=config.family`.
- `_build_failure_record`: `family=config.family if config is not None else ""`.

The Orchestrator does nothing else with the value. Sweep variants and blend
sleeves need no special case: each record takes the family of the model it was
built from.

### D6. Models page data (`src/tassall/presentation/web.py`)

`_models_row` changes in two ways and no other:

- **Remove** the `notes` key. The notes text must not appear anywhere in the
  models page file.
- **Add** `family=record.family` (a string; `""` when the model has none).

The payload gains no other key. The lists the dropdowns show are built by the
page from the rows (D7), as the chips are today. `assemble_site`, `_lede`,
`_trading_tags` and the report payload (`render_report`, including
`meta.notes`) do not change.

### D7. Models page (`src/tassall/presentation/site_assets/site.js`)

All of this is inside `renderModels`. The display rule from #346 still holds:
the page arranges, formats, colours and scales, and nothing else. Counting the
rows of the page's own data for a filter control is already allowed under that
rule (the chips do it today); the dropdown counts are the same kind of count.

**Columns.** In order: Model, Type, Family, Score, CAGR, Max DD, Sortino, UPI,
Std dev, Best year, Worst year, Sharpe, Mkt corr, Final balance.

- **Family** sits directly after Type. It is left-aligned text, sortable, has
  no heat colour, and its cells carry the class `fam` (D8).
- **Family is shown only when at least one row has a non-empty `family`.**
  Otherwise the column, its header and the Family dropdown are not created at
  all, and the page looks as it does today apart from the other changes in
  this section.
- **"Max DD"** replaces the label "Max drawdown" and **"Mkt corr"** replaces
  "Market correlation". Each of these two header cells carries the full name
  ("Max drawdown", "Market correlation") as both its `title` attribute and its
  `aria-label`. No other header changes. Column keys (`maxdd`, `corr`) do not
  change.

**Name cell.** The title link, then the tag when the row has one. The notes
line (`span.n2`) is removed.

**Filters.** The chips are removed. The `div.filters` row holds, in order: the
Type dropdown, the Family dropdown (when Family is shown), the search box
(unchanged, still pushed to the right).

- Both are native `<select>` elements with class `pick`, each with an
  `aria-label` ("Filter by type", "Filter by family").
- **Type entries:** "All types" first, then each type present in the rows.
- **Family entries:** "All families" first, then each non-empty family present
  in the rows, then "No family" last, only when at least one row has an empty
  `family`.
- **Order:** the named entries are sorted by `localeCompare`.
- **Counts:** every entry shows its model count in the form `Banking (4)`,
  and the two "All" entries show the total. Counts are taken once from the
  whole list of rows and never change with the other dropdown or the search.
- **Selection by position, not by label.** A family may be named anything,
  including "No family" or "All families". The entries are built once from
  the rows. Each named entry keeps the exact family (or type) string as its
  meaning, and the chosen entry's position tells the page whether it is the
  "All" entry (first), the "No family" entry (last, when present) or a named
  one. The page never compares an entry's text to those words, so a family
  with such a name still filters as a family.
- **Combination:** a row is shown when it matches the Type choice, the Family
  choice and the search box together. "No family" matches rows whose `family`
  is empty.
- **State:** both start at their "All" entry. Sorting does not reset them.
  Nothing is stored in the URL or between visits.

**Search.** The query is matched, case-insensitively, as a substring of the
row's title, name, Type and Family joined with a line break (so a query cannot
match across two fields). Notes are no longer searched; the row has none.

**Empty result.** When the filters and search leave no row, the table body
holds one row with one cell that spans every column, class `none`, reading
"No model matches". The header stays, and stays sortable. This line is not
used when the page has no models at all; that path (`if (!models.length)`) is
unchanged.

**Sorting.** Unchanged in rule. Clicking the Family header sorts ascending on
first click, like Type. An empty family counts as missing and sorts last in
both directions, which the existing comparator already does for `''`. Rows
with the same family keep the page data's order.

**Heat colours.** Unchanged: ranked once over the whole list, never repainted
by a filter.

**Pinned header (#352).** `fit()` still runs at the end of every `paint()` and
on window resize.

### D8. Styles (`src/tassall/presentation/site_assets/site.css`)

- **Add** `select.pick`, styled like `input.search`: inherited font at 13px,
  `padding: 6px 10px`, `border-radius: 8px`, `background: var(--surface-1)`,
  `color: var(--text-primary)`, `border: 1px solid var(--border)`. No
  `margin-left: auto`; the search box keeps that.
- **Add** `table.master td.fam { white-space: normal; min-width: 96px; max-width: 150px; }`
  so a long family name wraps onto a second line.
- **Add** `table.master td.name .tag { white-space: normal; line-height: 1.25; }`
  so a long sleeve tag wraps inside the name cell. A sleeve tag repeats its
  parent's whole title ("Sleeve of <title>, <weight>%"), and with the general
  `.tag` rule (`white-space: nowrap`) a long one runs out of the name cell
  across the next column. `.tag` itself, and so every tag on a report page,
  is unchanged. This is a width measure only: which tags appear, and their
  wording, do not change.
- **Add** `table.master td.none` for the empty-result cell: left-aligned,
  `color: var(--text-secondary)`, normal white space.
- **Remove** the four `.chip` rules and the `table.master td.name .n2` rule.
  No engine page uses them after this change. A caller's own page (wrapped by
  `write_pages`) that borrowed either class would lose that styling; the
  engine cannot check caller pages, and this is accepted.
- The print rule that hides `.filters` stays as it is.

**Width budget (requirement).** The header pins to the window only while the
table fits its card (#352), and at the page's full width the card's inner
width is 1202 CSS px. The requirement is stated on one literal page, the
**width fixture**, not on string lengths:

Eight named rows, in this order, plus forty filler rows so the page scrolls:

| Name | Strategy | Title | Family |
|------|----------|-------|--------|
| `Core` | `PORTFOLIO` | Traditional Dual Momentum (TDM, Gary Antonacci) | Blends |
| `Alpha` | `XDM` | Accelerating Dual Momentum (ADM, Engineered Portfolio) | Accelerating Dual Momentum |
| `Beta` | `ASSET` | LifeStrategy Conservative Growth 40/60 (Vanguard VSCGX) | Mutual Funds |
| `Gamma` | `ASSET` | Gamma | No family |
| `Delta` | `ASSET` | Delta | No family |
| `Epsilon` | `PORTFOLIO` | Epsilon | (none) |
| `Zeta` | `ASSET` | Zeta | (none) |
| `Eta` | `XDM` | Eta | All families |

- `Core` has two constituents, `Constituent("Alpha", 85, "Alpha")` and
  `Constituent("Beta", 15, "Beta")` (the third value is the published name the
  tag logic matches on), and the trading list is `("Core",)`. So `Core` is tagged "Trading", and `Alpha` and `Beta`
  carry the long tags "Sleeve of Traditional Dual Momentum (TDM, Gary
  Antonacci), 85%" and "..., 15%".
- `Core` has `notes = "OWNER-ONLY-NOTE"`.
- The filler rows are named `F0` to `F39`, titled "Filler 0" to "Filler 39",
  strategy `ASSET`, family "Mutual Funds".
- "Gamma" and "Delta" have the literal family "No family"; "Epsilon" and
  "Zeta" have no family. The two groups are the same size on purpose.
- Build it the way `test_pages_assets_models_and_failures` builds its page:
  records from `_make_summary_record`, with `title` and `family` set on each
  returned record (an empty string for "(none)"), then a `SiteRequest`,
  `web.prepare_build` and `web.assemble_site`, written to a scratch folder
  outside the repo. It is a review aid, not a committed file. It has no report
  pages; the report-page check uses an engine-published report.

Checks on the width fixture, in Edge at 100% zoom, all rows shown, light and
dark:

1. **Fits at full width.** In a window wide enough for the wrapper to reach
   its full width (a page area of about 1,300 CSS px or more),
   `wrapper.clientWidth` is 1202, `table.offsetWidth <= wrapper.clientWidth`,
   and the wrapper has the class `fits`.
2. **Readable.** "Accelerating Dual Momentum" wraps inside its Family cell.
   Each long sleeve tag wraps inside its name cell: no text runs out of a cell
   or over a neighbouring column.
3. **Pins.** After scrolling the page down 600px, the top of each visible
   `thead th` cell is within 1 CSS px of the top of the window. Measure the
   `th` cells: they are what #352 makes sticky, and the enclosing `tr` or
   `thead` does not move with them.
4. **Narrow window.** With a layout viewport 1000 CSS px wide the wrapper does not have
   `fits`, it scrolls sideways (`scrollWidth > clientWidth`), and the page
   itself has no sideways overflow.

**What the requirement does not cover.** Text wraps at spaces and hyphens, as
the browser does by default. A single unbroken token wider than its cell (in a
title, a family or a tag) widens the table, and can push it past the budget.
That is not prevented: it is the owner's text to shorten.

**Prototype observations (not requirements).** A prototype of this design
measured a minimum table width of 1044px on the width fixture (1134px with the
sleeve tags not wrapping, and the tags then overran the name cell) and 1059px
on a real 111-model catalog (992px before this change; 1151px with the Family
cell not wrapping). That puts the pinned header at windows of roughly 1,150px
and wider.

## Implementation

One commit, or two if it helps review (config-to-record plumbing, then the
page). No staging across PRs. No tier ordering beyond: `contracts.py` first.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Model Store** (`tests/model_store/test_model_store.py`, beside
`test_title_inheritance`):

- `family` inherited from the file's `[DEFAULT]`; a section value wins and is
  trimmed (`family:   Section family   ` gives `Section family`); a blank
  section value gives `""`; no key anywhere gives `""`.
- Two files with different `[DEFAULT] family:` values: each model gets its own
  file's value.
- Global-only inheritance: `family:` set only in the global `defaults.ini`
  reaches a model whose own file sets none, and a file's `[DEFAULT]` value
  wins over it. Build the store on the fixture's own folder
  (`ModelStore(config_dir=<tmp configs>)`): the global defaults path is fixed
  when the store is constructed, so passing a scan directory to `load` on an
  existing store does not change it.
- Inner spacing and case are kept (`family: Lazy  portfolios` stays as is).

**Contracts** (`tests/test_contracts.py`): `Model.family` and
`RunSummaryRecord.family` default to `""`.

**Orchestrator** (`tests/test_orchestrator.py`):

- `_build_summary_record` copies `config.family`.
- `_build_failure_record` copies it when the config exists and gives `""`
  when it is `None`.
- A `family` override is rejected with a `ValueError` matching
  "display annotation", beside `test_title_override_is_rejected_as_annotation`.
- A batch run of one spec that carries a `family` override returns a failed
  record whose `error_msg` contains the annotation message. This pins the
  public result of the `--set` and programmatic paths of D4, which the guard's
  own exception does not.

**CLI sweep and set** (`tests/presentation/test_cli_sweep.py`):

- `_parse_sweep_arg("family={a,b}")` raises with "not sweepable" and "--set"
  in the message (add the case to
  `test_non_int_model_field_is_not_sweepable`).
- `_parse_set_arg("family=Core")` returns `("family", "Core")`: the CLI
  accepts it and leaves the refusal to the Orchestrator.

**CLI publish** (`tests/presentation/test_cli_publish.py`):

- `test_preflight_stops_before_batch` gains a case where
  `set_overrides=("family=b",)` stops before the batch, and for that case the
  test also asserts that stderr carries `[publish] set cannot override family`.
- A new end-to-end test built like
  `test_csv_blends_link_and_pin_distinct_sections` (real `Orchestrator`, CSV
  data): one file with `[DEFAULT] family: Core` and three sections, of which
  one overrides (`family: Other`) and one clears (`family:`); a second file
  with no family. Assert the models page rows read `Core`, `Other`, `""`,
  `""` by name, and that no row has a `notes` key.

**Web** (`tests/presentation/test_web.py`):

- In `test_pages_assets_models_and_failures`: give one successful record
  `family="Lazy Portfolios"` and one successful record
  `notes="OWNER-ONLY-NOTE"` (a failed record has no table row, so it would
  prove nothing). Assert every row has a `family` key with the expected value,
  no row has a `notes` key, and the string `OWNER-ONLY-NOTE` does not occur in
  the models page file.
- `test_report_round_trip` keeps asserting `meta.notes` on the report page
  (unchanged behaviour; do not remove it).

**Browser behaviour.** The repo has no JavaScript test runner and this change
does not add one. The points below are acceptance checks run in a browser by
Claude at `/review-implementation` (headless Edge on a published site) and by
the owner. Codex is not required to drive a browser, but the page must meet
every point:

1. **No family anywhere.** Engine-root `tassall --publish`: no Family column,
   no Family dropdown, a Type dropdown with "All types (11)" and one entry per
   type with its count, no chips, no notes line under any model name, headers
   "Max DD" and "Mkt corr" carrying the full names as `title` and
   `aria-label`.
2. **Families present.** On the width fixture (D8): Family column directly
   after Type. The Family dropdown reads, in order, "All families (48)",
   "Accelerating Dual Momentum (1)", "All families (1)", "Blends (1)",
   "Mutual Funds (41)", "No family (2)", "No family (2)". The first
   "No family" is the literal family and shows Gamma and Delta; the last is
   the missing-family entry and shows Epsilon and Zeta. Choosing the literal
   "All families" shows Eta only.
3. **Every model has a family.** With Epsilon and Zeta removed from the
   fixture, the dropdown has no missing-family entry: it ends with the single
   literal "No family (2)".
4. **Combination.** Type and Family choices combine with each other and with
   the search box. A combination with no rows shows "No model matches" under a
   header that still sorts.
5. **Counts are fixed.** No count in either dropdown changes when the other
   dropdown or the search changes.
6. **Search.** A word from a family finds its models, and so does a type. The
   query "OWNER-ONLY-NOTE" finds nothing. A query that runs from the end of
   one field into the start of the next finds nothing: "Antonacci) Core"
   (the end of Core's title, a space, then its name) matches no row, which it
   would if the fields were joined with a space.
7. **Sorting.** Sorting by Family groups the families, with empty families
   last in both directions.
8. **Width.** The four width checks in D8 pass on the width fixture.
9. **No script error** on the models page or on a report page, in light and
   dark.

**Real CLI run (Codex).** Engine-root `tassall --publish` exits 0 and
`tassall TDM` prints the same figures as on `main`. In addition, publish from
a scratch run root outside the repo (its own `tassall.toml` and `configs/`,
with `family:` under `[DEFAULT]` in at least two files and one model with no
family) and confirm the models page data carries the families.

## Constraints

- **Zero computation in Presentation.** No new figure is computed in `web.py`
  or `site.js`. The dropdown counts are counts of the page's own rows, which
  the #346 display rule already allows.
- **Layer boundaries.** The INI is read only by the Model Store. `web.py`
  reads `family` from `RunSummaryRecord` only.
- **All dataclasses stay in `contracts.py`.**
- **xenon:** max-absolute B, cyclomatic complexity <= 10. `_hydrate` is at 10
  and must not gain a branch.
- **No behaviour change for a model without `family:`.** Every existing
  figure, workbook and console output is identical. The Excel summary keeps
  its Notes column.
- **Naming.** Python stays `snake_case`. `site.js` keeps its own existing
  style (camelCase helpers, `var`, no arrow functions, no build step).
- **No outside files.** The page still opens from a local or synced folder
  with no network request.
- **No em-dashes** in code, comments, docs or page text; use plain hyphens.

## Docs

Update in this change:

- `docs/MODEL-CONFIG.md`: a `family` row directly after `name` in the common
  field table (free text; default blank; display family on the static site's
  models page; normally set once under a file's `[DEFAULT]`; a blank value on
  a section clears it; cannot be overridden with `--set` or `--sweep`; no
  runtime effect; unrelated to the strategy family).
- `docs/layers/model-store.md`: beside the `name` paragraph, how `family`
  hydrates `Model.family`.
- `docs/layers/presentation.md`: the models page paragraph (Family column and
  when it is hidden, the two dropdowns, the search fields, the empty-result
  line, the two abbreviated headers, notes no longer on the models page); the
  `RunSummaryRecord` consumer note if it mentions notes on the models page.
- `docs/USAGE.md`: the publish section, one or two sentences on the Family
  column and the dropdowns.

Left to `/close-issue` (Claude): the decision-log entry in
`docs/decisions/2026-12.md` with its `docs/DECISIONS.md` index line. It will
record that this supersedes three statements of the #346 spec (D8): the notes
under the model title, "a chip per type present", and search over notes. The
2026-12-14 decision entry itself does not mention them and is not edited.

## Files

- `src/tassall/contracts.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/cli.py`
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js`
- `src/tassall/presentation/site_assets/site.css`
- `tests/model_store/test_model_store.py`
- `tests/test_contracts.py`
- `tests/test_orchestrator.py`
- `tests/presentation/test_cli_publish.py`
- `tests/presentation/test_cli_sweep.py`
- `tests/presentation/test_web.py`
- `docs/MODEL-CONFIG.md`
- `docs/layers/model-store.md`
- `docs/layers/presentation.md`
- `docs/USAGE.md`

## Deferred

- Removing the notes line from the per-model report pages (a separate issue
  if the owner wants it).
- Choosing several types or families at once.
- Dropdown counts that follow the other dropdown's choice (considered and not
  chosen: the numbers would shift as the reader clicks, and it puts more logic
  in the page).
- A fixed list of allowed families, or merging near-identical spellings.
- Family in the console, CSV or Excel summaries.
- Generating a families page from the config.
- #262, which would change what the Type column shows.

## Review log

**Review #1 (Codex, 2026-12-15): NO-GO, six findings, all accepted.**

| # | Finding | Outcome |
|---|---------|---------|
| 1 | D4 put the `--sweep` refusal at the wrong stage: the CLI refuses it in `_parse_sweep_arg`, before the Orchestrator guard is reached | Accepted and reproduced in the code. D4 now lists the four paths with their real stage and message, and each is pinned by a test. The two code edits are unchanged. |
| 2 | D8's width requirement was stated on string lengths, which do not fix a table's width; long sleeve tags do not wrap; the threshold did not test wrapping | Accepted. D8 now defines a literal width fixture and four checks. Measuring it showed the long sleeve tag overrunning the name cell, so tags inside the models table name cell now wrap (new CSS rule). Unbroken tokens are declared not covered. The earlier numbers are kept as prototype observations. |
| 3 | Plumbing is sound; add a global-only inheritance test and build the store on the fixture folder | Accepted (Tests). |
| 4 | Notes cannot reach the models page another way; put the notes sentinel on a successful record | Accepted (Tests). |
| 5 | D7 is implementable; state the position mechanism, and make the fixture's literal "No family" group the same size as the missing group; check the all-blank and all-named cases and a cross-field search | Accepted (D7, browser checks 2, 3 and 6). |
| 6 | `.chip` and `.n2` are unused by engine pages; caller pages cannot be checked | Accepted as a stated, accepted risk (D8). |

**Review #2 (Codex, 2026-12-15): GO.** Both blockers confirmed resolved. Six
notes, all accepted as wording or test detail, none changing the design:

| # | Note | Outcome |
|---|------|---------|
| 1 | D4's table said every string `Model` field is refused by the sweep parser; fields with a special grammar are handled first | Wording corrected in the D4 table. |
| 2 | Fixture details: set `title` and `family` on the helper's records, empty string for no family, published names on the constituents; use an engine report for the report-page check | Added to the fixture description (D8). |
| 3 | Counts and positions check out; "Antonacci) Core" tells a newline join from a space join | Used as the example in browser check 6. |
| 4 | Measure the `thead th` cells with 1px tolerance; use a 1000px layout viewport; "no text under any model name" means no notes line | Width checks 3 and 4 and browser check 1 reworded. |
| 5 | The tag-wrap selector is scoped to the models table and leaves the #349 tag decision intact | No change. |
| 6 | Pin the public result of D4: the failure message on a returned batch record and the publish diagnostic on stderr | Two test assertions added (Orchestrator, CLI publish). |
