# PV-style annual and active-return bar charts on hub/spoke tabs (#321)

**Type:** feat - three bar charts (Annual Returns, Annual Active Return,
Active Returns) join the four line charts on every hub/spoke tab of the
per-model results workbook, fed by two new active-return series that
Analytics computes per tab and Presentation writes as table columns
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Branch:** feat/hub-active-return-charts  (this PR closes #321)
**Status:** draft v4 (review #3 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Every hub/spoke tab (Model, Offensive, Defensive, benchmark, and the opt-in
asset tabs) carries four stacked line charts - Cumulative Return, Compound
Return, Balance, Drawdown - written by `_write_hub_charts` (excel.py:2385).
Each chart plots Model, Benchmark (cross-sheet from the benchmark's tab when
that tab exists) and, on spokes, the tab's own series, in the legend order
fixed by `_hub_chart_series_specs` (excel.py:2360). All four are
level-over-time lines. Nothing in the workbook shows performance year by
year or period by period against the benchmark, and active return (the tab's
return minus the benchmark's) surfaces only as the annualised scalar
`MetricsResult.active_return`, which every tab's `MetricsResult` carries but
which the workbook renders only for the top-level strategy, on the Metrics
sheet (the hub Performance Summary does not include it; review #3).
Analytics computes the per-period active series inside
`_compute_tracking_error` (analytics.py:1331) and discards it.

Portfolio Visualizer's benchmark comparison shows exactly that view with
three bar charts. This change adds the same three to every hub/spoke tab so
the model-vs-benchmark story reads inside the workbook:

1. **Annual Returns** - annual return bars, one series per legend entry,
   side by side per year.
2. **Annual Active Return** - the tab's active return per year.
3. **Active Returns** - the tab's active return per trading period, each
   bar green when the benchmark's return for that period was non-negative
   and red when it was negative.

Owner decisions recorded on #321 (all locked):

- All three charts on every hub/spoke tab. Charts 2-3 plot the *tab's own*
  active return (Model minus benchmark on the Model tab; sleeve or asset
  minus benchmark on a spoke), the same tab-vs-benchmark definition as
  that tab's `MetricsResult.active_return` scalar. They are skipped on the
  benchmark's own tab. No hub Performance Summary column is added; the
  scalar's display stays as it is today.
- Analytics owns the numbers; Presentation does no subtraction.
- The numbers land as table columns the charts reference.
- No colour pinning of the existing palette. Only chart 3 sets colours,
  per bar, using `_CLR_GOOD_TEXT` (#006100) / `_CLR_BAD_TEXT` (#9C0006).
- The new charts continue the existing stack; the chart column is derived
  from table width instead of the fixed column J.
- "Monthly" means per trading period (the Monthly Returns table already has
  one row per trading period on weekly-cadence models).
- One `Active Return` column appended to each of the Annual and Monthly
  tables; no `Benchmark Return` column; both columns omitted on the
  benchmark's own tab.
- Annual active return = the tab's annual compound return minus the
  benchmark's annual compound return for the same year (not the compound of
  per-period differences).
- Titles follow `"<tab display> - <title>"`; legend bottom on chart 1, off
  on charts 2-3; the colour rule is explained in the Read Me, not on the
  chart (xlsxwriter has no subtitle and the owner declined using an axis
  name for it).

## Scope

In scope:
- Two new `MetricsResult` fields and their computation for the model,
  every universe, and every asset `MetricsResult` (None on the benchmark's).
- `Active Return` column on the Annual Returns and Monthly Returns tables of
  every hub tab except the benchmark's.
- Three new charts per hub tab (chart 1 on every tab; charts 2-3 wherever
  the tab has active series), continuing the existing stack.
- Chart insert column derived from the Model tab's monthly table width.
- Read Me Model-entry sentence; tests; layer docs.

Out of scope:
- The batch summary workbook, the Metrics tab, any other PV chart.
- Pinning line-chart series colours by role (declined on #321).
- Any change to the existing four charts beyond their insert column.
- Presentation-side arithmetic of any kind.

## Design

### Contract (`src/tassall/contracts.py`)

Add to `MetricsResult`, in the "Benchmark-relative metrics" block after
`information_ratio` (contracts.py:1094), both defaulting to `None`:

```python
# Active-return series vs benchmark (#321). None on the benchmark's own
# MetricsResult and when the tab and benchmark share no periods.
active_period_returns: pd.Series | None = None  # date -> tab r - bm r
active_annual_returns: dict[int, float] | None = None  # year -> annual(tab) - annual(bm)
```

Docstring semantics:
- `active_period_returns`: DatetimeIndex of the periods the tab and the
  benchmark share (the inner join `_benchmark_relative_metrics` already
  builds at analytics.py:1377), value = tab period return minus benchmark
  period return. Plain per-period difference; for two or more shared
  periods its `std(ddof=1) * sqrt(ppy)` equals `tracking_error` (with one
  shared period the series has one element and `tracking_error` is its
  `n < 2` guard value `0.0`).
- `active_annual_returns`: for each calendar year present in that joined
  index, `annual(tab, y) - annual(bm, y)` where `annual(s, y) =
  (1 + s[y]).prod() - 1` over the year's shared periods - the rule
  `_compute_yearly_returns` (analytics.py:1133) and the annual table's
  Return column already use. Keys are `int` years, matching
  `annual_inflation`.

`pd` is already imported in contracts.py (`BacktestResult` holds DataFrames).

### Analytics (`src/tassall/analytics/analytics.py`)

**Shared alignment (review #1).** `_benchmark_relative_metrics`
(analytics.py:1366) aligns portfolio, benchmark *and risk-free* returns with
a three-way inner join and drops any row where one of the three is NaN
(analytics.py:1377-1385). Tracking error is computed on that frame. The
active series must use the identical frame, so factor the join into one
helper both callers use:

```python
def _align_benchmark_frame(
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
) -> pd.DataFrame:
    """Inner-join portfolio / benchmark / risk_free and drop NaN rows."""
```

`_benchmark_relative_metrics` calls it in place of its inline `pd.concat`
(no behaviour change; its signature and eight-tuple are unchanged). Add:

```python
def _compute_active_series(
    is_benchmark: bool,
    period_returns: pd.Series,
    benchmark_returns: pd.Series,
    rf_returns: pd.Series,
) -> tuple[pd.Series | None, dict[int, float] | None]:
```

- Returns `(None, None)` when `is_benchmark` or when
  `_align_benchmark_frame(...)` is empty - the same two conditions under
  which `_benchmark_relative_metrics` returns its zeros.
- Otherwise, on `common = _align_benchmark_frame(...)`:
  `active = common["portfolio"] - common["benchmark"]`, and the annual dict
  is `{int(ts.year): float(v) for ts, v in
  (_compute_yearly_returns(common["portfolio"], "") -
  _compute_yearly_returns(common["benchmark"], "")).items()}`.
- Because the frame is shared, `active.std(ddof=1) * sqrt(ppy) ==
  tracking_error` holds by construction for two or more shared periods,
  not by an upstream NaN-free risk-free invariant. With exactly one shared
  period `_compute_tracking_error` returns its `n < 2` guard value `0.0`
  while a one-element `std(ddof=1)` is NaN; the active series still has
  its one element and the annual dict its one year (review #2). The
  contract docstring states the `n >= 2` qualification.

`_compute_metrics` (analytics.py:1417) calls it after
`_benchmark_relative_metrics`, passing the same four inputs, and hands both
values to the `MetricsResult(...)` constructor. Because
`_compute_universe_metrics` (analytics.py:1603) and `_compute_asset_metrics`
(analytics.py:1669) both go through `_compute_metrics` with the benchmark's
period returns, every spoke `MetricsResult` gets its own series with no
further change; the top-level benchmark call passes `is_benchmark=True` and
gets `None`.

**The benchmark ticker's asset entry (review #2).** The benchmark's hub tab
is written from `metrics.asset_metrics[bm_ticker]` (via
`write_asset_sheet`), not from `metrics.benchmark_metrics`, and
`_compute_asset_metrics` builds every ticker with `is_benchmark=False`.
Left alone, that entry would carry an all-zero active series and the
benchmark tab would grow both columns and Charts 2-3. Analytics owns the
fix so Presentation keeps its no-branching rule: `_compute_asset_metrics`
gains a `bm_ticker: str` parameter (passed by `compute`, which already has
it at analytics.py:210), and after building the entry whose key equals
`bm_ticker` sets `entry.active_period_returns = None` and
`entry.active_annual_returns = None`. Nothing else on that entry changes:
its Tier-2 metrics stay whatever `is_benchmark=False` produced today (do
not switch it to `is_benchmark=True`, which would zero beta, R-squared and
the rest and is a behaviour change outside this issue). `MetricsResult` is
a mutable dataclass (`benchmark_metrics` is attached the same way), so this
is a plain attribute assignment.

**Annual window (review #1).** `active_annual_returns` compounds *both*
sides over the shared (inner-joined) periods only. The Annual Returns table
(`build_annual_hub_table`) compounds each tab's own column over every period
that column has. The two agree for any year in which the tab and the
benchmark share every period. They diverge in any *incomplete shared year*:
a partial first, last, or gap year of a shorter-history asset or universe,
and equally the final year on the Model tab when the benchmark's execution
tail is missing (`docs/layers/analytics.md` documents that the model return
is kept past a missing benchmark tail while benchmark-relative metrics use
the common span; review #2). In such a year the tab's visible bar covers
its own periods, the benchmark's visible bar covers the benchmark's own
periods, and Chart 2 covers only the shared periods, so Chart 2 is not
"Chart 1 bar minus bar" there. This is deliberate: subtracting returns
compounded over different periods is not an active return. The contract
docstring, `docs/layers/analytics.md`, and the Read Me text (below) state
it, and analytics tests assert it for both a shorter-history asset and a
ragged benchmark tail on the model series.

No new logging. NaN handling: the join drops NaN rows before the
subtraction, so both outputs are NaN-free.

### Presentation (`src/tassall/presentation/excel.py`)

**Table builders.** Both are pure placement of Analytics numbers.

- `build_annual_hub_table` (excel.py:~1010) gains
  `active_annual_returns: dict[int, float] | None = None`. When not None,
  the frame gets a trailing `Active Return` column =
  `pd.Series(active_annual_returns, dtype=float).reindex(idx).values`
  (NaN where the year is absent). When None, no column.
- `build_monthly_hub_table` (excel.py:1462) gains
  `active_period_returns: pd.Series | None = None`. When not None, a
  trailing `Active Return` column = the series reindexed onto the frame's
  DatetimeIndex (NaN where absent). When None, no column.
- `write_hub_sheet` (excel.py:2640) passes
  `tab_metrics.active_annual_returns` / `tab_metrics.active_period_returns`
  through (`_build_monthly_hub_layout` gains a pass-through parameter). Since
  the benchmark's `MetricsResult` carries `None`, the benchmark tab gets no
  Active Return columns with no tab-specific branching in Presentation.

**Table writers.**

- `_ANNUAL_COLS` stays the six base columns. `_write_annual_section`
  (excel.py:2134) writes `Active Return` as column 6 when the frame has it:
  header, `_write_num_or_blank(..., styles["percent"])` per row, the table
  range widened to 7 columns, and the sign CF loop extended to column 6.
  `_ANNUAL_TABLE_COLS` (excel.py:187) has no readers (verified by grep);
  delete it rather than leave a stale count.
- `_MONTHLY_COLS` stays as is. `_write_monthly_section` (excel.py:2280)
  appends `Active Return` to `col_headers` when the frame has it, at
  `col_active = 6 + label_shift`; `_write_monthly_data_rows` writes it like
  Drawdown (`percent` style, blank on NaN); `_write_monthly_cf` includes
  `col_active` in the sign-CF loop. Keep the winner CF on the Return column
  only. `_write_monthly_data_rows` is already B(9) (review #1): do not add
  a nested branch there. Fold Balance / Drawdown / Active Return into one
  data-driven `(col_name, col_idx, style)` loop, or write the active cell
  from a small helper, so the function stays at or below its current
  complexity.
- `_set_hub_column_widths` (excel.py:2542) adds
  `ws.set_column(6 + label_shift, 6 + label_shift, 14)`. This column index
  overlaps the Performance Summary's fixed metric columns (5..14), which are
  already set to 14, so the width is unchanged in practice; the explicit
  call documents the intent.

**Layout capture.** `_ModelTabLayout` (excel.py:252) gains two fields:

- `annual_hdr_row: int` - the Model tab's Annual Returns header row
  (`annual_start + 1`), so chart 1 can reference the Model tab's annual
  Return column cross-sheet, mirroring `monthly_hdr_row`.
- `chart_col: int` - the chart insert column, derived once on the Model
  tab from the *maximum possible* hub-table width in this workbook (review
  #1), not from the Model tab's realised columns:

  ```
  chart_col = 1                                   # Date
            + max(model_label_shift, spoke_label_shift)
            + len(_MONTHLY_COLS[1:])              # 5 numeric columns
            + 1                                   # Active Return, always reserved
            + 1                                   # one blank gap column
  ```

  `model_label_shift` is the Model tab's own label count (Possession +
  Ticker on a TAA model, Ticker alone on ASSET / PORTFOLIO) and
  `spoke_label_shift` is `_spoke_label_shift(result)` (0 or 1), both
  already in hand in `write_hub_sheet`. The Active Return column is
  reserved whether or not the Model tab's `active_*` fields are present, so
  a spoke that has active data when the Model tab does not (no shared
  periods on the Model, some on a spoke) still gets its gap. On the
  fixture's TAA model (label shift 2) that is column K (index 10); on a
  one-label Model with no provenance spokes it is J (index 9); it is never
  smaller than 8 + spoke_label_shift + 1. Every spoke uses the Model tab's
  `chart_col` so charts sit in the same column on every tab.
  `_CHART_INSERT_COL` is deleted; `_write_hub_charts` takes the column as a
  parameter.

`_build_monthly_hub_layout` (excel.py:2608) is the natural place to compute
both, given `monthly_hdr_row`, the annual header row, the frame, and
`spoke_label_shift`.

**Chart writer.** `_write_hub_charts` (excel.py:2385) currently loops four
`chart_defs` and inserts at `_CHART_TOP_ROW_OFFSET + chart_idx *
_CHART_HEIGHT_ROWS`. Restructure so a running `slot` counter positions each
chart that is actually written, then add the three bar charts after the
four line charts, in this order. Implementer may split the bar charts into
`_write_hub_bar_charts` (or one helper per chart) to keep every function
under the xenon ceiling; `_write_hub_charts` stays the single entry point
called by `_write_hub_charts_if_available` (excel.py:2563).

**Chart inputs (review #1).** Both chart helpers gain the same new
parameters, passed by `write_hub_sheet`, so the MagicMock tests call
`_write_hub_charts` with exactly these:

- `annual_hdr_row: int` - this tab's Annual Returns header row.
- `n_years: int` - annual rows on this tab (0 skips charts 1-2).
- `has_active_annual: bool` / `has_active_period: bool` - whether this
  tab's annual / monthly frame carries the `Active Return` column (i.e.
  `tab_metrics.active_annual_returns` / `.active_period_returns` is not
  None and the frame is non-empty).
- `bm_period_returns: pd.Series | None` - the benchmark's raw period
  returns, `result.period_returns_df[model.benchmark_ticker.ticker]`
  reindexed onto the monthly frame's DatetimeIndex by `write_hub_sheet`
  (NaN where the benchmark has no value). `None` when the monthly frame is
  None.
- `active_period_returns: pd.Series | None` - the tab's
  `tab_metrics.active_period_returns` reindexed onto the same monthly
  DatetimeIndex by `write_hub_sheet` (NaN where the tab has no active
  value), i.e. exactly the values written into the monthly `Active Return`
  column. `None` when the tab has no active series (review #3).
  These two aligned series are the only Chart 3 colour inputs;
  `_write_hub_charts` never touches `result` and never reads cells back.
- `chart_col: int` from `model_layout` (the Model tab passes its own).

`model_layout.annual_hdr_row` reaches the helpers through the existing
`model_layout` parameter.

Shared settings for all three: `wb.add_chart({"type": "column"})`,
`set_title({"name": f"{tab_prefix} - {raw_title}"})`,
`set_y_axis({"name": <label>, "num_format": _PCT_AXIS_FMT})`,
`set_size` with the existing `_CHART_X_SCALE` / `_CHART_Y_SCALE`.

*Chart 1 - "Annual Returns"* (written when `n_years > 0`):
- One series per `(series_name, source_sheet)` from
  `_hub_chart_series_specs(sheet_name, col_key, model,
  include_benchmark=has_bm_series)` - identical gating to the line charts,
  so the Benchmark series appears only when the benchmark tab exists and
  this tab is not the benchmark, and the tab's own series trails on spokes.
- `values`: the source sheet's annual `Return` column (index 2, no label
  shift - the annual table has no label columns), rows
  `hdr + 1 .. hdr + n_years`, where `hdr` is `model_layout.annual_hdr_row`
  for the Model tab source and this tab's own annual header row for a spoke
  or benchmark source (the same "spokes share a layout" assumption the
  monthly cross-sheet series make today).
- `categories`: this tab's annual `Year` column (index 0), same rows. All
  tabs' annual tables share one year index (every column is resampled from
  the same unified frame), so the categories align.
- `set_x_axis({"name": "Year"})`, `set_legend({"position": "bottom"})`.
  Default palette; no colour options.

*Chart 2 - "Annual Active Return"* (written when `n_years > 0` and the tab's
annual frame has the `Active Return` column):
- Single series named `Active Return`, `values` = this tab's annual
  `Active Return` column (index 6), `categories` = this tab's `Year` column.
- `set_x_axis({"name": "Year"})`, `set_legend({"none": True})`. Default
  palette (blue on every tab, accepted).

*Chart 3 - "Active Returns"* (written when `n_periods > 0` and the tab's
monthly frame has the `Active Return` column):
- Single series named `Active Return`, `values` = this tab's monthly
  `Active Return` column (`6 + label_shift`), `categories` = this tab's
  Date column (index 0), rows `monthly_hdr_row + 1 .. + n_periods`.
- `set_x_axis` with the line charts' `_x_axis_opts` (date axis, 12-month
  major unit) plus `"label_position": "low"` (already in `_x_axis_opts`) so
  labels clear negative bars; `set_legend({"none": True})`.
- Per-bar colour via the series `"points"` option: a list of `n_periods`
  entries, `{"fill": {"color": _CLR_GOOD_TEXT}}` when the benchmark's period
  return for that row is `>= 0`, `{"fill": {"color": _CLR_BAD_TEXT}}` when
  `< 0`, and `None` (xlsxwriter's "no override"; confirmed for the pinned
  3.2.9 in review #1) when either the benchmark return or the tab's active
  value for that row is NaN (a blank bar gets no colour override; review
  #2 advisory). The
  benchmark return and the active value per row come from the
  `bm_period_returns` and `active_period_returns` parameters (see Chart
  inputs), both already reindexed onto the monthly frame's index by
  `write_hub_sheet`; positionally, entry *i* of `points` pairs with data
  row *i* of the monthly table. Reading a sign to pick a style is the same
  presentational rule `_write_pct` applies to cells; no arithmetic.
- Pass `"gap": 50` so thin bars remain visible on long histories (PV's look);
  the implementer may tune within 30-100 after a real run.

Chart slots: the four line charts occupy slots 0-3; the bar charts take the
next free slots in order 1, 2, 3. A skipped chart does not consume a slot,
so the benchmark tab's stack is five charts with no gap.

The `logger.debug("... 4 charts inserted")` line reports the actual count.

**Read Me.** `_READ_ME_CONTENT` (excel.py:69) Model entry becomes:

```
"The main results tab. Shows a performance summary comparing the model "
"to its benchmark, annual and monthly returns in a long-format table, "
"and return charts. Active Return columns and charts show this tab's "
"return minus the benchmark's over the periods both have data; on the "
"Active Returns chart each bar is green when the benchmark was up that "
"period and red when it was down."
```

The Offensive / Defensive / asset entries say "the same layout as the Model
tab" and need no edit. `tests/presentation/test_excel.py` mirrors the
expected Read Me text (`_EXPECTED_READ_ME_CONTENT`, ~line 150); update it in
step.

### Decision-log entry

This adds contract fields and a cross-layer surface, so append an entry to
`docs/decisions/2026-09.md` at close (see Docs). No prior entry is
superseded.

## Implementation

Single PR, three commits in this order so each is reviewable and the suite
is green after each:

1. **Contract + Analytics.** Fields, `_align_benchmark_frame`,
   `_compute_active_series`, wiring in `_compute_metrics`, the `bm_ticker`
   nulling in `_compute_asset_metrics`, analytics tests.
2. **Tables.** Builder parameters, writer columns, CF, widths, layout
   fields (`annual_hdr_row`, `chart_col`) and the derived insert column
   replacing `_CHART_INSERT_COL`; presentation table tests; update the two
   existing assertions that pin column 9 (test_excel.py:1776 and :1915).
3. **Charts + Read Me.** The three bar charts, slot logic, Read Me text,
   chart tests, docs.

## Tests

### Analytics (`tests/analytics/`)

- `active_period_returns` equals `period_returns - benchmark_returns` on
  the inner-joined index, for the model `MetricsResult`; `None` on
  `benchmark_metrics`.
- `active_annual_returns[y]` equals `yearly(tab)[y] - yearly(bm)[y]` for
  every year, using the same `(1+r).prod()-1` compounding; keys are `int`.
- Consistency: with two or more shared periods, `tracking_error` equals
  `active_period_returns.std(ddof=1) * sqrt(ppy)` (ties the new series to
  the existing metric), including on an input where the risk-free series
  has a NaN period inside the overlap - that row must be absent from
  `active_period_returns` exactly as it is absent from tracking error
  (the shared-frame guarantee, review #1). Build that input directly
  against `_compute_metrics` / `_compute_active_series`, since
  `AnalyticsLayer.compute` rejects NaN risk-free periods upstream.
- Asset with a shorter history that starts mid-year: the series index
  equals the asset's non-NaN periods (inner join); the annual dict covers
  only years with shared periods; and for the partial first year the value
  equals `yearly(asset over its periods) - yearly(benchmark over the SAME
  periods)`, which differs from `yearly(benchmark over the full year)` -
  assert both the equality and the inequality (annual-window convention,
  review #1).
- Exactly one shared period (a tab with several own returns of which one
  survives the three-way alignment): `active_period_returns` has one
  element, `active_annual_returns` one year, and `tracking_error` is `0.0`
  (review #2).
- Ragged benchmark tail: model series one period longer than the
  benchmark's non-NaN span; the final year's `active_annual_returns` equals
  `yearly(model over shared periods) - yearly(bm over shared periods)` and
  differs from `yearly(model over its full year) - yearly(bm)` (review #2).
- `metrics.asset_metrics[bm_ticker]` has both active fields `None` while
  its other fields equal what `_compute_metrics(..., is_benchmark=False)`
  returns today; every other asset entry has both fields set (review #2).
- No overlap between tab and benchmark: both fields `None`, and the
  existing zeroed Tier-2 metrics are unchanged.

### Presentation fixtures (`tests/presentation/test_excel.py`)

Review #1 found the current fixtures insufficient; these changes are part
of commit 2:

- `_make_metrics` populates `active_period_returns` and
  `active_annual_returns` on the model `MetricsResult` (and on the
  `asset_metrics` entries it builds), consistent with the returns
  `_make_backtest_result` generates; `benchmark_metrics` keeps both `None`.
- `_make_backtest_result`'s benchmark column carries a mix of positive,
  negative, and at least one NaN period return (today it is a constant
  `+0.007`), so the red and `None` point branches are exercised, and the
  fixture's active series is built from that column.
- Existing tests that relied on the constant benchmark return are
  adjusted, not weakened.

### Presentation (`tests/presentation/test_excel.py`)

- `build_annual_hub_table` with a dict adds a trailing `Active Return`
  column aligned by year (NaN for a missing year); without it, no column.
- `build_monthly_hub_table` with a series adds a trailing `Active Return`
  column aligned by date; without it, no column.
- Rendered Model tab (openpyxl round-trip): Annual header row ends with
  `Active Return` at column G; Monthly header row ends with `Active Return`
  after Drawdown.
- Rendered benchmark tab, end to end through `ExcelPresenter.render` with
  `asset_metrics[bm_ticker]` as `AnalyticsLayer` now produces it (both
  active fields `None`): neither Active Return column, and exactly five
  charts (`len(ws._charts) == 5`). This is the assertion that would have
  caught the review #2 mismatch; a direct `_write_hub_charts` call with
  false flags does not (review #2).
- Sign CF ranges cover the new columns (assert via the worksheet's
  conditional-format ranges as existing CF tests do).
- Chart column: with the `_make_backtest_result` fixture's Model tab
  (Possession + Ticker present) every chart anchor on every hub tab is
  column K (index 10); replace the two `== 9` / `{9}` assertions. Add two
  derivation cases: a one-label Model (ASSET / PORTFOLIO shape: Ticker
  only, no Possession) with no provenance spokes anchors at J (index 9);
  and a Model whose `active_*` fields are `None` while a spoke's are set
  still anchors at the reserved column (the column is reserved, not
  conditional).
- `_write_hub_charts` via the existing MagicMock pattern
  (test_excel.py:933, :1729): seven `add_chart` calls on a spoke with a
  benchmark tab, types `line` x4 then `column` x3; titles
  `"<tab> - Annual Returns"`, `"<tab> - Annual Active Return"`,
  `"<tab> - Active Returns"`; chart 1 series order and source sheets equal
  `_hub_chart_series_specs`; chart 1 `values` reference the annual Return
  column (index 2) rows `annual_hdr_row + 1 .. + n_years` of the right
  sheet; chart 2 `values` reference this tab's annual column 6; chart 3
  `values` reference monthly column `6 + label_shift`; chart 3 `points`
  list has `n_periods` entries whose colours match the sign of the
  `bm_period_returns` argument (`>= 0` green, `< 0` red, `None` for NaN)
  and are `None` wherever the `active_period_returns` argument is NaN even
  when the benchmark value there is finite (review #3); the test supplies
  all four cases; legend `bottom` on chart 1, `none` on 2-3.
- `_write_hub_charts` with `has_active_annual=False` and
  `has_active_period=False` (the benchmark tab's inputs) makes five
  `add_chart` calls and never reads `bm_period_returns`.
- Benchmark tab: five `add_chart` calls (four line + Annual Returns), and
  the fifth chart's `insert_chart` row is slot 4 (no gap).
- Read Me test expected text updated.

### Acceptance

- Full suite green; CI gate set clean.
- Real CLI run `tassall ADM --excel-results` from the engine root; the
  Model tab shows seven charts in one column starting at K, the benchmark
  tab five, and the Active Returns bars are coloured.
- Matt's real-Excel look at the three charts (bar colours, bar gap, chart
  column offset) is the final acceptance, per the house convention.

## Constraints

- Presentation does zero computation. The only arithmetic-adjacent step in
  excel.py is reading the sign of a benchmark return to choose a colour,
  the same rule `_write_pct` applies; anything else belongs in Analytics.
- `contracts.py` remains the only home for dataclass fields.
- xenon: max-absolute B, cyclomatic complexity <= 10 per function.
  Current radon scores (review #1): `_write_monthly_data_rows` B(9),
  `_write_annual_section` B(8), `_write_hub_charts` B(8),
  `_write_monthly_section` B(7). `_write_monthly_data_rows` has the least
  headroom; extend it with a data-driven loop or helper, never a nested
  branch. Factor the bar charts beneath `_write_hub_charts`.
- No em-dashes in new prose, comments, or strings (Read Me test asserts it).
- Registry keys, CLI flags, INI fields: untouched.
- `_x_axis_opts` and the chart size constants are shared with the line
  charts; do not alter their values.

## Docs

- `docs/layers/analytics.md`: document the two fields, the shared
  three-way alignment with tracking error, the annual convention
  (difference of annual compound returns over shared periods) and its
  stated divergence from the Annual Returns table in any incomplete shared
  year (shorter-history tab partial years, ragged benchmark tail on the
  model), the `n >= 2` tracking-error equality, the benchmark ticker's
  asset entry carrying `None`, and the other None cases.
- `docs/layers/presentation.md`: hub tab layout paragraph - the two Active
  Return columns (omitted on the benchmark tab), the derived chart column
  (replacing "fixed column J" at line 12 of excel.py's module docstring
  too), the three bar charts, their gating, chart 3's colour rule, and the
  Read Me sentence.
- `src/tassall/contracts.py` field docstrings as above.
- `docs/decisions/2026-09.md`: append `## [YYYY-MM-DD] Active-return series
  on MetricsResult and PV-style bar charts (#321)` recording that Analytics
  owns active-return series (Presentation never subtracts), the annual
  convention, and the derived chart column; add its line to
  `docs/DECISIONS.md`.
- `docs/USAGE.md` only if it describes the hub charts (grep "Drawdown"
  first; no edit if absent).

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/excel.py`
- `tests/analytics/test_analytics.py` (or the existing Tier-2 test module)
- `tests/presentation/test_excel.py`
- `docs/layers/analytics.md`, `docs/layers/presentation.md`
- `docs/decisions/2026-09.md`, `docs/DECISIONS.md`

## Deferred

- Pinning chart series colours by role (declined).
- A native on-chart subtitle for the colour rule (xlsxwriter has none; the
  axis-name workaround was declined). Revisit only if xlsxwriter adds one.
- Any batch-summary or Metrics-tab chart.
