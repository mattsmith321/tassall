# Consistent model/benchmark display names across Excel results tabs (#277)

**Type:** mod - standardize how the model and benchmark are named on every
surface of the `--excel-results` workbook
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`
**Branch:** mod/excel-display-names  (this PR closes #277)
**Status:** draft v3 (review #2 folded); awaiting re-review

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The per-run Excel workbook names the model and benchmark inconsistently, and
most tabs never show the model's actual name at all:

- Chart legends say the literal word "Model"; chart titles on the `Model` tab
  all start with "Model" ("Model — Cumulative Return", em-dash included).
- The Performance Summary's benchmark row shows `Source:Ticker` (e.g.
  "YF:SPY") while chart legends show the preferred `Benchmark (SPY)` form.
- The Offensive/Defensive tabs' summary `Name` cells show the lowercase
  internal keys "offensive"/"defensive" while their tabs say
  "Offensive"/"Defensive".
- The Metrics tab's column headers say "Strategy" and "Benchmark" - and
  "Strategy" is a terminology violation (the column shows the *model's*
  metrics; Strategy vs Model is a hard vocabulary distinction in this repo).

The practical pain: with several workbooks open, the only way to identify
which model one belongs to is cell A3 of the `Model` tab or the tiny filename
in the title bar.

After this change, each display name is derived ONCE in excel.py and reused
on every IDENTITY surface - everywhere the workbook names the model or the
benchmark as an entity - so the model key (e.g. "TDM") and the benchmark
display form `Benchmark (TICKER)` appear consistently there, and the
scattered literals cannot drift apart again. Non-identity surfaces
deliberately keep their existing forms: role labels ("Model Return" /
"Benchmark Return"), the Parameters tab's `SOURCE|TICKER` configuration
rendering, and the benchmark's bare-ticker asset-role tab.

## Scope

In scope:
- Naming/labeling consistency in the per-run `--excel-results` workbook only.
- All changes confined to `src/tassall/presentation/excel.py` and its tests.
- Em-dash removal in the file's user-facing and log strings (rides along
  because the same strings are being rewritten; see Design item 7).

Out of scope:
- Any Analytics change. `analytics.py:247` sets the benchmark
  `MetricsResult.model_name` to `f"{source}:{ticker}"`; that stays. It is
  established (verified 2026-08-29) that nothing outside excel.py's
  Performance Summary consumes the benchmark's `model_name`, so Presentation
  simply stops printing it.
- Any computation or data change. Presentation stays zero-computation.
- The batch summary workbook (`write_batch_summary`): its "Model" column
  header is a correct role header over many models - unchanged.
- Renaming the `Model` tab (decided: tabs are structure; the tab strip stays
  identical across workbooks). `RESULT_WORKSHEET_NAMES` in contracts.py is
  untouched.
- The Trades table column headers "Model Return" / "Benchmark Return"
  (decided: role labels on data columns stay generic).
- The "Current Model Signal" headings (a concept phrase, not an identity
  label) - unchanged.
- The workbook `title` property (excel.py:414) and fallback filename
  (excel.py:711): both already use `metrics.model_name` == the model key -
  unchanged.
- The Parameters tab's reference-ticker rendering (`SOURCE|TICKER` when a
  ticker's source differs from the run source): that is configuration
  display, not identity display - unchanged.

## Design

All decisions below were agreed with the owner (issue #277 review,
2026-08-29). Numbers are current line references, verified while writing.

### 1. Single-source display names

Add two module-level helpers to excel.py (names indicative; keep them
single-source - no duplicated literals at call sites, and no new dataclass,
per the contracts.py hard rule):

```python
def _model_display(model: Model) -> str:
    return model.name

def _benchmark_display(model: Model) -> str:
    return f"Benchmark ({model.benchmark_ticker.ticker})"
