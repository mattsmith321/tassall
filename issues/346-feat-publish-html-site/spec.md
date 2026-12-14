# `tassall --publish`: a static site of linked HTML reports (#346)

**Type:** feat - a publish mode that runs every non-excluded model and builds
one static site (a models page plus a tabbed report per model), then copies it
to a configured folder
**Files:** `src/tassall/contracts.py`, `src/tassall/config.py`,
`src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/web.py`, `src/tassall/presentation/cli.py`,
`src/tassall/presentation/excel.py` (one shared builder, D7),
`src/tassall/presentation/site_assets/` (new), `pyproject.toml`, tests, docs
(see Docs)
**Branch:** feat/publish-html-site  (this PR closes #346)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Excel workbooks are the only way to look at a run, and they are hard to
browse. The owner is moving off PortfolioVisualizer, and two family members
need to open results without installing anything or learning workbook layouts.

This change adds one command, `tassall --publish`, that:

1. runs every non-excluded model in the run root, with the overrides the run
   root's app config names,
2. builds a folder of linked static HTML pages from that one run (a sortable
   models page, one tabbed report per model, and any caller-owned extra pages),
3. copies the folder to a configured destination, but only when every model
   ran.

The whole site is always rebuilt together. There is no way to regenerate one
page, because Score is ranked across the whole list and a page rebuilt alone
could not agree with the rest.

It must work from both run roots: the engine root (frozen example configs, no
`[publish]` table at all) and the maintainer's lab root (`../tassall-lab`, with
a destination on Google Drive, a common start date, extra pages and a trading
list).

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
- `prototype/build.py.txt` - the prototype builder, stored as text so the
  repo's lint gate does not pick it up. It reads Excel workbooks and is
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
- `WebPresenter`: the report page per model, the models page, placeholder pages
  for failed models, extra-page wrapping, and the shipped style / script / brand
  assets (D6, D8-D10, D12).
- `Model.title`, read from the INI `name:` key (D11).
- Three defaulted `RunSummaryRecord` fields and a `SiteRequest` contract (D13).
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
  `--excel-dump`: the same run also writes the workbooks. Publish uses the
  all-target workbook behaviour that `--all` has today: per-model workbooks are
  not auto-opened (`open_per_model=False`), and a summary workbook is opened
  when one is written (`open_summary=True`).

Rejected with `--publish`, each with its own `parser.error` message naming the
conflict:

- positional model targets
- `--sweep`
- `--set` (the message points at `[publish] set` in `tassall.toml`)
- `--verify`
- `--with-excluded`

Publish flag validation lives in its own function, called from
`_validate_main_args` (which is at cyclomatic complexity 9 today; see
Constraints). With `--publish`, the existing "specify a target or use --all"
error does not fire.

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

