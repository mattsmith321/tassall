# Presentation Layer

**Pipeline position:** Final — consumes `BacktestResult` + `MetricsResult` + `Model`, produces output
**Status:** Excel workbooks, static HTML reports, and CLI built
**Entry points:**
- `src/tassall/presentation/excel.py` — `ExcelPresenter.render()` (per-run workbook) and `write_batch_summary()` (batch workbook)
- `src/tassall/presentation/cli.py` — `main()` (the `tassall` console entry point)
- `src/tassall/presentation/web.py` - `WebPresenter.render_report()` and static site assembly

**Last synced with code:** 2026-12-14

---

## Responsibility

Render backtest results for human consumption. **Zero computation** — all
values come from `MetricsResult` / `BacktestResult`; if something must be
calculated to render it, it belongs in Analytics. One sanctioned exception:
resampling period returns to annual rows for a table is presentational
grouping, not business logic. One named exception on the static site: the
blend allocation calculator (#370) does arithmetic on figures the reader
typed, using shares the engine published. It computes no model figure. See
"The allocation calculator" under Product 3.

Every figure displayed on the static site comes from a run result or a shared
workbook table. The site arranges, formats, colours and scales those values.
Analytics supplies the batch Score. Filtering and sorting change the display
order, and heat ranks affect colour only.

`excel.py` has no import dependency on `cli.py` — the CLI and any future
web API call the same renderers.

**Superseded rule:** the original design said this layer "never receives
`Model`." That rule is dead — `ExcelPresenter.render(result, metrics,
model, output_dir)` takes it, because the Parameters tab renders model
config and the risk-free tab gating reads `taa_config` / ticker lists.
(Older docs claiming otherwise are stale, not authoritative.)

---

## Files

```
src/tassall/presentation/
    __init__.py      ← exports ExcelPresenter ONLY — re-exporting cli would
                        recreate a circular import (cli → orchestrator → excel)
    cli.py           ← main(): argument grammar, resolution, RunSpec assembly;
                        CliPresenter stub (NotImplementedError)
    excel.py         ← ExcelPresenter (hub-and-spoke workbook),
                        write_batch_summary (batch summary workbook),
                        styles / CF / table helpers
    web.py           - report payloads, page shell, navigation, site assembly and copy
    site_assets/     - packaged stylesheet, script, brand images and font licence