```

`model.name` equals `metrics.model_name` (Analytics sets it from `model.name`
at analytics.py:237); the helpers take `model` because every sheet writer
already receives it, minimizing signature threading. Works unchanged for
MODEL-sourced benchmarks (#276), where `benchmark_ticker.ticker` holds the
referenced section name -> "Benchmark (MJS-Blended)".

Additionally a tab display helper for title/summary prefixes:

```python
def _tab_display(sheet_name: str, model: Model) -> str:
    return _model_display(model) if sheet_name == _SHEET_MODEL else sheet_name
```

Pure functions -> directly unit-testable.

### 2. Chart legends (`_hub_chart_series_specs`, excel.py:2054-2075)

The leading series spec is currently `(_SHEET_MODEL, _SHEET_MODEL)` - the
literal "Model" as series name. It becomes `(model display, _SHEET_MODEL)`:
the series NAME is the model key; the series SOURCE SHEET stays the `Model`
sheet. The benchmark spec `(f"Benchmark ({bm_ticker})", bm_ticker)` keeps the
same rendered string but builds it via `_benchmark_display` so the literal
exists once. The trailing universe/asset series name stays `sheet_name`. The
function needs access to the display names - pass `model` (or the two
strings) through `_write_hub_charts` / `_write_hub_charts_if_available`,
which already receive `model` at excel.py:2215-2245.

Canonical legend order (Model, Benchmark, universe/asset; Model tab leads
with its own series, #130) is unchanged - only the rendered names change.

### 3. Chart titles (excel.py:2124) and the data-not-available line (excel.py:2282)

`full_title = f"{sheet_name} — {raw_title}"` becomes
`f"{_tab_display(sheet_name, model)} - {raw_title}"` (plain hyphen). So the
Model tab charts read "TDM - Cumulative Return" etc., while universe/asset
tabs keep their sheet name as prefix (asset tabs, including the benchmark's
own asset tab, show the bare ticker: the tab is that asset's *asset-role*
view; the `Benchmark (...)` form is for benchmark-role surfaces).

excel.py:2282 `f"{sheet_name} — data not available"` keeps `sheet_name` (it
renders when `tab_metrics is None`, which never happens for the Model tab in
`render()`) but its em-dash becomes a plain hyphen.

### 4. Performance Summary rows (`_write_summary_section`, excel.py:1776-1831)

Both row names become explicit:
- First row (the tab's own series): `Name` = `_tab_display(sheet_name, model)`.
  On the Model tab this is the model key (unchanged value); on asset tabs the
  ticker (unchanged); on Offensive/Defensive tabs this FIXES the lowercase
  "offensive"/"defensive" leak (their `MetricsResult.model_name` is the
  internal `COL_KEY_*` key, analytics.py:1609).
- Benchmark row: `Name` = `_benchmark_display(model)`, replacing the
  "YF:SPY" form.

Mechanism: `build_summary_row` (excel.py:905) gains an optional
`display_name: str | None = None` parameter used as
`"Name": display_name or m.model_name`. Verified safe: `build_summary_row`
is called only at excel.py:1813/1815. (The orchestrator's excel.py imports
are `ExcelPresenter`, `write_batch_summary`, and `format_effective_window`;
only the last is a summary-row helper, and `build_summary_row` itself has
no callers outside excel.py.) `_write_summary_section` does not currently know
the sheet name - thread `sheet_name` (or the resolved display string) into it
from `write_hub_sheet`.

### 5. Metrics tab headers (`_write_metrics_left_table`, excel.py:2869-2901)

The visible headers `["Metric", "Strategy", "Benchmark"]` (written at
excel.py:2874-2877 and used as the `tbl_metrics` Excel-table column names at
excel.py:2901) become `["Metric", <model display>, <benchmark display>]`.

The INTERNAL DataFrame column keys in `build_metrics_table` (excel.py:1410)
stay `"Metric"/"Strategy"/"Benchmark"` - they are plumbing, not user-facing,
and keeping them stable avoids rewriting every row-builder dict and its
tests. Only the written headers change: pass the two display names into
`_write_metrics_left_table` from `write_metrics_sheet` (which has `model`).
Widen columns B/C from 22 to 24 if "Benchmark (LONG-NAME)" clips; cosmetic,
implementer's judgment.

**Header-collision policy (owner-approved, 2026-08-29).** Excel table
column names must be unique case-insensitively, and a model's name is a
free-form INI section name - `[Metric]`, `[metric]`, or even
`[Benchmark (VFINX)]` are legal, so the dynamic headers CAN collide.
Current behavior: `_add_table` (excel.py:672-700) dedups exact-case
duplicates by appending `_N`, but its `seen` map is case-sensitive, so a
case-only duplicate reaches xlsxwriter, which warns
(`Duplicate header name in add_table()`), returns -2, and silently omits
the whole table - a latent bug for every table in the file. Policy:
graceful deterministic fallback, NO name rejection anywhere.

- Harden `_add_table`'s dedup so it guarantees case-insensitive
  uniqueness of the FINAL emitted names: maintain a casefolded set of
  every name emitted so far; for each incoming header whose casefolded
  form is already taken, try `<name>_1`, `<name>_2`, ... until a
  candidate's casefolded form is unused, then emit and reserve it
  (original casing preserved). Merely casefolding the current `seen`
  counter is NOT sufficient: generated names are never reserved, so
  `['Date', 'date', 'date_1']` would emit `date_1` twice and xlsxwriter
  would again omit the table (reachable in principle via the Possession
  table's dynamic ticker columns; spec review #2, finding 1). With the
  reserve-and-retry algorithm the fix is genuinely file-wide.
- A pathologically named model therefore gets a deterministic suffixed
  header (e.g. second "Metric" -> "Metric_1") in that corner of the
  Metrics tab, and the workbook plus `tbl_metrics` stay fully valid.
  Documented, accepted trade-off; no validation is added at any boundary
  (rejecting such names would push presentation cosmetics into Model
  Store - layer creep, out of scope).
- The header cells written by `_write_metrics_left_table`
  (excel.py:2874-2877) and the table column names passed to `_add_table`
  must end up IDENTICAL in collision cases: compute the safe (deduped)
  header list once and use it for both writes (implementer's choice how
  to factor this; the invariant is no cell-vs-table-header mismatch).

### 6. Trades tab heading (excel.py:2711)

`"Model Trades"` becomes `f"{_model_display(model)} Trades"` (e.g. "TDM
Trades"). Remove the `del model` at excel.py:2705 and update its comment
(model is now used for the heading).

### 7. Em-dash sweep (user-facing and log strings only)

Complete inventory of non-comment em-dashes in excel.py, all converted to
plain hyphens:
- excel.py:2124 chart title separator (rewritten anyway, item 3).
- excel.py:2282 data-not-available separator (item 3).
- excel.py:1386 the `"Universe": "—"` placeholder cell in the allocation
  table. NOTE: this string is also a sentinel compared at excel.py:2998 and
  excel.py:3001 - all three occurrences must change together (ideally hoist
  the literal to one module-level constant).
- excel.py:1148 the `build_possession_table` log message.

Em-dashes in code comments/docstrings are out of scope (cosmetic churn).

## Implementation

Single commit (plus the pre-existing spec commit) is fine; no tiering. The
natural order: add the three helpers -> legends -> titles -> summary rows ->
metrics headers -> trades heading -> em-dash sweep -> tests.

## Tests

All in `tests/presentation/test_excel.py` (fixture context: `_make_model()`
defaults to `name="Test Model"` with benchmark ticker `VFINX`).

Update:
- `_hub_chart_series_specs` expectations (~lines 1158-1210): leading series
  name becomes the model's name instead of `"Model"`; adjust for any
  signature change.
- Benchmark-name derivation spots that build `f"Benchmark ({bm_ticker})"`
  inline (e.g. ~line 1347) may assert via the new helper.
- `build_summary_row` tests: existing no-override behavior must still pass;
  add the `display_name` override case.
- `build_metrics_table` column assertion (line 925) still passes (internal
  keys unchanged) - keep it, it now pins the internal contract.

Add:
- `_model_display` / `_benchmark_display` / `_tab_display` unit tests,
  including a MODEL-sourced benchmark ticker (plain string like
  "MJS-Blended" - no special casing expected, this pins it).
- Rendered-workbook assertions (house style: assert on data being written,
  no round-trip of cell values): Model-tab chart series name = model name;
  chart title = "Test Model - Cumulative Return" (plain hyphen); summary
  benchmark row Name = "Benchmark (VFINX)"; Offensive/Defensive tab summary
  first-row Name = "Offensive"/"Defensive"; Metrics tab written headers =
  model name + "Benchmark (VFINX)" (and `tbl_metrics` table columns match);
  Trades heading = "Test Model Trades".
- A guard that the four swept strings contain no em-dash (assert on the
  written/logged strings, not a source scan).
- Header-collision cases (finding 1 of spec review #1), asserting BOTH the
  written header cells and that `tbl_metrics` is actually created (no
  xlsxwriter duplicate-header warning / omitted table):
  - exact-case collision: model named "Metric" -> deterministic suffixed
    header, table intact;
  - case-only collision: model named "metric" -> deduped case-insensitively,
    table intact (this is the latent-bug regression test);
  - model name equal to the benchmark display (e.g. "Benchmark (VFINX)") ->
    same policy between columns B and C;
  - suffix-chain regression on the dedup helper itself (spec review #2):
    input `['Date', 'date', 'date_1']` emits three case-insensitively
    unique names with original casing preserved (pins that generated
    names are reserved, not just incoming ones).

Acceptance:
- Full suite green: `python -m pytest tests/ -v`.
- Real CLI run: `tassall TDM --excel-results` from the engine root; open the
  workbook and confirm: legends "TDM" / "Benchmark (SPY)", titles
  "TDM - Cumulative Return", summary rows "TDM" + "Benchmark (SPY)",
  Offensive tab summary "Offensive", Metrics headers "TDM" /
  "Benchmark (SPY)", Trades heading "TDM Trades", no em-dashes visible.
  (Matt gives the workbook a real-Excel eyeball at review; no new formula
  features are introduced, so no deep formula verification is needed.)
- Local CI gate set passes, including xenon (max-absolute B, CC <= 10).

## Constraints

- Presentation stays zero-computation; no contracts.py or Analytics changes.
- `RESULT_WORKSHEET_NAMES` and all sheet names unchanged.
- Registry keys, contract fields, CLI surface: untouched.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 - keep
  the helpers trivial and avoid inflating `write_hub_sheet`.
- No new dataclasses (contracts.py hard rule); plain functions/constants only.

## Docs

On close (`/close-issue`):
- `docs/layers/presentation.md`: the hub-tab paragraph (~lines 129-148)
  says the legend order is "Model, Benchmark, universe/asset" - update to
  state the rendered names (model key; `Benchmark (TICKER)`) and that both
  display names are single-sourced; mention the Metrics-tab header change
  (~line 157) and the Trades heading.
- Decision-log entry in `docs/decisions/2026-08.md` + index line in
  `docs/DECISIONS.md`: the display-name convention (one derivation point;
  the model key and `Benchmark (TICKER)` as the identity forms on every
  display-name surface - legends, chart titles, summary rows, Metrics
  headers, Trades heading; the source-prefixed `MetricsResult.model_name`
  retired from those surfaces). The entry must NOT overclaim: role labels,
  the Parameters tab's `SOURCE|TICKER` configuration rendering, and the
  benchmark's bare-ticker asset tab deliberately keep their forms.

## Files

- `src/tassall/presentation/excel.py` - all code changes.
- `tests/presentation/test_excel.py` - test updates/additions.
- (`docs/layers/presentation.md`, `docs/decisions/2026-08.md`,
  `docs/DECISIONS.md` at close.)

## Deferred

- Suppressing the near-duplicate benchmark row on the benchmark's own asset
  tab (its summary shows both the asset row and the benchmark row for the
  same ticker). Pre-existing behavior; a row-suppression change is beyond
  naming. File separately if it bothers in practice.
- Em-dash cleanup outside excel.py (e.g. the cli.py log-format offender) -
  tracked by owner preference, not this issue.
- Any rename of the `Model` tab (decided against, recorded in the issue).