`AppConfig` gains `publish: PublishConfig`. The only direct `AppConfig(...)`
constructions are the two in `config.py` (`_DEFAULTS` and the loader's return);
both are updated. No test constructs `AppConfig` directly.

Loader rules in `config.py`, following the file's existing conventions:

- `"publish"` joins `_KNOWN_KEYS` with its four keys; unknown keys warn as
  today.
- `[publish]` not a table, `dir` / `pages` not a non-empty string, `set` /
  `trading` not a list of non-empty strings, a duplicate name in `trading`:
  `AppConfigError`, with the offending key named as `publish.<key>`.
- Relative `dir` and `pages` stay CWD-relative, like every other path.
- `set` entries are NOT parsed as model overrides at load time. The loader does
  not know model fields, and a publish-only setting must not break ordinary
  runs. An ordinary run with a well-typed `set` list containing a bad override
  runs normally.

How `set` entries fail at publish time:

- **Grammar, unknown field or uncoercible value:** caught before any model runs
  by `_collect_base_overrides` (which reports `_parse_set_arg`'s `ValueError`
  through `parser.error`).
- **A field that can never be overridden** (`name`, `title`, `open_run`,
  `warmup_days`): also rejected before any model runs, with a message naming the
  key and `[publish] set`.
- **A value that is valid in general but wrong for a particular model** (for
  example an LBP override on an `ASSET` model): surfaces when that model's
  overrides are applied, as an ordinary failed run under the failure rule (D5).

**The engine's own `tassall.toml` gets no `[publish]` table.** No single start
date fits the example catalog: the universe demos run from 2000-01-01 to
2003-12-31 and `ADM` / `TDM` are pinned to 2008 starts, so any common start
leaves some model with no periods. At the engine root each example model
publishes over its own window, and the models page says the start dates differ
(D8).

### D3. The publish flow and its pre-run checks

A new CLI function (suggested `_run_publish_mode`, dispatched from `main()` the
way `_run_verify_mode` is) does, in order:

1. Parse `app_config.publish.set_overrides` with `_collect_base_overrides` and
   reject the never-overridable keys (D2).
2. Resolve the run set and build `RunSpec`s with the existing
   `_resolve_targets` / `_build_run_specs` (no sweep). No resolved models is
   the existing `parser.error`, raised before anything else.
3. Fix each spec's **summary name** and store it in `RunSpec.display_name`:
   `"{section} ({file})"` when the section name occurs in more than one file
   (today's folding), otherwise the section name. Today an unambiguous spec
   leaves `display_name` empty, and a model that fails to load is then reported
   under the encoded `file.ini:SECTION` lookup token. Setting it on every
   publish spec makes `RunSummaryRecord.model_name` equal the summary name on
   the success path and the failure path alike. Successful names are unchanged,
   because the resolved section name is the canonical spelling `Model.name`
   carries. The `RunSpec.display_name` docstring is updated to say publish sets
   it on every spec.
4. Discover the extra pages and compute the site navigation (D10).
5. Run every pre-run check below. Any failure is a `parser.error` before a
   single model runs. **Every check is read-only:** none creates, deletes or
   modifies anything.
6. With `--dry-run`: print the existing dry-run list, then the publish plan
   (build folder, destination or "none configured", overrides, pages folder
   with its page count or "none", trading list or "none"), and return. A dry
   run writes nothing, runs nothing and opens nothing.
7. Prepare the build folder (D4).
8. `orchestrator.run_batch(...)` with the site request (D6), then
   `_print_summary_block(records)` as today.
9. Assemble the rest of the site in the build folder (D6).
10. If no record failed and a destination is configured, copy (D5).
11. Open the local front page, then set the exit status (D5).

The batch itself behaves as any batch does today, including the existing
big-batch mode at 50 or more runs (rolling progress, automatic summary
workbook, inline summary suppressed). Publish adds nothing to and removes
nothing from that behaviour.

Pre-run checks:

- **Report file names are valid and unique.** `report_file_name(summary_name)`
  (D4) is computed for every spec. An invalid name stops publish and names the
  model. Two specs with the same file name, compared case-insensitively, stop
  publish and name both models.
- **Trading names exist.** Every name in `trading` must equal a spec's summary
  name exactly (case-sensitive). Otherwise publish stops and names the missing
  model.
- **The pages folder is usable** (D10), when configured.
- **The three roots do not overlap.** Take the build folder, the destination
  (when configured) and the pages folder (when configured). Resolve each
  (`Path.resolve()`), and compare with `os.path.normcase` so Windows case and
  existing aliases do not hide an overlap. No two may be equal, and none may be
  an ancestor of another. Because the build folder is `<output_dir>/site`, a
  destination equal to `output_dir` or to the run root fails this check even
  when it carries a marker.
- **The build folder is owned** (D4).
- **The destination is owned and reachable,** when configured. If it exists it
  must be owned (D4). If it does not exist, its nearest existing ancestor must
  be a directory, which catches an unmounted drive. The check never creates the
  destination.

### D4. Site layout, file names and owned folders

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
  models/<file>.html     one report per model, or a placeholder for a model
                         that failed
```

**Report file name.** `report_file_name(summary_name)` returns the summary name
with every run of characters outside `[A-Za-z0-9._-]` replaced by one hyphen,
leading and trailing hyphens and dots stripped, plus `.html`. Example:
`LifeStrategy Growth (80/20)` gives `LifeStrategy-Growth-80-20.html`. The name
is invalid, and a pre-run error, when the stem is empty, is longer than 100
characters, or is a Windows device name compared case-insensitively (`CON`,
`PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`).

**Owned folder.** A folder is owned when it does not exist, is empty, or has a
top-level entry named `.tassall-site` that is a regular file (not a directory,
symlink or junction). Publish never deletes anything in a folder that is not
owned. The marker is a one-line text file:

```
Generated by tassall --publish. Everything in this folder is replaced on every publish.
```

**Preparing the build folder.** Recheck that it is owned, then delete its
contents, recreate it with `models/` and `assets/`, and write the marker.

**Links are never followed.** Wherever publish deletes or overwrites (the build
folder and the destination), a symlink or junction is treated as an entry to be
removed itself. Publish never descends into one and never writes through one.

### D5. Copy, failure rule, exit status, auto-open

**Copy** (`publish_site(build_dir, destination)`):

1. Immediately before any change, recheck that the destination is owned and
   that the three roots still do not overlap (a run can take minutes).
2. Create the destination if it does not exist, and write the marker if it is
   absent, before anything else.
3. For each entry in the build, reconcile the destination entry first. If the
   destination has an entry of a different type at that path (a file where the
   build has a directory, or the reverse), or the entry is a symlink or
   junction, or it is a regular file with more than one hard link, remove that
   entry. Then create the directory or copy the file. A plain regular file is
   overwritten in place.
4. Remove every destination entry that is not in the build, except the marker,
   then remove directories left empty.

Overwriting in place, not delete-then-recreate, is deliberate: Google Drive for
desktop treats an overwritten file as the same file, which avoids duplicate
"(1)" copies.

The copy is not atomic and cannot be made so over a synced folder. What this
design guarantees instead is a clean retry: because the marker exists before
the first file lands, an interrupted first copy leaves an owned folder, and the
next publish completes it.

**Failure rule.** The local build always completes. If any record has
`failed=True`, the copy is skipped, the destination is left untouched, and the
console names the failed models and says the destination was not updated. A run
that completes with a start shortfall, a coverage warning or a flagged date is
a success.

**Copy failure.** If the copy raises `OSError` at any point, publish stops
copying, reports it, and keeps the completed local site. The destination may be
partly updated; it is not described as untouched.

**Exit status.** 0 when every model ran and the copy, if one was due,
completed. 1 when any model failed or the copy failed. The status is set with
`sys.exit(1)`, as verify mode does, after the site is built, the result is
reported and the open has been requested.

**Console lines** (plain hyphens, no em-dashes), after the summary block:

```
Site built: output\site (26 reports)
Site published: G:\My Drive\Tassall\Reports
```

on a model failure:

```
Site built: output\site (23 reports, 3 failed: MJS-SP-100, MJS-Nasdaq-100, MJS-Russell-200)
Site NOT published: the destination was left untouched because 3 model(s) failed.
```

on a copy failure:

```
Site built: output\site (26 reports)
Site NOT fully published: copying to G:\My Drive\Tassall\Reports failed (<error>).
The local site is complete. Run publish again to finish the copy.
```

**Auto-open.** After the build (and the copy attempt, if any), the local
`site/index.html` is opened once with the existing `_open_file` helper, on
success and on failure alike. Tests patch it the way
`tests/presentation/test_cli_open.py` patches workbook opening.

### D6. Where pages are rendered

Batches may run in spawned worker processes that return only a
`RunSummaryRecord`, so:

- **Report pages are rendered per run, inside `_execute_loaded_run`,** next to
  the existing `excel_presenter.render(...)` call, when a site request is
  present. `WebPresenter.render_report(result, metrics, model, site,
  summary_name)` writes the page to a temporary name in `site.build_dir /
  "models"` and moves it to `report_file_name(summary_name)` with `os.replace`
  only when it is complete, so a final file name never holds a partial page.
  The orchestrator stores the site-relative path (`models/<file>.html`) on the
  record as `report_file`.
- **HTML paths stay out of the workbook path list.** `written_paths` and the
  "N workbook(s) written" line keep counting workbooks only.
- **Everything else is assembled in the parent by the CLI** after `run_batch`
  returns, from the scored records: copy the assets, write the models page,
  wrap the extra pages, and write a placeholder page for each failed model.

`run_batch` gains one keyword argument, `site: SiteRequest | None = None`. It
travels through every seam that carries a run: the `RunTask` alias (one more
element), the task list built in `_run_batch_parallel`, the unpack and forward
in `_run_spec_in_worker`, the serial call in `_run_batch_serial`, and
`_run_one_spec` to `_execute_loaded_run`. The tests in
`tests/test_orchestrator.py` that build the old tuple are updated. `run_batch`
does nothing else new: it does not prepare the folder, assemble the site or
copy.

A render failure inside a run is an ordinary run failure: the existing handler
in `_run_one_spec` turns it into a failure record, the temporary file is
removed, and sibling reports are unaffected. Report names are unique by the
pre-run check and the shared assets are written by the parent, so workers
cannot collide.

**Placeholder pages.** For every failed record the parent writes
`models/<report_file_name(record.model_name)>` as a short page in the site
shell: the model's title or name, "This model did not run in the publish of
<run label>.", and the record's `error_msg`. Every link to a published model
therefore resolves on the local site, including a blend's link to a sleeve that
failed. `report_file` on a failed record stays empty.

### D7. Display only

The rule, which reviewers should apply literally:

> Any number a reader can read comes from the run's results unchanged. The page
> may arrange, format, colour and scale, and nothing else.

Allowed: sorting, filtering, laying period returns out as a grid, heat-map
colours by rank within a column (the rank only picks a colour and is never
shown), chart axes, log or linear scale, tooltips that repeat a plotted value,
shortening a long value for display, and counting the rows the page itself
displays (the model count in the lede, the count on a filter chip).

Not allowed anywhere in `web.py` or `site.js`: sums, products, means, ranks
shown as figures, annualising, compounding, counting periods, or deriving a
count by parsing a value.

How `web.py` gets its tables: through the existing builders in `excel.py`,
which are the sanctioned presentational grouping already used by the workbook
and are callable without a workbook: `format_effective_window`,
`build_summary_row`, `build_annual_hub_table`, `build_monthly_hub_table`,
`build_metrics_table`, `build_allocation_table`, `build_parameters_table`.
Everything else is read straight from contract fields
(`MetricsResult.trades_report`, `universe_metrics`, `RunSummaryRecord`).

How the builders are called:

- The model series use `COL_KEY_MODEL`. The benchmark series use the bare
  benchmark ticker (`model.benchmark_ticker.ticker`).
- `annual_inflation`, `active_annual_returns` and `active_period_returns` are
  passed explicitly from `MetricsResult`, as the Model tab passes them.
- Model and benchmark rows are matched by index label (year, period date),
  never by position. A label one side lacks is blank on that side.
- Active returns come from Analytics' shared-observation frame and can cover
  fewer periods or years than either return series. A missing active value is
  blank; it is never filled by subtracting.

One shared builder is added to `excel.py`: today the Model tab's period table
gets its held-label and stance columns through private helpers
(`_resolve_ticker_series`, `_resolve_possession_series`) inside
`_build_monthly_hub_layout`. Add one public function that wraps those resolvers
and `build_monthly_hub_table` and returns the Model period table (or None),
have `_build_monthly_hub_layout` call it for the Model column, and have
`web.py` call the same function. `_build_monthly_hub_layout` keeps its spoke
handling, its optional columns, its None case, its column coordinates and its
reserved chart spacing. No workbook output changes: every existing Excel test
passes unmodified.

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
| Item count on a long Settings value | Removed; the value is shortened, with no count. |

### D8. The models page

One row per successful record, built from `list[RunSummaryRecord]` after
scoring.

Columns, in order: Model, Type, Score, CAGR, Max drawdown, Sortino, UPI,
Std dev, Best year, Worst year, Sharpe, Market correlation, Final balance.
Final balance is the record's `end_balance`; Score is its nullable `score`.

- **Model cell:** the title (D11) linking to `report_file`, with the record's
  `notes` under it.
- **Type:** derived by a pure function in `web.py` from facts on the record:

  | Type | Rule (first match wins) |
  |------|-------------------------|
  | Benchmark | `status == "benchmark"` |
  | Tactical | `strategy` is `XDM` or `BAA` |
  | Blend | `strategy == "PORTFOLIO"` and `constituents` is non-empty |
  | Portfolio | `strategy == "PORTFOLIO"` |
  | Asset | `strategy == "ASSET"` |

  Any other strategy key shows the key itself.
- **Sorting:** any column; default Score, best first (lower is better). Missing
  values sort last in both directions.
- **Heat map:** Score, CAGR, Max drawdown, Sortino, UPI, Std dev, Best year,
  Worst year, Sharpe, Final balance; red (worse) to green (better) by rank
  within the column across the whole list. For Score and Std dev lower is
  better. Missing values get no colour. Filtering never repaints a row.
- **Filters:** a chip per type present, with its count, and a search box over
  title, name and notes.
- **Lede:** the model count, and whether start dates differ. The start year of
  a row is the four digits of its `start_date` after removing a leading `*`
  (the shortfall decoration); the displayed date keeps the asterisk. Only
  successful rows count. One distinct year: the text says every model starts in
  that year. More than one: it lists the distinct years and says to compare
  rows with care. No successful rows: the text says no model ran, and the table
  is omitted.
- **Trading pins.** For each name in `trading`, in list order: that model's row
  with a "Trading" tag, then the rows of its `constituents` that are in the
  published set, heaviest weight first (ties in configured order), each tagged
  `Sleeve of <title>, <weight>%`. A constituent is matched to a published model
  by the lookup in D13. A model already pinned is not pinned again. Pinned rows
  always sit at the top in pin order, whatever the sort; the remaining rows
  sort beneath them. Filters and search apply to pinned rows too. With an empty
  `trading` list nothing is pinned. Trading and sleeve tags appear on the
  models page only.
- **Failed models** are listed under the table with their `error_msg`, each
  linking to its placeholder page (D6).

The page is `index.html`, or `models.html` when a caller index page exists
(D10).

### D9. The report page

One page per model, tabbed. A tab appears only when it has content. The open
tab is the URL fragment (`#metrics`), so a link can target a tab. Tab order:
Summary, Active Returns, Metrics, Annual Returns, period returns, Drawdowns,
Model Trades, Settings.

Terms used below:

- **Compared** is true when `metrics.benchmark_metrics` is not None and the
  model is not its own benchmark. A model is its own benchmark when its
  strategy is `ASSET` and its single traded ticker equals the benchmark ticker
  (Simulation writes the `model` column separately and inserts the benchmark
  under its ticker, so the two series are the same data). The test is ticker
  equality, not the section name. When not compared, every benchmark column,
  series and tile comparison is omitted, and there is no Active Returns tab.
- **Period label** comes from `model.trading_frequency`: `ME` is "Monthly", any
  `W-*` alias is "Weekly", `D` and `B` are "Daily", anything else is "Period".
- **Monthly model** means `model.trading_frequency == "ME"`.

**Header:** title (D11); `model.description`; tags for type, strategy, the
window from `format_effective_window`, "Compared with <benchmark>" when
compared, and "Data: <source>"; `model.notes`. The "All models" breadcrumb uses
the models page link from the site navigation (D10), not a fixed file name.

**Summary**

- Six tiles: CAGR, Max drawdown, Sortino, UPI, Worst year, Final balance, each
  with the benchmark's value beside it when compared. Values come from
  `build_summary_row` for the model and for `benchmark_metrics`.
- For a **fixed-weight** `PORTFOLIO` model (`portfolio_config.weights` is
  non-empty and as long as `model.tickers`): a "What it holds" card with a
  weights bar. Parts are `model.tickers` paired with those weights; the caption
  states the rebalance frequency (`portfolio_config.rebalance_frequency`). A
  part whose source is `MODEL` links to that model's report when the lookup in
  D13 finds it in the published set.
- A `PORTFOLIO` model **without fixed weights** (a point-in-time membership
  universe, where `weights` is empty by design) gets no card. Presentation does
  not work out weights and does not present every historical member as a
  current holding.
- Otherwise, when `metrics.trades_report` is not None and has a
  `current_signal`: a "Where it stands now" card with the signal date, the open
  holding, the next signal, and the score tables behind it.
  - The open holding is the trade with `is_open`. A signal can exist without an
    open trade (the signal comes from terminal decisions, the open episode from
    terminal held allocations); the holding line is then omitted.
  - The wording of the next signal follows `_write_current_model_signal` in
    `excel.py` for all its cases: awaiting data, several assets with weights,
    one asset, and "no eligible asset".
  - Context table headings follow `_signal_context_heading`.
  - Score tables are collapsed by default and show the first ten rows with the
    rest behind "show all".
- Performance summary table (model row, and benchmark row when compared).
- Portfolio growth chart, log or linear, from the `Balance` column of the
  period tables.
- Annual returns bar chart.

**Active Returns** (compared, and the annual table has an `Active Return`
column): the annual active return bar chart and a year table (year, model
return, benchmark return, difference).

**Metrics**

- "Offense and defense" (when the allocation table has universe rows): share
  of time, periods held, average return, average gain, average loss from the
  universe rows of `build_allocation_table`. That table also holds marker and
  separator rows, which are skipped. CAGR and max drawdown of the always-held
  hypothetical come from `metrics.universe_metrics`, keyed by
  `COL_KEY_OFFENSIVE` / `COL_KEY_DEFENSIVE` (the table's display labels are
  "Offensive" / "Defensive"). Analytics omits a hypothetical with too few
  observations; those two cells are then blank and the held-period figures
  still show.
- "Risk and return metrics": every row of `build_metrics_table`, with its
  `-- Group --` rows rendered as group headings, and the benchmark column when
  compared. Text cells such as `N/A` are shown as text.

**Annual Returns:** the bar chart and the table (year, inflation, return,
year-end balance, and when compared the benchmark's return and balance and the
difference), from `build_annual_hub_table` for the model and the benchmark.

**Period returns** (tab labelled "<Period label> Returns")

- For a monthly model: a year-by-month heat grid with one cell per available
  period label, placed by the label's year and month. A month with no period
  (a clipped start, a partial end) is blank. The year column is `Return` from
  the annual table. Colours scale to the grid's own values (display scaling).
- For every model: the period table, collapsed, newest first: period end,
  stance, held, return, balance, drawdown, and when compared the benchmark
  return and the active return.
- A non-monthly model has no grid.

**Drawdowns:** the drawdown chart from the `Drawdown` column of the model and
benchmark period tables. No tables (#347).

**Model Trades** (when the allocation table has asset rows or
`metrics.trades_report` is not None)

- "What it held": the asset rows of `build_allocation_table`, sorted by periods
  held, most first, across both universes with the ticker as tiebreak (the
  builder groups them by universe first). The first twelve show and the rest
  sit behind "show all".
- The trade log from `trades_report.trades`, newest first, using the trade's
  own fields: number, start, end, duration, stance, asset(s), return, benchmark
  return, excess return. An open partial trade (`is_open and is_partial`) shows
  "open" as its end, with the note `partial - includes returns through
  <as_of>`. Multi-asset holdings are formatted as `_format_holding_cell` does.
- `trades_report` exists only for monthly tactical models (Analytics requires a
  TAA config, non-empty indicator universes and `ME`; unchanged here). Other
  models have no trade log and no "Where it stands now" card.

**Settings:** the rows of `build_parameters_table`, grouped by its section
headers. A value over 260 characters is shortened to its first 200 characters
and an ellipsis, with the full value reachable (expander or `title`).

**No per-asset tabs or tables.** The report never renders `asset_metrics`
tabs, the same default as the workbook without `--excel-results-with-assets`.

### D10. Extra pages and site navigation

When `pages` is configured:

- Each regular file directly in the folder whose name ends in `.html`
  (case-insensitive) is the body of one page. Its content is inserted verbatim
  (UTF-8) inside the page shell's `<main>`. The file is caller-owned and
  trusted: it is not escaped or sanitised.
- A wrapped page's file name must match `[A-Za-z0-9._-]+`, so it is safe as a
  link without encoding. Any other name is a pre-run error naming the file.
- The navigation label is the file stem with hyphens and underscores turned
  into spaces and each word capitalised (`questions.html` gives "Questions").
  `index.html` is labelled "Home".
- `index.html`, if present, is the front page, and the models page moves to
  `models.html`. Otherwise the models page is `index.html`.
- Every other top-level entry in the folder (files that are not `.html`, and
  subfolders with all their contents) is copied into the site as it is.
- Links inside extra pages are not checked.

Pre-run errors for the pages folder (D3): the folder is missing or not a
directory; two top-level entries have names that differ only by case; a
top-level entry is named `assets`, `models`, `models.html` or `.tassall-site`
(case-insensitive); an entry named `index.html` (case-insensitive) is not a
regular file.

**Navigation is computed once, in the parent, before the run.** It is an
ordered tuple of `(label, site-relative href)`: Home (if a caller index
exists), Models, then the other wrapped pages alphabetically by file name. With
no pages folder it holds only "Models". It travels to the workers on the
`SiteRequest` (D13), so a report page builds exactly the same navigation bar as
every other page, with `../` in front of each href.

**Wrapped pages and the page script.** A wrapped page carries embedded data
`{"kind": "page"}`. For that kind the shared script leaves `<main>` alone. (The
prototype script falls back to drawing the models page for an unknown kind;
that fallback is removed.)

**The offline guarantee covers what the engine generates and ships.** Extra
pages are inserted as written; if the caller's HTML references the network,
that is the caller's choice and is not checked.

### D11. `Model.title` from the INI `name:` key

- `Model` gains `title: str = ""`, hydrated from the `name` key, stripped. The
  key already appears on asset sections in `configs/assets.ini` and is ignored
  today.
- **Inheritance:** `name` is read like `notes`: through the section, the
  file-local `[DEFAULT]`, then the configured global `defaults.ini`. A section
  that sets `name:` to nothing overrides an inherited value with an empty
  title.
- The section key stays the model's identity. `Model.name`, lookups,
  `MODEL|` references, file names, run ids and every Excel surface are
  unchanged. `_model_display` in `excel.py` keeps returning `model.name`.
- `title` is annotation, not a parameter. `--set title=...` is rejected with
  its own message (for example: "Model field 'title' is display annotation read
  from the INI 'name' key and cannot be overridden; edit the INI instead."),
  beside the existing checks in `orchestrator.py`. The existing `name` message
  is unchanged. `title` also joins `non_overridable_fields`.
- Verify baselines are raw metadata plus fixed comparison fields and need no
  title.
- No validation beyond stripping; the pages escape it.
- Pages show the title when it is non-empty and the summary name otherwise.
- The field is named `title`, not `display_name`, because
  `RunSpec.display_name` already means something else.

### D12. Page shell, assets and embedded data

**Shipped assets** live in `src/tassall/presentation/site_assets/`:
`site.css`, `site.js`, the five SVG files and the ICO from `prototype/brand/`,
and `DM-Sans-OFL.txt`. `pyproject.toml` declares them as package data on
`tassall.presentation` (`site_assets/*`). `web.py` reads each one with
`importlib.resources.files("tassall.presentation").joinpath("site_assets",
name).read_bytes()` and writes the bytes out. It never treats the resource as a
filesystem path, so an installed (non-editable) engine works too.

`site.css` is the prototype's file. `site.js` starts from the prototype's file
with these changes:

- remove `renderHome`, `renderFamilies`, `renderFaq`, `staleNote` and every use
  of `DATA.content` and `DATA.deployed`;
- remove every calculation listed in D7;
- read the data shapes this spec defines instead of the workbook-derived ones;
- take every link from the embedded data (navigation, models page, report
  files); no file name is hard-coded in the script;
- handle `kind` values `models`, `report`, `failed` and `page`, with no
  fallback for an unknown kind;
- add the trading pins and the tags of D8;
- tolerate `null` everywhere a figure can be missing: chart series, heat-map
  inputs, sorting, formatting.

**Text safety in the script.** Every string from the embedded data is put on
the page as text (`textContent`, which is what the prototype's `h()` helper
does for its `text` option), never as HTML.

**Page shell.** Follows `PAGE` in `prototype/build.py.txt`: favicon links, the
stylesheet, the header with the logo (light and dark sources), the navigation,
"Run of <run label>", `<main>`, the footer, the embedded data, the script. The
footer reads "Backtested results, not a record of money actually invested."

**No outside resources.** Nothing the engine generates or ships may reference a
network URL for a script, style, font or image. XML namespace URIs inside SVG
files are not fetches and are fine.

**Embedded data.** Each generated page carries its data as JSON in
`<script id="data" type="application/json">`.

- Before encoding, the payload is normalised recursively: numpy and pandas
  scalars become plain Python values, dates and timestamps become ISO strings,
  and non-finite floats (`NaN`, `inf`) become `null`.
- Strings pass through unchanged. A placeholder such as `N/A` or an empty
  string stays that string; nothing is coerced to zero.
- Encoding uses `allow_nan=False`, so a non-finite value that escaped
  normalisation fails the build instead of producing a page that cannot parse.
- `<`, `>` and `&` in the JSON text are written as `\u003c`, `\u003e` and
  `\u0026`, so no model note or ticker can close the script element.

Text placed in HTML by Python (titles, navigation labels) is escaped with
`html.escape`.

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
    navigation: tuple[tuple[str, str], ...]   # (label, site-relative href)
    models_href: str                          # "index.html" or "models.html"
```

It holds only paths, strings and tuples, so it pickles under spawn.

`RunSummaryRecord` gains three defaulted fields, so existing constructions are
unaffected:

- `title: str = ""` - `Model.title`.
- `constituents: tuple[tuple[str, int], ...] = ()` - for a fixed-weight
  `PORTFOLIO` model, the `(ticker, weight)` of each `model.tickers` entry whose
  source is `MODEL`, in configured order, with the reference spelled as the INI
  spells it. Empty for every other model, including a `PORTFOLIO` without fixed
  weights.
- `report_file: str = ""` - the site-relative path of the report page written
  for this run, empty when none was written.

`_build_summary_record` fills `title` and `constituents`;
`_build_failure_record` fills `title` when a model was loaded.

**Matching a `MODEL|` reference to a published model.** The model store
resolves a reference case-insensitively and rejects an ambiguous one, so a
reference that loads names exactly one section, possibly in a different letter
case from the INI spelling (`MODEL|core` for `[Core]`). One helper in `web.py`
does the lookup for both the report's weights bar and the models page pins: it
compares the reference with the published summary names case-insensitively and
returns the published name, or nothing. A reference to an excluded model, or to
a section whose summary name was folded with its file name, finds nothing and
is shown unlinked and unpinned.

`WebPresenter` replaces the stub in `web.py`. Its docstring's "Never receives:
Model" line is removed; like `ExcelPresenter` it receives the hydrated `Model`
(see the "Superseded rule" note in `docs/layers/presentation.md`).

## Implementation

Land in tiers, one commit each, suite green after every tier:

1. **Contracts and config.** `PublishConfig`, `AppConfig.publish`,
   `SiteRequest`, the `RunSummaryRecord` fields, `Model.title` and its
   hydration, the `[publish]` loader, the `title` override rejection.
2. **Report rendering.** `web.py` report payload and page writer, the shared
   period-table builder in `excel.py`, the shipped assets and package data.
3. **Orchestrator hook.** The `site` argument through serial and parallel
   paths, `report_file` on the record.
4. **Publish mode.** Flag validation, summary names, navigation, pre-run
   checks, dry-run plan, build folder preparation, models page, extra pages,
   placeholders, copy, exit status, auto-open.
5. **Docs.**

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. New presentation tests go in
`tests/presentation/test_web.py` and `tests/presentation/test_cli_publish.py`;
config tests extend `tests/test_config.py`. Tests read the embedded JSON back
out of the written HTML and assert on it; they do not execute JavaScript.

Config and contracts:

- Missing `[publish]` gives `PublishConfig()`; a full table round-trips; each
  wrong type raises `AppConfigError` naming `publish.<key>`; a duplicate
  trading name raises; an unknown key warns.
- An ordinary (non-publish) run with a well-typed `set` list holding a bad
  override runs normally.
- `Model.title`: hydrated from `name:` and stripped; empty by default;
  inherited from a file `[DEFAULT]`; a section value overrides the inherited
  one; an explicit blank in a section gives an empty title.
- `--set title=x` is rejected with the title message, and `--set name=x` still
  gives the existing name message.

Report page (using existing fixtures such as `TDM_TEST`):

- Every figure in the embedded payload equals the corresponding builder or
  contract value (summary rows, annual rows, period rows, metrics rows, trade
  rows). `np.allclose` for float arrays.
- A NaN in the results becomes `null`; an `N/A` cell stays the string `N/A`;
  the page's JSON parses with a strict parser.
- A model note containing `</script>` and `&` cannot break out: the written
  file has exactly one data script element and its JSON round-trips the note.
- Fixed-weight `PORTFOLIO` of plain assets: parts with weights and rebalance
  frequency, no links.
- Fixed-weight blend: a `MODEL` part links when its name is published, links
  when the reference differs from the section only by case, and does not link
  when the constituent is excluded.
- A `PORTFOLIO` without fixed weights (a membership universe) has no parts and
  renders.
- An `ASSET` model whose section name differs from its ticker but whose ticker
  equals the benchmark ticker is not compared; a `status: benchmark` model with
  a different benchmark ticker is compared.
- A monthly model whose window starts mid-year and ends mid-year: the grid has
  one cell per available period, blanks elsewhere, and year totals equal the
  annual table.
- A non-monthly model has no grid and no trades, the tab is labelled for its
  period, and the page renders.
- Current signal cases: no signal, a signal with no open trade, awaiting data,
  several assets.
- A universe hypothetical missing from `universe_metrics` leaves its two cells
  blank and keeps the held-period figures.
- Navigation and breadcrumb hrefs written into a report for three site shapes:
  no pages, extra pages without an index, a caller index plus extra pages.
- A report is written under a temporary name and only appears under its final
  name when complete; a render failure leaves no file under the final name.
- The Excel workbook for the same run is unchanged by the shared builder
  (existing Excel tests pass unmodified).

Models page:

- Rows, Score and the type derivation for each of the five types.
- Missing Score: the row sorts last ascending and descending and has no heat
  colour.
- Lede: two rows in the same start year, one with a decorated date, read as one
  year; two different years are both listed; the all-failed case.
- Pins: listed model first, sleeves beneath in weight order, a reference that
  differs by case still pinned, a sleeve outside the published set not pinned,
  no double pin.
- Failed records are listed with their message, have no row, and link to a
  placeholder page that exists.
- The page is `index.html` without a caller index and `models.html` with one.

Site assembly and copy (all on `tmp_path`):

- `report_file_name`: the slash-and-parentheses example, an all-punctuation
  name, a device name (`CON`), an over-long name.
- Owned-folder rule: missing, empty and marked folders are accepted; a
  non-empty unmarked folder is refused; a directory named `.tassall-site` does
  not count as a marker.
- Root overlap: every refused pairing (build and destination, build and pages,
  destination and pages; equal, parent, child), a pair differing only by case
  on Windows, and the destination equal to the output folder. In each case a
  sentinel file outside the site is still present afterwards.
- Preparing the build folder removes a stale report from a previous build.
- Copy: files overwritten in place; a stale destination file removed; a path
  that was a file and is now a directory, and the reverse; the marker written
  first; an unowned destination refused.
- A destination that does not exist is not created by the pre-run checks, by a
  dry run, or by a publish with a failed model.
- Links: a symlink in the destination (skipped on platforms or accounts that
  cannot create one) is removed itself and its target is untouched.
- An interrupted copy (an injected `OSError` partway) reports the copy failure,
  exits 1 and keeps the local site; the next publish completes the copy.
- Extra pages: wrapping, labels, order, the index rule, verbatim copy of other
  entries; each reserved name in mixed case, a case-only duplicate, an unsafe
  page file name and a directory named `index.html` are each refused.
- A wrapped page's embedded data is `{"kind": "page"}`.
- No file the engine generates or ships references `http://` or `https://` in
  a `src` or `href` attribute.
- Every shipped asset, including the binary ICO, is readable through
  `importlib.resources` and arrives in the built site byte for byte.

Batch wiring:

- The `tests/test_orchestrator.py` tests that build a `RunTask` are updated for
  the new element, and a `SiteRequest` survives a pickle round trip.
- A real two-worker batch over CSV-backed test models: every parent record's
  `report_file` names a readable report; with one run forced to fail in
  rendering, its record is a failure and the sibling pages are intact.
- HTML reports are not counted in the workbook path list.

CLI:

- Each rejected flag combination produces its error; each accepted one
  proceeds.
- Publish passes `open_per_model=False` and `open_summary=True` to `run_batch`.
- No resolved models gives the existing error.
- `--publish --dry-run` prints the run list and the plan; nothing is written,
  run or opened.
- Each pre-run check fails before `run_batch` is called.
- A model that fails to load appears in the failed list under its section name,
  not the `file.ini:SECTION` token.
- A failing model: the build completes, the copy is skipped, the destination is
  untouched, the front page open is requested once, the exit status is 1.
- A clean run: copy performed, exit status 0, the front page open requested
  once.
- Serial and parallel (`--workers 2`) publishes produce the same set of report
  files.
- Without `--publish`, `run_batch` receives no site request and no `site`
  folder is created.

Acceptance:

- From the engine root, `tassall --publish` runs the resolved example set
  (11 models at the time of writing), exits 0, and writes `output/site` with a
  report for every record and a models page whose lede lists the differing
  start years. A second run leaves no stale files.
- **Package check, once, reported in the implementation entry:** build a wheel
  (`python -m pip wheel . --no-deps -w <tmp>`), confirm every file under
  `site_assets/` is inside it, install it into a scratch environment outside
  the checkout, and confirm the assets load there.
- **The owner's browser pass,** after implementation, from the Google Drive
  folder over `file://`, in light and dark mode. It covers what payload tests
  cannot: every tab opens and a tab link (`#metrics`) lands on its tab; the
  models table sorts on each column with the pinned rows staying on top in pin
  order; filters and search work; links from a report back to the models page
  and to a sleeve's report work; and one monthly tactical model, one blend and
  one asset agree with their workbooks.

## Constraints

- **No new runtime or development dependency.** `web.py` uses the standard
  library only (`json`, `html`, `shutil`, `os`, `importlib.resources`,
  `pathlib`). No template engine, no chart library, no Markdown library, no
  browser-test tooling. `requirements.txt` is unchanged.
- **xenon:** `--max-absolute B --max-modules B --max-average A` on `src/`
  (cyclomatic complexity <= 10 per function). Today `main` and
  `_validate_main_args` are at 9, `run_batch` and the parallel dispatcher at 7,
  `_execute_loaded_run` at 4. So: publish flag validation and the publish flow
  are their own functions, `main` gains one dispatch branch and nothing else,
  and site assembly and the copy live in `web.py`, not `cli.py`.
- **mypy strict** on everything in `src/`.
- **All dataclasses in `contracts.py`.**
- **Presentation does zero computation** (D7). `web.py` must not import numpy
  for arithmetic or call pandas aggregation, cumulative or resampling methods.
- **Layer boundaries.** `web.py` reads `BacktestResult`, `MetricsResult`,
  `Model` and `RunSummaryRecord`. It never reads an INI file, never fetches
  prices, and never touches `IndicatorData` or `SignalData` directly.
- **`excel.py` has no import dependency on `cli.py`,** and `web.py` must not
  either. `presentation/__init__.py` keeps exporting `ExcelPresenter` only.
- **Never delete outside an owned folder, and never follow a link** (D4).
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
  site" section (including that the engine root has no `[publish]` table and
  what the owned-folder rule means for choosing a destination), and "Flags at a
  Glance".
- `docs/MODEL-CONFIG.md`: the `name` key under "Identity and annotation".
- `docs/layers/model-store.md`: `title` hydration and inheritance.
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
- `pyproject.toml`
- `tests/test_config.py`, `tests/test_orchestrator.py`
- the docs listed above

Not changed: `tassall.toml`, `requirements.txt`, `configs/*.ini`, everything
under `issues/346-feat-publish-html-site/prototype/` (reference only).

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
- **A weights view for point-in-time membership portfolios.**
- **A model family concept or an INI `type:` field.** The Type column is
  derived for now and is expected to follow families once they are defined.
- **Link checking in extra pages.**
- **Automated browser tests.** They need new tooling; the interaction checks
  are on the owner's browser pass.
- **Moving the shared table builders out of `excel.py`** into a neutral module.
- **Lab-side work:** converting the lab's content into files in a pages folder,
  adding `[publish]` to the lab's `tassall.toml`, creating the dedicated Drive
  subfolder, renaming section keys that contain special characters.

## Review log

### Review #1 (Codex, 2026-12-14): NO-GO, folded in v2

| # | Finding | Disposition |
|---|---------|-------------|
| 1 | The engine-wide `2008-07-01` start leaves the universe demos (2000-2003) with no periods | Accepted; owner decision: no `[publish]` table at the engine root (D2, Acceptance). |
| 2 | The copy could destroy caller inputs; links; odd names | Accepted: three-root overlap check, regular-file marker, recheck before destructive work, links never followed, name rules (D3, D4, D5, D10). |
| 3 | First-copy and retry semantics | Accepted: read-only pre-run checks, type reconciliation, copy-failure status and message (D3, D5). |
| 4 | Workers cannot build the report shell | Accepted: navigation computed in the parent and carried on `SiteRequest`; `kind: "page"`; offline guarantee scoped (D10, D12, D13). |
| 5 | Resolved, named and published sets differ | Accepted: summary name set on every publish spec, case-insensitive reference lookup, placeholder pages for failed models, temp-then-rename writes (D3, D6, D13). |
| 6 | Membership portfolios have no fixed weights | Accepted: weights card and `constituents` only for fixed-weight portfolios (D9, D13). |
| 7 | Missing and mixed display values | Accepted throughout D7-D9 and D12; the Settings item count is removed. |
| 8 | Title inheritance and override failure timing | Accepted: inherits like `notes`, its own `--set` message, `set` failure stages stated (D2, D11). |
| 9 | Batch wiring, gates and acceptance | Accepted, with two parts declined (below). |

Declined:

- **A 49-versus-50-run threshold test.** Big-batch mode is existing `run_batch`
  behaviour that publish passes through unchanged and existing tests already
  cover. The spec tests what publish controls: the open flags it passes.
- **An automated browser smoke test.** It needs browser tooling, a new
  development dependency, for one feature. The interactions it would cover are
  listed explicitly on the owner's browser pass, and the logic they depend on
  (pin order, links, navigation) is asserted in the embedded data.
