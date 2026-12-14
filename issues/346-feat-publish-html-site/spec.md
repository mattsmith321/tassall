# `tassall --publish`: a static site of linked HTML reports (#346)

**Type:** feat - a publish mode that runs every non-excluded model and builds
one static site (a models page plus a tabbed report per model), then copies it
to a configured folder
**Files:** `src/tassall/contracts.py`, `src/tassall/config.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/web.py`, `src/tassall/presentation/cli.py`,
`src/tassall/presentation/excel.py` (one shared builder, D7),
`src/tassall/presentation/site_assets/` (new), `pyproject.toml`,
`tassall.toml`, tests, docs (see Docs)
**Branch:** feat/publish-html-site  (this PR closes #346)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Excel workbooks are the only way to look at a run, and they are hard to
browse. The owner is moving off PortfolioVisualizer, and two family members
need to open results without installing anything or learning workbook layouts.

This change adds one command, `tassall --publish`, that:

1. runs every non-excluded model in the run root on a common basis,
2. builds a folder of linked static HTML pages from that one run (a sortable
   models page, one tabbed report per model, and any caller-owned extra pages),
3. copies the folder to a configured destination, but only when every model
   ran.

The whole site is always rebuilt together. There is no way to regenerate one
page, because Score is ranked across the whole list and a page rebuilt alone
could not agree with the rest.

It must work from both run roots: the engine root (frozen example configs, no
destination, no extra pages) and the maintainer's lab root (`../tassall-lab`,
with a destination on Google Drive, extra pages and a trading list).

**This lifts static HTML pages off the deferred list, on the owner's explicit
instruction (#346).** A hosted or interactive web application (REST API,
browser client, running backtests from the browser) stays deferred.

Without `--publish`, nothing changes: every existing command, workbook and
console output is identical.

### Visual spec

A working prototype is snapshotted in this issue folder under `prototype/`:

- `prototype/site.css`, `prototype/site.js` - the style and page script. These
  are the starting point for the engine's shipped assets (D12).
- `prototype/brand/` - the logo kit (light and dark header logo, mark, favicon
  as SVG and ICO, the font licence, a README).
- `prototype/build.py.txt` - the prototype builder, stored as text so the repo's
  lint gate does not pick it up. It reads Excel workbooks and is
  reference only for the page shell and the shape of the embedded data. It is
  NOT the implementation: the engine renders from results, not workbooks.

Layout, wording of headings, colours and interactions follow the prototype
unless this spec says otherwise. Where the prototype calculates a figure in the
browser, this spec removes it (D7).

## Scope

In scope:

- The `--publish` CLI mode and its flag rules (D1).
- A `[publish]` table in `tassall.toml` and its contract (D2).
- Pre-run checks, the local build, the owned-folder copy, the failure rule, the
  exit status and the auto-open (D3-D5).
- `WebPresenter`: the report page per model, the models page, extra-page
  wrapping, and the shipped style / script / brand assets (D6, D8-D10, D12).
- `Model.title`, read from the INI `name:` key (D11).
- Three defaulted `RunSummaryRecord` fields and a `SiteRequest` contract (D13).
- The engine's own `tassall.toml` gains a `[publish]` table (D2).
- Docs (see Docs).