```

`xlsxwriter` only — never `openpyxl` in src (tests use openpyxl solely for
round-trip verification of written files).

---

## Contracts

### Input

All types defined in `contracts.py`; producing behavior in each layer's doc.

- **`BacktestResult`** (behavior: `simulation.md`). The unified frames and
  their column keys drive every hub tab; `indicator_data` feeds all three
  signal tabs' LBP score columns; `decision_data` feeds their unshifted picks;
  allocations feed the Model hold labels; and `price_data.source_tickers`
  feeds spoke-tab Ticker columns when backfill provenance exists.
- **`MetricsResult`** (behavior: `analytics.md`). `asset_metrics` keys are the
  candidates for per-asset tabs; `include_asset_tabs` and the benchmark /
  risk-free exemptions decide which candidates are written. `allocation_stats`
  fills the Metrics sheet's allocation table; `trades_report` gates and fills
  the Trades sheet; `annual_inflation` fills every hub's annual table; the real
  pair fills the Metrics and summary products; `run_context.run_id` names the
  output file.
- **`Model`** (hydration behavior: `model-store.md`). Read for the
  Parameters tab, `benchmark_ticker`, and risk-free tab gating
  (`taa_config.possession_mode`, ticker-list membership).
- **`SiteRequest`** carries the build folder, navigation and published model identities
  to batch workers. `Constituent` carries a sleeve reference, weight and resolved
  published report key for links and trading tags.
- **`list[RunSummaryRecord]`** (batch summary and static models page) - produced by
  `Orchestrator.run_batch()`; one row per run, including failed runs. Model
  `status`, `notes` and display `family` remain attached even when a hydrated model fails later
  in the pipeline.
- **`list[VerifyResult]`** (verify console block only) - produced by
  `Orchestrator.run_verify()` after comparing each pinned run with its typed
  `VerifyBaseline`.

### Output

None — terminal layer. Output is rendered files (the Products below), not
a contract type.

---

## Product 1 — Per-Run Workbook (`ExcelPresenter.render`)

Written when the CLI runs with `--excel-results`. File:
`output/{run_context.run_id}.xlsx` (run_id is built from the hydrated
`Model.key` and ends with the one-based batch submission index, so repeated
same-model submissions cannot overwrite one another; it is a filename/log
label, not a stable identifier).

On the CLI, the workbook opens automatically only when every positional target
names one model. `--all`, `--sweep`, whole-file `.ini` targets, and ambiguous
bare names still write workbooks but suppress opening and print the number
written. `--excel-dump` follows the same opening rule. Programmatic
Orchestrator callers opt in separately and default to no GUI launch.

**Tab order:** `Model | Read Me | Parameters | Metrics | Trades | Possession Signals |
Offensive Signals | Defensive Signals | Offensive | Defensive | <benchmark tab,
plus risk-free when gated in; every eligible asset tab only with
--excel-results-with-assets, sorted>`. Trades is omitted when `trades_report`
is `None`; the three signal tabs are always emitted and use a not-available
line when their indicator universe is missing or empty.

The Read Me sheet's final "Asset tabs" entry reflects the active mode. The
default text explains the omitted tabs and names
`--excel-results-with-assets`; the opt-in workbook retains the original
all-assets description in the same cells.

**Parameters ticker rendering:** Model Identity includes the effective model
source. Traded, universe, benchmark, risk-free, and inflation tickers render as bare
symbols when their source matches that run source. A differing source keeps its
`SOURCE|` prefix, and optional validity dates keep the
`:valid_from:valid_to` suffix. The traded-ticker row is present for ASSET and
PORTFOLIO models.

The Parameters sheet's Simulation section records `Trade Execution`, ensuring
the workbook preserves the execution-timing assumption used for the run.
Its Decision Parameters section records both `Num Assets` and
`Num Defensive Assets`. Screened models also show the integer `Period Loss Threshold`.
The substitution audit is available in the debug workbook. Results-workbook
explanations are tracked separately in #336.

**Trades tab:** rendered only when Analytics supplies a non-None
`MetricsResult.trades_report`, which is the TAA, ME-only gate. ASSET and
PORTFOLIO models do not receive this report.
It contains two vertically stacked sections:
- Trade Log: one row per holding episode, with `start_date` as the inclusive first
  calendar day of the first held period, `end_date` as the last held period-end,
  duration, possession, assets, and precomputed model/benchmark/excess returns.
  A single holding stays a bare ticker; multiple distinct holdings share the
  Asset cell as wrapped `weight ticker` lines, with an explicit row height. A
  genuinely partial in-flight terminal episode is the last row, with an open
  end marker and the precomputed last-close as-of note directly beneath the
  table. Missing benchmark and excess values render blank;
- Current Model Signal: terminal DecisionData stance and selected assets followed
  by pre-sorted terminal LBP context tables. A single selection retains the
  one-line `Next:` form; multiple selections use a `Next:` heading followed by
  one bold `weight ticker` worksheet row per holding. An empty terminal selection
  renders "no eligible asset". Every authoritative selected row receives the
  Excel Good style. PERF score columns use sign formatting; RANK scores do not.

Presentation does not regroup holdings, compound returns, classify partial
periods, rank a winner, or calculate BREADTH counts. Those values and decisions
arrive in the Analytics contract.

**Display names (#277):** the workbook's identity strings are single-sourced in
excel.py: `_model_display` (the model key, e.g. "TDM") and `_benchmark_display`
(`Benchmark (TICKER)`; for a #276 MODEL-sourced benchmark the ticker is the
referenced section name). They appear on every identity surface - Performance
Summary Name rows (the tab's own row uses `_tab_display`: the model key on the
Model tab, the sheet name elsewhere, so universe tabs show "Offensive"/
"Defensive" rather than the lowercase internal keys), chart legends and titles
("TDM - Cumulative Return", plain hyphen), the Metrics tab headers, the Trades
heading ("TDM Trades"), and the Parameters Name row. The benchmark's
`MetricsResult.model_name` (`Source:Ticker`) is no longer user-facing. The
`Model` tab keeps its generic name (tabs are structure; titles decouple via
`_tab_display`), and non-identity surfaces deliberately keep their forms: role
labels ("Model Return" / "Benchmark Return"), the Parameters `SOURCE|TICKER`
configuration rendering, and the benchmark's bare-ticker asset-role tab. All
Excel table headers pass through `_safe_table_columns`: trimmed, then made
case-insensitively unique by reserve-and-retry `_N` suffixing, so a
pathologically named model degrades to a suffixed header instead of xlsxwriter
silently omitting the table; no name is rejected (load-time constraints are
#280's territory).

**Hub tabs** (Model, Offensive, Defensive, each asset) share one layout:
- Performance Summary table (strategy row + benchmark row). Start/End Date
  cells show the effective window when it fell short of the requested one
  (`format_effective_window`: `*2006-07-31` / `2026-04-30*`, from
  `BacktestResult.effective_start/end` + shortfall flags — Presentation
  never recomputes). A healthy `open_run` instead shows the earlier of its
  requested end and effective edge without an asterisk; a genuine end shortfall
  retains precedence. Shortfalls use the red `exception_date` style (`#FFC7CE` bg,
  `#9C0006` font) on both rows of every hub tab, since the window is a
  property of the run. An *unexplained* per-asset leading shortfall or
  trailing coverage gap without a model-level shortfall keeps the plain
  requested date with the yellow `warn_bg` background, on the Model tab's
  strategy row only (#317): the flags describe the model's universe, not the
  benchmark or any spoke series, and membership-explained records (#310)
  are expected rather than warnings. Start Date reads
  `BacktestResult.leading_asset_shortfalls` with `membership_explained`
  false; End Date reads trailing coverage gaps with `membership_explained`
  false,
- Annual Returns table with `Inflation` immediately after `Year`,
- an `Active Return` column at the end of the Annual Returns table when
  Analytics supplies annual active data,
- Monthly Returns table (long format). Model always has a held `Ticker`; TAA
  models space-join every filled `allocations.chosen_assets` slot in slot order,
  while ASSET and PORTFOLIO preserve their slot-1 label. TAA Model also has held
  `Possession` before it. Spoke tabs gain a Ticker only when provenance exists.
  When Analytics supplies period active data, `Active Return` is the trailing
  monthly column. Both active columns are omitted from the benchmark tab,
- four stacked line charts (Cumulative Return, Compound Return, Balance,
  Drawdown) with model/benchmark cross-series where those sheets exist. Their
  canonical series/legend order is model, benchmark, universe/asset - rendered
  as the model key then `Benchmark (TICKER)` (#277); the Model tab shows model
  then benchmark because its own series is the leading model series.
  Cross-sheet values use the source sheet's label shift: captured Model layout
  for Model series, provenance-based spoke layout for benchmark series, and
  the writing tab's layout for its own series,
- three following column charts: Annual Returns on every tab, then Annual
  Active Return and per-period Active Returns when that tab has active data.
  The benchmark tab therefore has five charts and other active tabs have seven.
  Annual Active Return uses Analytics' shared-period annual series rather than
  subtracting the two displayed annual bars. Active Returns bars are green when
  the benchmark return for that period is non-negative and red when it is
  negative; a missing benchmark or active value has no colour override. Charts
  occupy contiguous slots and share a column derived from the widest possible
  Model or spoke monthly table, reserving the active column and one blank gap.
  That anchor is K for a TAA Model with Possession and Ticker, and J for a
  one-label Model with no wider spoke provenance.

The Read Me Model entry explains that Active Return uses periods shared with
the benchmark and states the green/up, red/down colour rule.

The Model Ticker is independent of backfill provenance. The Offensive and
Defensive tabs use their own shifted
`allocations.chosen_universe_assets[universe]["next_asset_1"]` series. Each
sleeve label therefore names the same canonical ticker whose return is shown;
these allocation-derived series align label-for-label to the monthly table.
The sleeve labels deliberately remain slot 1 when their configured cardinality
is wider because Simulation's corresponding hypothetical curves are also built
from slot 1 only; making those curves top-N is a separate engine concern.

The Metrics sheet's left table is headed `Metric` plus the two display names
(model key and `Benchmark (TICKER)`, #277); its internal DataFrame keys stay
`Strategy`/`Benchmark`. It places `Real End Balance` after End Balance and
`Real CAGR (inflation-adjusted)` after nominal CAGR for both strategy and
benchmark. Non-finite real values render blank. The hub Performance Summary
remains nominal. Portfolio Performance carries `Best Year` / `Worst Year` as
calendar years (integer format) each followed by its `Best Year Return` /
`Worst Year Return` (percent); there is no separate Annual Statistics
section (#306 - the old headline rows reused the year labels for the return
values and were int-truncated to 0). Note the Model tab summary, batch
summary, and run-summary CSV keep PV's usage, where `Best Year` / `Worst
Year` are the returns. After Period Statistics, a Trading Activity section
shows Trade Count plus annualized and average-per-period turnover. Unsupported
strategy values and every benchmark value render `N/A`; trade count is an
integer and turnover uses percentage formatting.

Percent cells normally carry a green/red font for positive/negative values.
Direction-neutral metrics are exempt: they render in the plain percent style
with no pos/neg font, matching their "deliberately not editorialized" status
in the batch colour-scale map (#218). The neutral sets are `Std Dev` and
`Market Correlation` on the hub Performance Summary
(`_SUMMARY_NEUTRAL_PCT_COLS`); both Standard Deviation variants, both
Turnover variants, and `Market Correlation` on the Metrics sheet
(`_METRIC_NEUTRAL_PCT_METRICS`); and `Stdev`, `Turnover`, and
`US Mkt Correlation` on the batch Summary (`_BATCH_NEUTRAL_PCT_COLS`).

The Metrics sheet's right table (`tbl_allocation`, from column E) reads
`allocation_stats` and only labels and orders the rows (#319). Columns are
`Universe | Asset | Periods Held | % of Periods | Avg Return | Avg Gain |
Avg Loss`. A `-- Universes --` section comes first (Offensive then Defensive,
Asset cell blank), then `-- Assets --`. A ticker is labeled `Offensive` if it
is in the offensive universe, otherwise `Defensive`; only held tickers get
stats and only role tickers get held, so Possession is never a label, and a
ticker in both role universes appears once under Offensive (the Analytics
dedup order). Asset rows are grouped Offensive then Defensive and sorted
within each group by Periods Held descending, ticker alphabetical as the
tiebreak. Every Universe cell carries the Offensive/Defensive highlight
(`alloc_off` / `alloc_def`, the same colours as the signal tabs' conditional
formats, in the table font).

**Signal tabs:** each starts at T₀ (the last warmup period) and continues one
row per live period, so dates align 1:1. `Possession Signals` contains Date,
the strict possession determinant scores (risk-free first, then explicit
possession tickers or derived offensive tickers), `Possession Signal`, and
`Asset Signal`, which space-joins every filled `DecisionData.final_assets` slot
in slot order. `Offensive Signals` and `Defensive Signals` contain
Date, every configured role ticker's score in model order, and the unshifted
`Asset Signal` pick columns at each role's configured width: `num_assets` for
Offensive and `num_defensive_assets` for Defensive. A configured ticker
missing from an indicator frame remains as a blank score column. PERF scores
use the shared `#,##0.00%` percent format; RANK scores use `0.00` and resolve independently per universe.
On each role tab, the score cell for every ticker named in that row's Asset
Signal slot(s) receives the selected gold highlight.

When Market Data reports partial terminal coverage, the Trades tab replaces
the ordinary `Next:` pick with a Bad-red partial-data message naming awaited
tickers. The score context remains visible. On Possession, Offensive, and
Defensive Signals, an awaited ticker's blank score cell on the last row alone
uses the Neutral-yellow warning fill, which keeps the column's score number
format. The marker is suppressed when the displayed tail ends before the
partial anchor row (a Simulation-clipped tail must not mark a complete row).
Table ranges and conditional-format ranges are unchanged. The Trades-tab
message only exists where a Trades report does (monthly TAA): ASSET/PORTFOLIO
placeholder signal sheets have no score cells to mark, while weekly TAA models
still render the terminal markers and rely on the CLI warning to name the
awaited tickers.

**Conditional formatting conventions:**
- The Model monthly Possession column and Possession Signal column use orange
  for offensive and blue for defensive.
- Winner highlight (selected gold `#FDF0CF` fill, `#E0BC6A` border, bold): on
  hub tabs, the Return cell of periods where that tab was the held
  possession/asset - implemented as cross-sheet `INDIRECT("Model!...")`
  formulas using the captured Model column letters and header-row offset.
  Asset tabs use a space-padded `ISNUMBER(FIND(...))` containment formula so
  each member of a joined TAA label matches without substring collisions;
  possession hub tabs retain exact equality.
- Offensive and Defensive Signals apply the same winner highlight to each
  selected ticker's score cell by comparing the row's Asset Signal slot(s) to
  ticker literals. PERF tabs compose the gold fill/border/bold with green/red
  sign-CF font colour; RANK tabs retain the winner highlight without sign CF.
- Possession Signals applies the winner highlight directly while writing each
  score cell, driven by `SignalData.possession_winners` rather than inferred in
  Presentation. ABSOLUTE highlights every asset that beats risk-free, or the
  available risk-free fallback on defensive rows; BREADTH highlights positive-
  momentum contributors on offensive rows only. PERF sign CF composes its
  green/red font with the direct gold fill/border/bold; RANK keeps the gold
  highlight without sign CF.
- Awaited terminal score cells use the direct Neutral-yellow `warn_bg` format;
  this explanatory marker is not winner formatting and does not alter sign CF.
- Green/red sign CF on return columns and PERF score columns (Excel
  'Good'/'Bad' fonts). RANK scores have no sign CF.

**Colour vocabulary:** every hex used by the workbooks lives in the
`_CLR_*` palette block at the top of `excel.py`. Where a colour matches an
Excel built-in cell style it is named and coloured for that style — Good
(`_CLR_GOOD_*`), Bad (`_CLR_BAD_*`, e.g. the shortfall `exception_date`
style), Neutral (`_CLR_NEUTRAL_*`, the coverage-gap `warn_bg` style).
Prefer these generic names for new styling.

**Risk-free tab gating:** the rf ticker always has an `asset_metrics`
entry (Sharpe/Sortino input) but only earns a tab when the signal pipeline
actually ran (`indicator_data.by_universe` non-empty) **and**
`possession_mode == "ABSOLUTE"` (BREADTH never consults the rf score).
Keep-guard: an rf that is also a traded/universe member or the benchmark
keeps its tab on those grounds. Benchmark tab behavior is unconditional.
This gate is unchanged when optional per-asset tabs are suppressed.

---

## Product 2 — Batch Summary Workbook (`write_batch_summary`)

Written once per batch when the CLI runs with `--excel-summary`, after the
run loop completes. File: `output/{batch_run_id}_Summary.xlsx` — the same
`batch_run_id` as the batch log header, so timestamps match.

The CLI always opens a written summary, including for `--all` and `--sweep`.
The one exception is `--publish`, which writes the summary and never opens
it (#364).
When summary and per-model output are both requested, unique per-model paths
open first in write order and the summary opens last. Programmatic Orchestrator
callers default to no GUI launch.

The Summary Table's initial row order is set at write time from the upstream
`RunSummaryRecord.score`: unrankable rows first, then finite Scores descending,
so the minimum-Score tie group ends the result block. The sort is stable within
ties and within the unrankable group. Excel does not re-sort Tables on open, so
the workbook contains the intended physical row order without a manual sort.
The CLI stdout run summary deliberately remains in run order.

One "Summary" worksheet, one Excel Table, one row per `RunSummaryRecord`, and
25 columns in workflow order: Model, Strategy, Status, Score, Variant, Start
Date, End Date, Initial Balance, Final Balance, CAGR, Max. Drawdown, Sortino
Ratio, UPI, Data Source, Stdev, Trades, Turnover, Best Year, Worst Year, Sharpe
Ratio, US Mkt Correlation, Ulcer Index, Real End Balance, Real CAGR, Notes. `Status` is column
C and `Score` is column D. The copy-paste block from Variant through UPI is
contiguous (columns E:M), with Data Source immediately after it. `Score` is the
equal-weight sum of descending competition ranks for CAGR, Sortino, and UPI;
lower is better. Analytics computes it over the complete batch and the
Orchestrator stores it on each record. Presentation performs no cross-run
arithmetic: it renders a guarded live Excel formula with the upstream Score as
its cached value, and sorts by that provided value. `Notes` is the final column
and is written as literal, unwrapped text. The console block has 21 columns: it
omits Score, Trades, Turnover, and Notes. The two surfaces are therefore
intentionally not exact mirrors. Trades is a numeric integer and Turnover is a
percentage; unsupported values and all failed-row metric cells remain blank.
Number formats reuse the per-run workbook's conventions.

Score is batch-scoped. A direct `write_batch_summary()` caller must compute it
over exactly the record population passed to the writer. Editing metrics or the
formula in Excel recalculates Score but does not physically re-sort the Table;
re-sort Score descending manually after such edits.

**Status conditional formatting** uses live formula rules keyed on the
Status column, with all letters and ranges derived from column names:
- `benchmark` applies Excel Neutral styling to the Status cell only.
- `excluded` applies Excel Bad styling to the Status cell only.

These rules are emitted only when at least one record exists. Status never
filters or suppresses execution. The initial row order is set when the workbook
is written; users can still re-sort or filter the Table in Excel afterward.

**Direction-aware 3-color scales** per metric column, using Excel's default
colour-scale palette (`_CLR_SCALE_BAD` `#F8696B` / `_CLR_SCALE_GOOD`
`#63BE7B`; the old zero-centred `#FF6666`/`#66CC66` helper was dead code,
removed 2026-07-19):
- higher-is-better (green high): Final Balance, CAGR, Real End Balance,
  Real CAGR, Best Year, Worst
  Year, Max. Drawdown (stored negative — closer to zero is better),
  Sharpe, Sortino, UPI;
- lower-is-better (green low): Score, Ulcer Index;
- **deliberately uncolored:** Stdev, Trades, Turnover, and US Mkt Correlation
  (interpretation depends on the viewer's situation), plus all identity/
  date columns and Initial Balance. The same neutrality applies to the
  percent font: Stdev, Turnover, and US Mkt Correlation skip the green/red
  pos-neg font and render in the plain percent style (#218).

**Shortfall highlight:** a Start/End Date cell whose value carries the
effective-window asterisk (`*2006-07-31` / `2026-04-30*` — see
`docs/layers/simulation.md` step 3b) gets the `exception_date` style
(Excel 'Bad': `#FFC7CE` background, `#9C0006` font) so incomplete runs
can't pass as clean at a glance.

Failed runs write their identity columns plus `ERROR: <msg>` in the Start
Date cell (never shortfall-highlighted); Score and metric cells stay blank so
color scales aren't polluted.

---

## Product 3 - Static site

Each worker renders its hydrated model, backtest and metrics to a temporary
report in the site's `models/` folder, then installs the completed file with
`os.replace`. Report tabs use the workbook's summary, allocation, metrics,
annual, period and settings builders. The period table shares the workbook's
holding and stance labels. Current signals and trades come from Analytics.

A monthly blend with a qualifying tactical sleeve has a Signals tab after
Summary. Both cards show target weights and the decisions from the embedded
sleeve runs. Fixed holdings and unsupported tactical sleeves have explanatory
rows. A missing decision names the month. A waiting row names the missing
prices and hides the stance. A decided stance with no holdings reads “No
eligible asset”. A finished current period shows a message for the next month.

Published sleeves link to their planned report. A signal sleeve links to its
Signals tab when available. Reports without that tab open on Summary, and a
failed run opens its placeholder. Compare decisions for started cards in the
same month when both runs share data, date range, settings and as-of date.
A blend can impose a different window or its standalone sleeve can receive
different publish overrides. Either can change the pick.
Fixed-weight portfolios show their configured holdings. The Orchestrator
resolves each model sleeve through Model Store and supplies its report link.

**The allocation calculator (#370).** Under the two cards, the same blends show an allocation calculator for the
month the final signals apply to. The reader types one account's balances at
the end of the finished month: a cash or money market amount that sits
outside the model, with an optional target, and one balance per fund. The
card shows each fund's dollar target and change, and lists the trades as
steps: the sales, a wait for them to clear, the purchases, and the cash left
over.

One checkbox picks how the targets are set. Unticked, the account keeps its
own percentages: each fund's balance goes where the engine's `moves` send
it, so only a sleeve whose holdings change trades. Ticked, the total less
cash is split by the blend's target weights. The box starts ticked when the
target month is a rebalance month for the blend.

The table has three percent columns. Actual % is each typed balance as a
share of the fund balances typed. Expected % is published by the engine: the
blend's own fund mix at the end of the finished month. Target % is the
published target weight when the box is ticked, and each target as a share
of the amount invested when it is not.

`web.py` builds the card's data in `_blend_calculator` from
`BlendSignals.allocation`. It composes every sentence (title, intro, the
rebalance note, the notes for each box state, the estimate notes and the
block message) and passes the engine's shares through unrounded. It does no
arithmetic. A blocked allocation gives a card with a one-sentence intro, the
block message and no table; the intro's sentences about typing balances are
left off.

This card is the one place the report page does arithmetic. It is a named
exception to the zero-computation rule and is limited to the following, all
on figures the reader typed:

- Reading an input: `$`, commas and spaces are dropped, a blank is 0, and a
  value is rounded to whole dollars. A value that is not a number or is
  negative, and an amount or a total above $100,000,000, is a problem and no
  target is shown.
- Sums: the fund balances, the total, and the amount to invest (the total
  less the cash target).
- Targets: the amount to invest times a published target weight, or the
  typed balances carried along the published `moves`.
- Rounding in `apportionDollars`: every target is rounded down, and the
  dollars still missing go to the largest fractions, the earlier row first.
  Targets are whole, never negative, and sum to the amount to invest.
- Percentages of the typed figures, and each change as target less balance.

`calculatorFigures` holds all of it and returns every cell's text, which the
table and the copied text both use. The page computes no model figure: the
holdings, target weights, expected weights, the split of a shared fund, the
moves and the rebalance flag all come from Analytics.

The page stores and sends nothing: no `localStorage`, `sessionStorage`,
cookie or request, and a reload clears the inputs. "Copy as text" is the
reader's own export, made on their click. It reports "Copied" only when the
clipboard write resolved or the `execCommand` fallback returned true.
"Clear" empties the inputs and keeps the checkbox.

Monthly tactical reports with eligible decisions show a Signals tab after
Summary. The Summary card links to it. The two cards show the final decision
and the provisional decision for their respective target months. `web.py`
composes the card text from Analytics' period records. The page displays
supplied places and marks, initially showing ten rows plus every marked row.
Waiting cards keep the available scores visible and withhold the pick.
Calendar month-end determines finality, including weekends. A source stamp
does not establish whether an intraday observation was a closing price.

The report heading and models table show `Model.name`, which is always
filled: a model with no `name:` shows its key. When the same key occurs in
two files and neither section has a `name:`, both show the bare key until
each is given one. Their page addresses still differ, because those come
from the run key, which carries the file when the batch holds that key
more than once.

The models table shows the display Family column after Type when any
successful row has a model family. Type and Family dropdowns filter the rows
together. Their counts refer to the full table. The Family dropdown appears
with its column and includes a missing-family option when needed. Search
matches the model name, its key, type and display family. An empty
selection reads "No model matches". The Max DD and Mkt corr headers expose their full
names on hover and to assistive technology. Model notes appear on the
individual report and in the Excel summary, and are omitted from the models
page data. The display family has no effect on the run. Models page rows
carry the run identity as `key` and the model label as `name`. Sleeve rows
and failed model pages also use `name` for their label.

The parent wraps any caller pages before starting the batch. After scoring,
it writes the sortable models page, failed-model placeholders and packaged
assets. The models page tags traded models and their published sleeves
("Trading", "Sleeve of <name>, <weight>%"); a model keeps the first tag it
earns in configured trading order. Tagged rows sort with every other row on
the active column (#349 removed the pinned block). Score is shown as a whole
number, because it is a sum of ranks. The table header stays at the top of the
window while the page scrolls, as long as the window is wide enough to show
the table without sideways scrolling; `site.js` drops the wrapper's sideways
scroll in that case, because a scroll area stops a sticky header reaching
the window (#352). In a narrower window the table scrolls sideways and the
header scrolls away with the page. Each page embeds its own JSON payload and works
when opened directly from disk. Caller HTML is trusted content.

Every table on the site has a filled header band and a faint tint on every
second row (#358). The band is a solid colour, because the models header pins
over the rows that scroll under it. The tint never replaces a cell's own
colour: heat-coloured cells and highlighted rows keep theirs, the monthly
returns grid is not striped at all, and group heading rows are left plain. A
plain table in a caller's page gets the same band and tint. The two colours
are the `--head` and `--stripe` variables in `site.css`, each with a light and
a dark value.

Anything that takes the reader to another page is drawn in the link colour,
the `--link` variable in `site.css` (#365). That covers the header's page
links and the title of each `.linkcards` card in a caller's page, as well as
ordinary links such as the model names on the models page. A card's
description line stays in the secondary text colour. The header does not mark
the current page.

The header's "Run of" note names the date and time the publish run started,
in the build machine's local time, with the zone named as the operating
system reports it: "Run of December 17, 2026 at 7:16 AM Central Standard
Time" (#363). The label is worded once, by `_site_run_label` in `cli.py`,
before any page is written, and travels as the plain string
`SiteRequest.run_label`. A failed model's placeholder page quotes the same
label.

The Drawdowns tab lists each side's ranked episodes below the chart, with
period counts worded in the model's units. Monthly durations use years and
months. The Rolling Returns tab follows Drawdowns when a monthly model has a
full window. It shows the window summaries, then charts the available 3-year
and 5-year series. Each rolling point joins the period axis by its date-only
key. Missing dates leave gaps and an isolated point has a visible marker.
The Active Returns tab shows up, down and all shared periods between its chart
and annual table. A self-benchmark asset shows only its own drawdowns and
rolling returns. Analytics supplies every figure in these sections.

What publish opens when it finishes (#364) depends on how the run ended. A
clean run with a destination opens the destination copy's `index.html`. A
clean run with no destination opens the local build's `index.html`, because
that is the only site. A run that fails opens nothing: a model failed, or the
copy was refused or broke off. An open browser tab therefore means the site
readers see was updated. Publish passes `open_summary=False` to the batch, so
no workbook opens; a summary workbook is still written as usual.

### Folder safety (guardrail)

Publish deletes and overwrites files, so these orders are invariants, not
style. Do not reorder them (#346, seven spec-review rounds):

- **Three roots:** the build folder (`<output_dir>/site`), the destination and
  the pages folder. `check_roots` refuses a root that is a symlink or junction
  (tested before any `exists()`), roots that overlap after `Path.resolve()`,
  and a build folder or destination that is not owned. It runs three times:
  before the run, before the build folder is cleared, and before the copy.
  Nothing lists a folder before its root has been checked.
- **Owned folder:** missing, empty, or holding a top-level regular file
  `.tassall-site`. Publish deletes only inside an owned folder.
- **Marker before deletion:** `prepare_build` and `publish_site` establish the
  marker (exclusive creation, an existing marker is never rewritten) before
  they remove or copy anything.
- **Links are never followed:** a link in the build folder or destination is
  removed itself; a link at any depth in the pages folder stops publish. The
  pages folder is walked twice (check, then write) by the same function, and
  the second walk must find the same wrapped pages.
- **Overwrite in place:** destination files are rewritten, not recreated, so a
  synced folder keeps one file. A file is removed first only when its link
  count from a fresh `os.lstat` calls for it (see `_replace_file`).
- **Refused versus failed:** a failure in the root checks or the marker step
  is "copy refused" (nothing copied or pruned); an `OSError` while copying or
  pruning is "copy failure" (destination may be partly updated). Both exit 1.
- **Known limit:** a filesystem mounted inside a site folder by other means
  than a symlink or junction (a Linux bind mount) is treated as site content.

## CLI (`cli.py` — the `tassall` entry point)

Target grammar (resolution by `ModelStore.resolve()` — canonical grammar in
`model-store.md` § "Resolution"): bare `NAME`, `file.ini`, `file.ini:SECTION`,
or `--all`. Each resolved match becomes a `RunSpec` whose `target_model` is
the explicit `file.ini:SECTION` lookup token. When a section key appears
more than once in the resolved batch, `key` carries `"NAME (file.ini)"` for the summary's
Model column.

The CLI passes argparse's `with_excluded` value into every resolution call.
Without `--with-excluded`, `--all` and whole-file `.ini` targets omit
`status: excluded` sections before RunSpec construction. Bare names and
`file.ini:SECTION` are explicit and never filter. Consequently dry-run and
execution use the same resolved set, and `--sweep` checks its single-target
restriction after any implicit-target filtering. `--verify` is the exception:
`_resolve_verify_targets` always resolves with `with_excluded=True`, so a
baselined `status: excluded` model is still verified (the `verify:` line is the
opt-in gate; non-baselined excluded sections are skipped anyway).

| Flag | Effect |
|---|---|
| `--publish` | Check the site roots, run the non-excluded catalog, rebuild the local site and copy a successful batch to the configured destination. |
| `--excel-results` | per-run hub-and-spoke workbook; CLI auto-open follows the one-model-per-target gate |
| `--excel-results-with-assets` | the per-run workbook plus every eligible per-asset spoke; implies `--excel-results` |
| `--excel-summary` | one batch summary workbook; always auto-opens on the CLI, except under `--publish`; auto-enabled in big-sweep mode (>= `BIG_SWEEP_THRESHOLD` runs, #189), where it replaces the inline Run Summary block |
| `--dry-run` | print the resolved run list and exit — no Orchestrator, no Excel of any kind |
| `--verify` | run only models with a valid `verify:` baseline, replace the console Run Summary with a compact PASS/FAIL block, and exit 1 on any mismatch or failed run; incompatible with `--set`, `--sweep`, and `--dry-run` |
| `--sweep PARAM=GLOB` | parameter sweep; requires exactly **one** resolved model; integer globs `[lo-hi]`, `[lo-hi:step]`, `{a,b,c}`; explicit model-level `lbp_lengths` tuple-sets `{t1, t2, ...}`; scalar sets for `source`, `possession_mode`, and the four LBP weighting aliases; ticker brace variants and ticker-list `EV(pool)`; weight symbol sets `{EX,-EX,...}`; model-level `lbp_weights=EV(x)` and `lbp_lengths=EV(globs)`; repeatable |
| `--set PARAM=VALUE` | fixed override for all runs; Model fields use type hints, sixteen flat LBP aliases use the shared nested-config grammar, and two scalar TAA possession aliases project onto `TaaConfig` |
| `--all` | every non-excluded section in every scanned file (mutually exclusive with positional targets) |
| `--with-excluded` | include `status: excluded` sections in `--all` and whole-file `.ini` batches; explicit targets are unaffected |
| `--config-dir` | scope resolution to one directory |
| `--force-refresh` | bypass market-data disk cache reads |
| `--workers N` | process count for the batch loop; `1` forces serial, otherwise CLI value overrides `[batch].workers`, then auto uses CPU count minus one; capped at 61 on Windows; incompatible with `--verify` |
| `--info` | INFO pipeline narrative across all layers |
| `--debug` | DEBUG logging, including DataFrame diagnostics and failure tracebacks |
| `--excel-dump` | raw layer-DataFrame dump; same CLI auto-open gate as `--excel-results`; an **Orchestrator debug tool**, not part of this layer |

Logging level configuration belongs to `cli.py`. After argument parsing, the
CLI loads `tassall.toml` once; its `default_level` is the no-flag fallback.
`_resolve_log_level()` selects DEBUG when `--debug` or a truthy
`TASSALL_DEBUG` is present, otherwise INFO for `--info`, otherwise the config
default; shared `logging_setup.configure_logging()` configures both the parent
and each spawned worker at the parent's effective root level. Worker warning
attribution is best-effort: Orchestrator warnings carry a run label, while
deeper-layer warnings may interleave without one. The same edge-loaded config
supplies `output_dir` to every workbook-writing path.

Console output uses two channels. `print()` is reserved for product output that
must appear at every tier: the per-model heartbeat, Run Summary, dry-run report,
clean per-run error one-liner, and the batch "N workbook(s) written ... not
auto-opened" note. Per-workbook "written -> path" confirmations are `logging` at
INFO, not `print` -- with auto-open (#111) the file appearing is the
confirmation, so at the quiet default the path lines are suppressed. Diagnostic
output uses `logging`: INFO provides the pipeline narrative and the workbook
paths, DEBUG adds detailed plumbing/DataFrames/tracebacks, and WARNING or higher
remains visible by default.

Batch completion rendering is threshold-gated (#189). Below
`BIG_SWEEP_THRESHOLD` (50) runs, each completion prints one `[k/total] label`
line via `_render_run_completion`, and the inline Run Summary block follows the
batch. At or above the threshold the batch flips to big-sweep mode as one
package: `_BatchProgress` replaces the per-run lines with a compact rolling
`[done/total] pct% - ~ETA left` indicator (thousands separators; ETA from the
overall average completion rate, withheld for the first 10 completions), the
inline Run Summary block is suppressed, and the consolidated summary workbook
is auto-enabled with a one-line notice pointing at its path. Rendering is
TTY-aware, checked once at batch start: interactive stdout gets one line
updated in place via carriage return; redirected stdout gets a periodic
printed line (every 5% of the batch or 30 seconds, whichever fires first).
ERROR one-liners print immediately in both modes - in-place rendering breaks
to a fresh line first so a failure is never overwritten. Both serial and
parallel paths funnel through the same `_render_progress` dispatch.

The console summary block is printed by `_print_summary_block` in
`orchestrator.py`. It includes Status between Strategy and Variant and places
Data Source after the contiguous Variant-through-UPI workflow block. It
intentionally omits Score, Trades, Turnover, and Notes (21 CLI columns versus
25 in the batch workbook). A failed row stops after Model, Strategy,
Status, Variant, and `ERROR: <msg>`; Data Source and metric fields are omitted.

The nine fields from Start Date through Data Source share one per-field
formatter with verification comparison. Both a typed baseline and its
`RunSummaryRecord` are reduced to canonical strings: dates, `.0f` balances,
`.4f` CAGR/MaxDD/Sortino/UPI, and source. The Verify block replaces the Run
Summary only for `--verify`; failed records show their retained error instead of
synthetic field diffs. CLI target provenance owns no-baseline notes: explicit
targets are noted, while `--all` and whole-file expansions skip silently.

LBP `--set` aliases cover lengths, units, weights, and weighting for the default
and all three per-universe targets. Commas or whitespace separate list items.
Empty values are rejected at the CLI edge. All four weight aliases accept one
case-insensitive `EQ`, `EX`, `LL`, `LS`, `KW`, `BC`, `UC`, or `FL` symbol
through `--set`. They accept all-symbol brace sets through `--sweep`. Symbol
values remain bare strings in `RunSpec.overrides` and resolve in the
Orchestrator against that run's effective lengths and units. Numeric LBP
sweeps keep their existing grammar, while string-valued unit sweeps remain
unsupported. Prefixing a
symbol with `-` reverses its final resolved distribution, so both `-EX` and
symbol-set members such as `{EX,-EX}` use the same resolver path.

The four weighting aliases accept exactly one `PERF` or `RANK` token through
`--set`. Sweeps use strict scalar brace sets such as
`lbp_weighting={PERF,RANK}` or
`offensive_lbp_weighting={PERF,RANK}`. Sweep tokens, stored values, and variant
labels are canonical uppercase strings. Semantic membership validation belongs
to Model Store override application, while presentation owns scalar shaping and
empty-token rejection.

Model-level `lbp_lengths=EV([glob] [glob] ...)` treats each whitespace-separated
integer glob as one positional slot. Each pool is deduplicated and sorted
ascending, then the Cartesian product is filtered to strictly-increasing tuples,
giving canonical lexicographic length combinations. One group is allowed; groups
may use different ranges. The parser rejects malformed wrappers, junk or comma
separators between groups, adjacent groups without whitespace, reversal, use on
another numeric field, and an empty filtered result. Length EV expands at the CLI
edge, has no count cap, and does not use weight-EV model preflight. Existing
Orchestrator validation still rejects any generated length arity that conflicts
with the configured units or weights.

Model-level `lbp_lengths` also accepts an explicit tuple-set such as
`{1 3 6, 1 2 4}`. A no-nested-brace fullmatch and internal whitespace distinguish
this form from the legacy comma-pool `{1,3,6}` and multi-group product
`{1,3} {4,6}`, whose parsing is unchanged. Commas separate complete variants;
whitespace separates slots within each variant. Tuple arity must be uniform and is
validated at parse time. Duplicate tuples remain duplicate runs. Per-universe
length aliases reject tuple-set syntax with model-level guidance. Both length EV
and tuple-sets carry explicit parser markers so their already-enumerated variants
pass through normalization without another Cartesian product.

Model-level `lbp_weights=EV(x)` enumerates every ordered distribution of 100
over the loaded model's default LBP length count. Steps are restricted to
`5`, `10`, `20`, or `25`; every slot is at least one step, so zero-weight
corners are excluded. A step too coarse to keep every slot positive raises a
clean CLI error. There is no variant-count cap. EV can cross with one sole,
uniform-arity explicit `lbp_lengths` tuple-set; the set supplies arity without a
model preflight load. Every other model-level length override remains blocked,
including `--set`, comma-pools, glob-products, length EV, and repeated length
sweeps. Per-universe EV is rejected. A weight alias may appear in only one sweep
argument. Nested
consistency is enforced after model load by the Orchestrator; changing a list
count requires matching units and weights, and weights must sum to 100. EV
cannot be reversed; bare `-EV(x)` receives the dedicated "EV cannot be
reversed" error, while `{-EV(x)}` is an unknown symbol set member.

`source` is a scalar, brace-only string sweep: `source={TIINGO,PV}` produces
one run per source and stores a scalar string in each `RunSpec`. A fixed
`--set source=PV` is consumed by the Orchestrator before Model Store hydration;
all remaining overrides apply afterward. Bare ticker overrides supplied by
`--set`, including `Model.tickers` for ASSET and PORTFOLIO, resolve against that
effective source.
EV preflight hydration uses the fixed source override or the first source
sweep value because LBP arity is source-independent.

The two scalar TAA possession aliases are `possession_mode` and
`possession_breadth_threshold`. `--set` accepts a single string or integer.
Mode sweeps use a strict brace set such as
`possession_mode={ABSOLUTE,BREADTH}`; tokens and labels are uppercased.
Threshold sweeps use the numeric glob grammar, but each generated value is
stored as a scalar integer in `RunSpec.overrides`. Multiple positional globs are
rejected because a scalar threshold cannot consume a list. The Orchestrator
projects both aliases onto `TaaConfig` and reuses Model Store validation.

`trade_execution` uses the same strict brace-only scalar-enum sweep path:
`trade_execution={signal_close,next_close}` stores scalar strings in two
`RunSpec` variants. Enum and PORTFOLIO compatibility validation remain shared
with INI hydration and `--set`. Flat int-typed Model fields such as `num_assets`
and `num_defensive_assets` use the numeric glob grammar and store scalar
integers. Non-int flat Model
fields are rejected at parse time as not sweepable, with guidance to use
`--set` for a single value.

Ticker `--sweep` values are dispatched by field name before numeric and weight
grammar. Ticker-list fields use brace sets in which commas separate variants
and whitespace within an element forms one multi-ticker universe, such as
`offensive_tickers={SPY VEU,SPY VXUS}`. Single-ticker fields also require braces
but permit exactly one token per element. The former bare space-separated
ticker sweep grammar is rejected; `--set` remains the one-value path.

A blank brace element is allowed only for `possession_tickers`, where it stores
`[]` and preserves the existing derived-possession behavior in Indicator and
Signal. All other ticker fields reject blanks at parse time, and every set must
contain at least one non-blank element. Ticker-list `EV(SPY VEU VTI)` enumerates
all non-empty unordered subsets of a deduplicated, order-preserving explicit
pool. It expands immediately, can combine with `lbp_lengths`, cannot be
reversed, and has no count cap. The `EV` token is deliberately overloaded three
ways by field: ticker-list `EV(pool)` enumerates non-empty unordered subsets;
model-level `lbp_lengths=EV(globs)` enumerates strictly-increasing positional
length combinations; and model-level `lbp_weights=EV(x)` uses an integer simplex
step and resolves model arity during preflight.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there) plus decisions
that so far live only in code/spec docs:

- **Zero computation, two exceptions** - annual resampling for display is
  grouping, not calculation; the blend allocation calculator (#370) does
  arithmetic on the reader's own typed figures with engine-published shares;
  everything else comes precomputed.
- **`render()` receives `Model`** — supersedes the original "never receives
  Model" rule; the Parameters tab and rf-tab gating made it unavoidable.
- **`xlsxwriter` only** — no `openpyxl` in src.
- **Hub-and-spoke workbook design** - every comparable series uses the same tab
  layout. The fixed Model and universe hubs are always present; a benchmark
  candidate and gated risk-free candidate are retained. Optional asset spokes
  are included only with `--excel-results-with-assets` since #314. Charts
  retain the benchmark spoke they cross-reference.
- **Winner CF keys on Model hold-era columns** - hub-tab highlights reference
  Model's Possession/Ticker labels (what was held), not signal-tab decisions,
  so highlighted returns align with holdings. The earlier Possession-tab
  anchor is superseded.
- **Risk-free tab: two-part gate + keep-guard** — pipeline-ran AND
  ABSOLUTE mode; membership/benchmark force-keeps. Metrics computation is
  never gated, only the tab.
- **Batch scales use Excel's default palette, min/max-anchored** — distinct
  from the zero-centred sign-CF pair; Stdev, Turnover, and US Mkt Correlation
  are deliberately not editorialized, in both the colour scale and the
  percent font (#218).
- **Status highlighting is live and annotation-only** — benchmark rows use
  Neutral identity-cell shading, excluded tags use Bad status-cell shading,
  and neither changes which models run.
- **Output filenames from hydrated names** — `run_context.run_id` /
  `batch_run_id`; the resolver's `file.ini:SECTION` token must never reach
  a filename (2026-07-16 bugfix).
- **Debug Excel is not Presentation** - `--excel-dump` lives in the
  Orchestrator as a raw audit dump; zero formatting, zero computation.
- **Excel auto-open is CLI-default and API-opt-in** - per-model workbooks open
  only when each positional target maps to one model; the summary always opens
  on the CLI, except under `--publish`, which opens no workbook (#364). Both
  Orchestrator open parameters default to false.
- **`__init__.py` does not re-export `CliPresenter`** — cli imports the
  Orchestrator, which imports this package for `ExcelPresenter`; the eager
  re-export closed a circular import (fixed 2026-07-16).

---

## Deferred / Future

- **Hosted Web UI** - A REST API and browser client for model editing and run
  management remain deferred. Static report browsing shipped with #346.
- **`CliPresenter`** — a stub in `cli.py`; rich console rendering beyond
  the summary block has no design yet.