Out of scope (see Deferred): a hosted web application; worst-drawdown tables,
rolling returns, the up-and-down-market table and the running total of active
return (#347); trade log and current signal for non-monthly models; the signal
score history; Excel output changes; a model family concept; link checking in
extra pages; all lab-side work.

## Design

### D1. `--publish` is a mode

`--publish` is a boolean flag that selects a mode, as `--verify` does. It
resolves its own run set: exactly what `--all` resolves
(`store.resolve_all(config_dir=..., with_excluded=False)`).

Accepted with `--publish`:

- `--all` (redundant, no error), `--force-refresh`, `--workers`,
  `--config-dir`, `--debug`, `--info`
- `--dry-run` (see D3)
- `--excel-summary`, `--excel-results`, `--excel-results-with-assets`,
  `--excel-dump`: the same run also writes the workbooks, with their existing
  behaviour

Rejected with `--publish`, each with its own `parser.error` message naming the
conflict:

- positional model targets
- `--sweep`
- `--set` (the message points at `[publish] set` in `tassall.toml`)
- `--verify`
- `--with-excluded`

`_validate_main_args` owns these checks. With `--publish`, the existing "specify
a target or use --all" error does not fire.

### D2. App config: the `[publish]` table

```toml
[publish]
dir = "G:/My Drive/Tassall/Reports"
set = ["start_date=1996-01-01"]
pages = "site-pages"
trading = ["MJS-Superfecta"]
```

All four keys are optional, and so is the table.

| Key | Type | Meaning |
|-----|------|---------|
| `dir` | non-empty string | Destination folder. Absent = build locally only. |
| `set` | list of strings | Overrides in the exact `--set` grammar (`param=value`), applied to every model in a publish. |
| `pages` | non-empty string | Folder of caller-owned extra pages (D10). |
| `trading` | list of non-empty strings | Model names to mark as traded on the models page (D8). |

Contract (in `contracts.py`):

```python
@dataclass(frozen=True)
class PublishConfig:
    destination: Path | None = None
    set_overrides: tuple[str, ...] = ()
    pages_dir: Path | None = None
    trading: tuple[str, ...] = ()
```

`AppConfig` gains `publish: PublishConfig` (frozen, defaults to
`PublishConfig()`; `_DEFAULTS` and every existing `AppConfig(...)` construction
in tests are updated).

Loader rules in `config.py`, following the file's existing conventions:

- `"publish"` joins `_KNOWN_KEYS` with its four keys; unknown keys warn as
  today.
- `[publish]` not a table, `dir` / `pages` not a non-empty string, `set` /
  `trading` not a list of non-empty strings: `AppConfigError`.
- Relative `dir` and `pages` stay CWD-relative, like every other path.
- `set` entries are NOT parsed as model overrides at load time. The loader does
  not know model fields, and a publish-only setting must not break ordinary
  runs. They are parsed at publish time by `_collect_base_overrides`, so a bad
  entry is a normal `parser.error`.
- A duplicate name in `trading` is an `AppConfigError`.

The engine's tracked `tassall.toml` gains:

```toml
[publish]
set = ["start_date=2008-07-01"]
```

2008-07-01 is the latest start date pinned by an example config (`adm.ini`,
documented there as the earliest fully clean window), so every example model
runs over a window where its own data is clean and Score compares like with
like.

### D3. The publish flow and its pre-run checks

A new CLI function (suggested `_run_publish_mode`, dispatched from `main()` the
way `_run_verify_mode` is) does, in order:

1. Parse `app_config.publish.set_overrides` with `_collect_base_overrides`.
2. Resolve the run set and build `RunSpec`s with the existing
   `_resolve_targets` / `_build_run_specs` (no sweep). Each spec's **summary
   name** is `spec.display_name or section_name`, which is what
   `RunSummaryRecord.model_name` will carry.
3. Run every pre-run check below. Any failure is a `parser.error` before a
   single model runs.
4. With `--dry-run`: print the existing dry-run list, then the publish plan
   (build folder, destination or "none configured", overrides, pages folder
   with its page count or "none", trading list or "none"), and return.
5. Prepare the build folder (D4).
6. `orchestrator.run_batch(...)` with the site request (D6), then
   `_print_summary_block(records)` as today.
7. Assemble the rest of the site in the build folder (D6).
8. If no record failed and a destination is configured, copy (D5).
9. Open the local front page, then set the exit status (D5).

The batch itself behaves as any batch does today, including the existing
big-batch mode at 50 or more runs (rolling progress, automatic summary
workbook). Publish adds nothing to and removes nothing from that behaviour.

Pre-run checks:

- **Report file names are unique.** `report_file_name(summary_name)` (D4) is
  computed for every spec. Two specs with the same file name, compared
  case-insensitively, stop publish and name both models.
- **Trading names exist.** Every name in `trading` must equal the summary name
  of a spec, exactly. Otherwise publish stops and names the missing model.
- **The pages folder is usable.** If `pages` is configured it must be an
  existing directory, and must not contain a top-level entry named `assets`,
  `models`, `models.html` or `.tassall-site` (case-insensitive).
- **The build folder is owned** (D4).
- **The destination is owned and reachable** (D4), when configured. A
  destination that cannot be created (for example the drive is not mounted)
  stops publish here, not after the run.
- **The folders are distinct.** The destination must not equal the build
  folder, contain it, or be inside it.

### D4. Site layout and owned folders

The build folder is `<output_dir>/site`.

```
site/
  .tassall-site          marker (see below)
  index.html             the caller's index page, or the models page when the
                         pages folder has no index.html
  models.html            the models page, only when a caller index.html exists
  <name>.html            wrapped extra pages
  <other entries>        copied from the pages folder as they are
  assets/                site.css, site.js, logo kit, DM-Sans-OFL.txt
  models/<file>.html     one report per model
```

**Report file name.** `report_file_name(summary_name)` returns the summary name
with every run of characters outside `[A-Za-z0-9._-]` replaced by one hyphen,
leading and trailing hyphens stripped, plus `.html`. An empty result is a
pre-run error. Example: `LifeStrategy Growth (80/20)` gives
`LifeStrategy-Growth-80-20.html`.

**Owned folder.** A folder is owned when it does not exist, is empty, or
contains a file named `.tassall-site` at its top level. Publish never deletes
anything in a folder that is not owned. The marker is a one-line text file:

```
Generated by tassall --publish. Everything in this folder is replaced on every publish.
```

**Preparing the build folder.** If it is owned, delete its contents, recreate
it with `models/` and `assets/`, and write the marker. If it exists, is
non-empty and has no marker, publish stops (pre-run check).

### D5. Copy, failure rule, exit status, auto-open

**Copy** (`publish_site(build_dir, destination)`), only when the destination is
owned:

1. Create the destination if needed and copy the marker first, so an
   interrupted first copy still leaves an owned folder.
2. Copy every file from the build folder, overwriting in place.
3. Delete every destination file that is not in the build, then remove
   directories left empty.

Overwriting in place, not delete-then-recreate, is deliberate: Google Drive for
desktop treats an overwritten file as the same file, which avoids duplicate
"(1)" copies.

**Failure rule.** The local build always completes. If any record has
`failed=True`, the copy is skipped, the destination is left untouched, and the
console names the failed models and says the destination was not updated. A run
that completes with a start shortfall, a coverage warning or a flagged date is
a success.

**Exit status.** 0 when every model ran (whether or not a destination is
configured). 1 when any model failed.

**Console lines** (plain hyphens, no em-dashes), after the summary block:

```
Site built: output\site (26 reports)
Site published: G:\My Drive\Tassall\Reports
```

or, on failure:

```
Site built: output\site (23 reports, 3 failed: MJS-SP-100, MJS-Nasdaq-100, MJS-Russell-200)
Site NOT published: the destination was left untouched because 3 model(s) failed.
```

**Auto-open.** After the build (and the copy, if any), the local
`site/index.html` is opened with the existing `_open_file` helper, on success
and on failure alike. Under pytest this must be patchable the way
`tests/presentation/test_cli_open.py` already patches workbook opening.

### D6. Where pages are rendered

Batches may run in spawned worker processes that return only a
`RunSummaryRecord`, so:

- **Report pages are rendered per run, inside `_execute_loaded_run`,** next to
  the existing `excel_presenter.render(...)` call, when a site request is
  present. `WebPresenter.render_report(result, metrics, model, site,
  summary_name)` writes `site.build_dir / "models" / report_file_name(...)` and
  returns the path; the orchestrator stores the relative path
  (`models/<file>.html`) on the record as `report_file`.
- **Everything else is assembled in the parent by the CLI** after `run_batch`
  returns, from the scored records: copy the assets, write the models page,
  wrap the extra pages.

`run_batch` gains one keyword argument, `site: SiteRequest | None = None`, that
travels to `_run_one_spec` on both the serial and the parallel path (the
`RunTask` tuple grows by one element). `run_batch` does nothing else new: it
does not prepare the folder, assemble the site or copy.

A render failure inside a run is an ordinary run failure: it is caught by the
existing handler in `_run_one_spec` and produces a failure record.

### D7. Display only

The rule, which reviewers should apply literally:

> Any number a reader can read comes from the run's results unchanged. The page
> may arrange, format, colour and scale, and nothing else.

Allowed: sorting, filtering, laying period returns out as a grid, heat-map
colours by rank within a column (the rank only picks a colour and is never
shown), chart axes, log or linear scale, tooltips that repeat a plotted value,
truncating a long value for display.

Not allowed anywhere in `web.py` or `site.js`: sums, products, means, ranks
shown as figures, annualising, counting periods, compounding.

How `web.py` gets its tables: through the existing builders in `excel.py`,
which are the sanctioned presentational grouping already used by the workbook:
`format_effective_window`, `build_summary_row`, `build_annual_hub_table`,
`build_monthly_hub_table`, `build_metrics_table`, `build_allocation_table`,
`build_parameters_table`. Everything else is read straight from contract
fields (`MetricsResult.trades_report`, `universe_metrics`,
`RunSummaryRecord`).

One shared builder is added to `excel.py`: today the Model tab's period table
gets its held-label and stance columns through private helpers
(`_resolve_ticker_series`, `_resolve_possession_series`) inside
`_build_monthly_hub_layout`. Expose one public function that returns the Model
period table with those columns, have the workbook path call it, and have
`web.py` call the same function, so the two presenters cannot drift. No other
`excel.py` behaviour changes: every existing Excel test passes unmodified.

Prototype calculations that are removed, not ported:

| Prototype code | Disposition |
|----------------|-------------|
| Score computed from ranks (`renderModels`) | Use `RunSummaryRecord.score`. |
| `episodes()` / worst-drawdowns tables | Removed (#347). |
| Rolling Returns tab | Removed (#347). |
| Running total of active return chart | Removed (#347). |
| Up and down markets table | Removed (#347). |
| Compounding periods into a month cell | Removed; the grid is monthly-only (D9). |
| Year-total fallback that compounds months | Removed; a year the annual table lacks is blank. |
| `years` count in the header tag | Removed; the tag shows start and end only. |

### D8. The models page

One row per successful record, built from `list[RunSummaryRecord]` after
scoring.

Columns, in order: Model, Type, Score, CAGR, Max drawdown, Sortino, UPI,
Std dev, Best year, Worst year, Sharpe, Market correlation, Final balance.

- **Model cell:** the title (D11) linking to `report_file`, with the record's
  `notes` under it. A record with no `report_file` shows the title unlinked.
- **Type:** derived by a pure function in `web.py` from facts on the record:

  | Type | Rule (first match wins) |
  |------|-------------------------|
  | Benchmark | `status == "benchmark"` |
  | Tactical | `strategy` is `XDM` or `BAA` |
  | Blend | `strategy == "PORTFOLIO"` and `constituents` is non-empty |
  | Portfolio | `strategy == "PORTFOLIO"` |
  | Asset | `strategy == "ASSET"` |

  Any other strategy key shows the key itself.
- **Sorting:** any column; default Score, best first (lower is better). Empty
  values sort last in both directions.
- **Heat map:** Score, CAGR, Max drawdown, Sortino, UPI, Std dev, Best year,
  Worst year, Sharpe, Final balance; red (worse) to green (better) by rank
  within the column across the whole list. For Score and Std dev lower is
  better. Filtering never repaints a row.
- **Filters:** a chip per type present, with its count, and a search box over
  title, name and notes.
- **Lede:** the model count, and whether start dates differ. If every record
  has the same start year the text says so; otherwise it lists the distinct
  start years and says to compare with care. This is string comparison of the
  records' `start_date` values, not arithmetic.
- **Trading pins.** For each name in `trading`, in list order: that model's row
  with a "Trading" tag, then the rows of its `constituents` that are in the
  published set, heaviest weight first (ties in configured order), each tagged
  `Sleeve of <title>, <weight>%`. A model already pinned is not pinned again.
  Pinned rows always sit at the top in pin order, whatever the sort; the
  remaining rows sort beneath them. Filters and search apply to pinned rows
  too. With an empty `trading` list nothing is pinned. Trading and sleeve tags
  appear on the models page only.
- **Failed models** are listed under the table with their `error_msg`.

The page is `index.html`, or `models.html` when a caller index page exists
(D10).

### D9. The report page

One page per model, tabbed. A tab appears only when it has content. The open
tab is the URL fragment (`#metrics`), so a link can target a tab. Tab order:
Summary, Active Returns, Metrics, Annual Returns, Monthly Returns, Drawdowns,
Model Trades, Settings.

Terms used below:

- **Benchmark column key** is `model.benchmark_ticker.ticker`, as in the
  unified frames.
- **Compared** is true when `metrics.benchmark_metrics` is not None and the
  model is not its own benchmark (an `ASSET` model whose single traded ticker
  equals the benchmark ticker). When not compared, every benchmark column,
  series and tile comparison is omitted, and there is no Active Returns tab.
- **Monthly model** means `model.trading_frequency == "ME"`.

**Header:** title (D11); `model.description`; tags for type, strategy, the
window from `format_effective_window`, "Compared with <benchmark>" when
compared, and "Data: <source>"; `model.notes`.

**Summary**

- Six tiles: CAGR, Max drawdown, Sortino, UPI, Worst year, Final balance, each
  with the benchmark's value beside it when compared. Values come from
  `build_summary_row` for the model and for `benchmark_metrics`.
- For a `PORTFOLIO` model: a "What it holds" card with a weights bar. Parts are
  `model.tickers` zipped with `model.portfolio_config.weights`; the caption
  states the rebalance frequency (`portfolio_config.rebalance_frequency`). A
  part whose source is `MODEL` and whose name is in `site.published_names`
  links to that model's report.
- Otherwise, when `metrics.trades_report` has a `current_signal`: a "Where it
  stands now" card with the signal date, the open holding (the trade with
  `is_open`), the next signal, and the score tables behind it. The wording of
  the next signal follows `_write_current_model_signal` in `excel.py`
  (awaiting / multi-asset / single / "no eligible asset"); context table
  headings follow `_signal_context_heading`. Score tables are collapsed by
  default and show the first ten rows with the rest behind "show all".
- Performance summary table (model row, and benchmark row when compared).
- Portfolio growth chart, log or linear, from the `Balance` column of the
  period tables.
- Annual returns bar chart.

**Active Returns** (compared, and the annual table has an `Active Return`
column): the annual active return bar chart and a year table (year, model
return, benchmark return, difference).

**Metrics**

- "Offense and defense" (when the allocation table has universe rows): share
  of time, periods held, average return, average gain, average loss from
  `build_allocation_table`, plus CAGR and max drawdown of the always-held
  hypothetical from `metrics.universe_metrics`.
- "Risk and return metrics": every row of `build_metrics_table`, with its
  `-- Group --` rows rendered as group headings, and the benchmark column when
  compared.

**Annual Returns:** the bar chart and the table (year, inflation, return,
year-end balance, and when compared the benchmark's return and balance and the
difference), from `build_annual_hub_table` for the model and the benchmark
column keys.

**Monthly Returns**

- For a monthly model: a year-by-month heat grid. Each cell is that period's
  `Return` from the period table; the year column is `Return` from the annual
  table. Colours scale to the grid's own values (display scaling).
- For every model: the period table, collapsed, newest first: period end,
  stance, held, return, balance, drawdown, and when compared the benchmark
  return and the active return.
- For a non-monthly model the grid is omitted and the tab is labelled for the
  period ("Weekly Returns", "Daily Returns").

**Drawdowns:** the drawdown chart from the `Drawdown` column of the model and
benchmark period tables. No tables (#347).

**Model Trades** (when the allocation table has asset rows or
`metrics.trades_report` is not None)

- "What it held": the asset rows of `build_allocation_table`, most-held first,
  first twelve shown and the rest behind "show all".
- The trade log from `trades_report.trades`, newest first: number, start, end,
  periods, stance, asset(s), return, benchmark return, excess return. An open
  partial trade (`is_open and is_partial`) shows "open" as its end, with the
  note `partial - includes returns through <as_of>`. Multi-asset holdings are
  formatted as `_format_holding_cell` does.
- `trades_report` exists only for monthly tactical models (an Analytics limit,
  unchanged here). Other models simply have no trade log and no "Where it
  stands now" card.

**Settings:** the rows of `build_parameters_table`, grouped by its section
headers. A value over 260 characters is shortened in the table with the item
count, and the full value stays reachable (expander or `title`).

**No per-asset tabs or tables.** The report never renders `asset_metrics`
tabs, the same default as the workbook without `--excel-results-with-assets`.

### D10. Extra pages

When `pages` is configured:

- Each `*.html` file directly in the folder is the body of one page. Its
  content is inserted verbatim (UTF-8) inside the page shell's `<main>`. The
  file is caller-owned and trusted: it is not escaped or sanitised.
- The navigation label is the file stem with hyphens and underscores turned
  into spaces and each word capitalised (`questions.html` gives "Questions").
  `index.html` is labelled "Home".
- `index.html`, if present, is the front page, and the models page moves to
  `models.html`. Otherwise the models page is `index.html`.
- Navigation order on every page: Home (if present), Models, then the other
  pages alphabetically by file name.
- Every other top-level entry in the folder (files that are not `.html`, and
  subfolders with all their contents) is copied into the site as it is.
- Links inside extra pages are not checked.

With no `pages` folder the navigation holds only "Models".

### D11. `Model.title` from the INI `name:` key

- `Model` gains `title: str = ""`, hydrated from the section's `name` key,
  stripped. The key already appears on asset sections in `configs/assets.ini`
  and is ignored today.
- The section key stays the model's identity. `Model.name`, lookups,
  `MODEL|` references, file names, run ids and every Excel surface are
  unchanged. `_model_display` in `excel.py` keeps returning `model.name`.
- `title` is annotation, not a parameter: it joins `non_overridable_fields` in
  `orchestrator.py`, so `--set title=...` is rejected like `--set name=...`.
- No validation beyond stripping; the pages HTML-escape it.
- Pages show the title when it is non-empty and the summary name otherwise.
- The field is named `title`, not `display_name`, because
  `RunSpec.display_name` already means something else (the file-folded name for
  an ambiguous section).

### D12. Page shell, assets and embedded data

**Shipped assets** live in `src/tassall/presentation/site_assets/`:
`site.css`, `site.js`, the five SVG files and the ICO from `prototype/brand/`,
and `DM-Sans-OFL.txt`. `pyproject.toml` declares them as package data
(`[tool.setuptools.package-data]`), and `web.py` reads them with
`importlib.resources`, so an installed (non-editable) engine works too.

`site.css` is the prototype's file. `site.js` starts from the prototype's file
with these changes:

- remove `renderHome`, `renderFamilies`, `renderFaq`, `staleNote` and every use
  of `DATA.content` and `DATA.deployed`;
- remove every calculation listed in D7;
- read the data shapes this spec defines instead of the workbook-derived ones;
- add the trading pins and the tags of D8.

**Page shell.** Follows `PAGE` in `prototype/build.py.txt`: favicon links, the
stylesheet, the header with the logo (light and dark sources), the navigation,
"Run of <run label>", `<main>`, the footer, the embedded data, the script. The
footer reads "Backtested results, not a record of money actually invested."
Report pages use `../` for every relative reference.

**No outside resources.** No page or asset may reference a network URL for a
script, style, font or image. XML namespace URIs inside SVG files are not
fetches and are fine.

**Embedded data.** Each generated page carries its data as JSON in
`<script id="data" type="application/json">`. Two correctness rules:

- Non-finite floats (`NaN`, `inf`) become `null`. Serialise with
  `allow_nan=False` after converting, so a stray NaN fails the build instead of
  producing a page that cannot parse.
- `<`, `>` and `&` in the JSON text are written as `\u003c`, `\u003e` and
  `\u0026`, so no model note or ticker can close the script element.

Text placed in HTML by Python (titles, navigation labels) is escaped with
`html.escape`. Dates are ISO strings.

**Run label.** One string for the whole site, made once by the CLI from the
publish start time, in the form `December 14, 2026`.

### D13. Contract additions

All in `contracts.py`.

```python
@dataclass(frozen=True)
class SiteRequest:
    """Picklable per-batch inputs for rendering report pages."""
    build_dir: Path
    run_label: str
    published_names: tuple[str, ...]
```

`RunSummaryRecord` gains three defaulted fields, so existing constructions are
unaffected:

- `title: str = ""` - `Model.title`.
- `constituents: tuple[tuple[str, int], ...] = ()` - for a `PORTFOLIO` model,
  the `(ticker, weight)` of each `model.tickers` entry whose source is
  `MODEL`, in configured order. Empty for every other model.
- `report_file: str = ""` - the site-relative path of the report page written
  for this run, empty when none was written.

`_build_summary_record` fills `title` and `constituents`;
`_build_failure_record` fills `title` when a model was loaded.

`WebPresenter` replaces the stub in `web.py`. Its docstring's "Never receives:
Model" line is removed; like `ExcelPresenter` it receives the hydrated `Model`
(see the "Superseded rule" note in `docs/layers/presentation.md`).

## Implementation

Land in tiers, one commit each, suite green after every tier:

1. **Contracts and config.** `PublishConfig`, `AppConfig.publish`,
   `SiteRequest`, the `RunSummaryRecord` fields, `Model.title` and its
   hydration, the `[publish]` loader, the non-overridable field.
2. **Report rendering.** `web.py` report payload and page writer, the shared
   period-table builder in `excel.py`, the shipped assets and package data.
3. **Orchestrator hook.** The `site` argument through serial and parallel
   paths, `report_file` on the record.
4. **Publish mode.** Flag validation, pre-run checks, dry-run plan, build
   folder preparation, models page, extra pages, copy, exit status, auto-open.
5. **Docs and the engine `tassall.toml`.**

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. New presentation tests go in
`tests/presentation/test_web.py` and `tests/presentation/test_cli_publish.py`;
config tests extend `tests/test_config.py`. Tests read the embedded JSON back
out of the written HTML and assert on it; they do not execute JavaScript.

Config and contracts:

- Missing `[publish]` gives `PublishConfig()`; a full table round-trips; each
  wrong type raises `AppConfigError`; a duplicate trading name raises; an
  unknown key warns.
- `Model.title` hydrates from `name:`, is stripped, defaults to empty, and
  `--set title=x` is rejected.

Report page (using existing fixtures such as `TDM_TEST`):

- Every figure in the embedded payload equals the corresponding builder or
  contract value (summary rows, annual rows, period rows, metrics rows, trade
  rows). `np.allclose` for float arrays.
- A NaN in the results becomes `null`, and the page's JSON parses with a strict
  parser.
- A model note containing `</script>` and `&` cannot break out: the written
  file has exactly one data script element and its JSON round-trips the note.
- A `PORTFOLIO` model's parts carry tickers, weights and rebalance frequency;
  a `MODEL` part links only when its name is in `published_names`.
- A model that is its own benchmark has no benchmark series and no Active
  Returns data.
- A non-monthly model has no grid data and no trades; the page still renders.
- The Excel workbook for the same run is unchanged by the shared builder
  (existing Excel tests pass unmodified).

Models page:

- Rows, Score and the type derivation for each of the five types.
- Pins: listed model first, sleeves beneath in weight order, a sleeve outside
  the published set not pinned, no double pin.
- Failed records are listed with their message and have no row.
- The page is `index.html` without a caller index and `models.html` with one.

Site assembly and copy (all on `tmp_path`):

- `report_file_name` cases, including the slash-and-parentheses example and an
  all-punctuation name.
- Owned-folder rule: missing, empty and marked folders are accepted; a
  non-empty unmarked folder is refused and nothing in it is touched.
- Preparing the build folder removes a stale report from a previous build.
- Copy: files overwritten in place, a stale destination file removed, the
  marker copied first, an unowned destination refused.
- Extra pages: wrapping, labels, order, the index rule, verbatim copy of other
  entries, each reserved name refused.
- No generated HTML file references `http://` or `https://` in a `src` or
  `href` attribute.

CLI:

- Each rejected flag combination produces its error; each accepted one
  proceeds.
- `--publish --dry-run` prints the run list and the plan and runs nothing.
- Each pre-run check fails before `run_batch` is called.
- A failing model: the build completes, the copy is skipped, the destination is
  untouched, the exit status is 1.
- A clean run: copy performed, exit status 0, the front page open is requested
  once.
- Serial and parallel (`--workers 2`) publishes produce the same set of report
  files.
- Without `--publish`, `run_batch` receives no site request and no `site`
  folder is created.

Acceptance:

- From the engine root, `tassall --publish` runs the example models and writes
  `output/site` with one report per model and a working models page; a second
  run leaves no stale files.
- The owner opens the published site in a real browser from the Google Drive
  folder, from `file://`, in light and dark mode, and checks one monthly
  tactical model, one blend and one asset against their workbooks. This pass is
  the owner's, after implementation; it is not something a test can replace.

## Constraints

- **No new runtime dependency.** `web.py` uses the standard library only
  (`json`, `html`, `shutil`, `importlib.resources`, `pathlib`). No template
  engine, no chart library, no Markdown library. `requirements.txt` is
  unchanged.
- **xenon:** max-absolute B, cyclomatic complexity <= 10 for every function.
  `presentation/cli.py` (about 1,780 lines) and `orchestrator.py` (about 2,280
  lines) are already large: keep the publish flow in small functions, and put
  site assembly and the copy in `web.py`, not in `cli.py`.
- **mypy strict** on everything in `src/`.
- **All dataclasses in `contracts.py`.**
- **Presentation does zero computation** (D7). `web.py` must not import numpy
  for arithmetic or call pandas aggregation, cumulative or resampling methods.
- **Layer boundaries.** `web.py` reads `BacktestResult`, `MetricsResult`,
  `Model` and `RunSummaryRecord`. It never reads an INI file, never fetches
  prices, and never touches `IndicatorData` or `SignalData` directly.
- **`excel.py` has no import dependency on `cli.py`,** and `web.py` must not
  either. `presentation/__init__.py` keeps exporting `ExcelPresenter` only.
- **Never delete outside an owned folder** (D4).
- **`output/` stays gitignored.** No generated site is committed. Test output
  goes to `tmp_path`.
- **Plain hyphens** in all prose, console and log text; no em-dashes.
- **Naming:** `snake_case` Python; the shipped JavaScript keeps the prototype's
  own style and is not subject to the Python naming rule.

## Docs

- `docs/layers/presentation.md`: status line, Responsibility (the display rule
  as stated in D7), Files, Contracts -> Input, a new "Product 3 - Static site"
  section, the CLI section, and the Deferred entry (static pages landed; the
  hosted application remains).
- `docs/ARCHITECTURE.md`: the layer-stack line for Presentation and the
  "Presentation Phase 2 - Web UI" entry under "Deferred / Future".
- `CLAUDE.md`: the deferred-features bullet (static HTML publish landed via
  #346; the hosted Web UI stays deferred) and the app-config line (`[publish]`).
- `docs/AGENTS.md`: the Presentation row in Build Status.
- `docs/USAGE.md`: `[publish]` under "Application Config", a "Publishing the
  site" section, and "Flags at a Glance".
- `docs/MODEL-CONFIG.md`: the `name` key under "Identity and annotation".
- `docs/layers/model-store.md`: `title` hydration.
- `docs/decisions/2026-12.md` plus its `docs/DECISIONS.md` index line: one
  entry recording the static-site decision, the display rule, the owned-folder
  rule and the engine/lab split for extra pages. It narrows the Web UI
  deferral; no older entry is edited.

## Files

New:

- `src/tassall/presentation/site_assets/` (`site.css`, `site.js`, five SVG
  files, one ICO, `DM-Sans-OFL.txt`)
- `tests/presentation/test_web.py`, `tests/presentation/test_cli_publish.py`

Changed:

- `src/tassall/contracts.py`, `src/tassall/config.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/web.py`, `cli.py`, `excel.py`
- `pyproject.toml`, `tassall.toml`
- `tests/test_config.py`, plus any test that constructs `AppConfig` directly
- the docs listed above

Not changed: `requirements.txt`, `configs/*.ini`, everything under
`issues/346-feat-publish-html-site/prototype/` (reference only).

## Deferred

- **A hosted or interactive web application.** Still deferred.
- **Worst-drawdown tables, rolling returns, the up-and-down-market table and
  the running total of active return.** Analytics work, tracked in #347. Their
  tabs and sections switch on when it lands.
- **Trade log and current signal for non-monthly models.** An Analytics limit
  today; no issue filed.
- **Signal score history** (the workbook's three signal tabs).
- **Per-asset report pages.**
- **Using `title` in Excel output.**
- **A model family concept or an INI `type:` field.** The Type column is
  derived for now and is expected to follow families once they are defined.
- **Link checking in extra pages.**
- **Moving the shared table builders out of `excel.py`** into a neutral module.
- **Lab-side work:** converting the lab's content into files in a pages folder,
  adding `[publish]` to the lab's `tassall.toml`, creating the dedicated Drive
  subfolder, renaming section keys that contain special characters.
