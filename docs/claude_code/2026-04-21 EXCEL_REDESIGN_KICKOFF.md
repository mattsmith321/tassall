# Excel Presentation Redesign — Session Kickoff
# TASSALL / 2026-04

---

## Context

The Presentation layer (`excel.py`) is being redesigned from a PV-aligned
flat-sheet layout to a hub-and-spoke layout where every major data source
(model, universes, assets) gets its own tab with a consistent structure.

Simultaneously, `excel.py` must be updated to use the new `BacktestResult`
field names from the BacktestResult Unification refactor, and updated to
receive `Model` directly (per the RunContext refactor).

This is a complete rewrite of `excel.py`. The existing file is the starting
point for infrastructure (style factory, CF helpers, table helper) but all
sheet writers and data builders are replaced.

All decisions below are **FINAL**.

---

## Current State of excel.py

The existing file has:
- Stale field references: `result.benchmark_value`, `result.drawdown_series`,
  `result.benchmark_drawdown_series`, `result.annual_asset_returns`
- Stale `metrics.parameters` references
- Old `render()` signature — missing `model: Model`
- PV-aligned sheet structure: Summary, Metrics, Annual Returns, Monthly Returns,
  Drawdowns, Portfolio

**Infrastructure to keep:**
- `_make_styles(wb)` — style factory (keep, may extend)
- `_apply_sign_cf()` — CF helper (keep)
- `_apply_3color_scale()` — CF helper (keep)
- `_add_table()` — named table helper (keep)
- `_write_pct()` — per-cell signed pct writer (keep)
- `build_monthly_returns_grid()` — pure function, no field changes needed (keep)
- `build_metrics_table()` — keep, no field changes needed

**Everything else is replaced.**

---

## Decisions — ALL FINAL

### Sheet structure and tab order

```
Model | Parameters | Metrics | Possession | Offensive | Defensive | [asset tabs]
```

Asset tabs are one tab per ticker in `asset_metrics` keys, sorted. The sort
order matches the `asset_tickers` sort from SimulationLayer (sorted de-duped
union of all ticker categories).

### Hub layout — applies to: Model, Offensive, Defensive, Asset tabs

Each hub tab has three zones:

```
┌─────────────────────────────────────────────────────────┐
│ [A1] Performance Summary table (strategy vs benchmark)  │
│      ~4 rows × 13 columns                               │
├──────────────────────────┬──────────────────────────────┤
│ Annual Returns table     │  Charts (stacked vertically) │
│ (date-indexed rows,      │  - Cumulative Return chart   │
│  ~30 rows for TDM)       │  - Portfolio Value chart     │
│                          │  - Drawdown chart            │
├──────────────────────────│  (each chart ~22 rows tall)  │
│ Monthly Returns table    │                              │
│ (year × month grid,      │                              │
│  ~30 rows for TDM)       │                              │
└──────────────────────────┴──────────────────────────────┘
```

**Exact positioning rules:**
- Performance Summary table: row 0, col 0
- Annual Returns table: starts immediately below the Summary table
  (row = summary_header_row + n_summary_rows + 2, col 0)
- Monthly Returns table: starts immediately below the Annual Returns table
  (row = annual_end_row + 2, col 0)
- Charts: start at row 0, col = (width of Annual table + 2)
  Each chart is placed at `(chart_index * CHART_ROW_HEIGHT, chart_start_col)`
  where `CHART_ROW_HEIGHT = 22` (approximate rows at default height)
- Charts use `x_scale=2, y_scale=1.5` — consistent across all hub tabs

**Chart data sources for hub tabs:**
- Charts reference the tab's own table data (Annual Returns table columns)
  for the strategy series
- Benchmark series references the benchmark asset tab by sheet name and column
  This creates a live cross-sheet Excel reference — correct xlsxwriter behaviour

### Annual Returns table columns (hub tabs)

```
Year | Return | Cumulative Return | Portfolio Value | Drawdown
```

- `Return` = annual compound return (from `annual_returns_df[key]`)
- `Cumulative Return` = running arithmetic sum of period returns, sampled at
  year-end. Source: `period_returns_df[key]` resampled to YE then summed
  cumulatively. Label is "Cumulative Return"; field is `simple_return`-equivalent.
- `Portfolio Value` = year-end compounded value (from `portfolio_values_df[key]`)
- `Drawdown` = drawdown at year-end (from `drawdown_df[key]` resampled to YE last)

Sign-based green/red CF on Return, Cumulative Return, and Drawdown columns.
Currency format on Portfolio Value.

### Monthly Returns table (hub tabs)

Standard Year × Month grid (Jan–Dec + Total), same as current implementation.
Uses `period_returns_df[key]` as input. 3-colour scale + sign CF.

### Performance Summary table (hub tabs)

Two-row table: strategy row + benchmark row. Same 13 columns on every tab:

```
Name | Start Date | End Date | Initial Balance | Final Balance |
CAGR | Std Dev | Best Year | Worst Year | Max Drawdown |
Sharpe | Sortino | Market Correlation
```

- Strategy row: sourced from the tab's own `MetricsResult`
- Benchmark row: always sourced from `metrics.benchmark_metrics`
- Start/End Date and Initial Balance come from `model` directly
- "Name" column: `metrics.model_name` for strategy, `metrics.benchmark_metrics.model_name` for benchmark

### Charts per hub tab

Three charts per tab in this order:
1. **Return** — annual return bar chart (or line) from Annual Returns table `Return` column
2. **Portfolio Value** — line chart from Annual Returns table `Portfolio Value` column
3. **Drawdown** — line chart from Annual Returns table `Drawdown` column

Each chart has two series: the tab's own data + benchmark series from benchmark tab.
Chart type for Return: `column` (bar). Chart type for Portfolio Value and Drawdown: `line`.

### Model tab specifics

The Model tab is a hub tab using:
- `metrics` (the strategy MetricsResult) for Performance Summary strategy row
- `result.period_returns_df[COL_KEY_MODEL]` for period returns
- `result.portfolio_values_df[COL_KEY_MODEL]` for portfolio values
- `result.drawdown_df[COL_KEY_MODEL]` for drawdown
- `result.annual_returns_df[COL_KEY_MODEL]` for annual returns

### Offensive / Defensive tab specifics

Universe hub tabs use:
- `metrics.universe_metrics[COL_KEY_OFFENSIVE]` / `[COL_KEY_DEFENSIVE]` for MetricsResult
- `result.period_returns_df[COL_KEY_OFFENSIVE]` etc. for series data

### Asset tab specifics

Asset hub tabs use:
- `metrics.asset_metrics[ticker]` for MetricsResult
- `result.period_returns_df[ticker]` etc. for series data
- Tab name = ticker string (e.g. "VFINX", "CASH")

### Parameters tab

Plain key-value table, no charts. Sections (each rendered as a bold section
header row followed by data rows):

1. **Model Identity** — name, description, strategy, link (if non-None)
2. **Simulation** — start_date, end_date, start_balance, trading_frequency
3. **Universe Compositions** — possession tickers, offensive tickers, defensive tickers
   (each as a comma-separated string if multiple)
4. **LBP Settings** — lbp_lengths, lbp_units, lbp_weights, lbp_weighting;
   then per-universe overrides if non-None
5. **Decision Parameters** — num_assets, asset_drawdown_threshold
6. **Reference Tickers** — benchmark_ticker (source:ticker format), risk_free_ticker

Format: two-column table (Parameter | Value). No Excel named table — plain
formatted cells with alternating row shading.

### Metrics tab

Full metrics table, unchanged from current `build_metrics_table()` output.
Four sections: Portfolio Performance, Risk and Return Metrics, Drawdown Detail,
Period Statistics, Annual Statistics. No charts.

### Possession tab

**Stub only.** Write a single worksheet named "Possession" with a placeholder
message: "Possession detail — coming soon." No tables, no charts.

### render() signature

```python
def render(
    self,
    result: BacktestResult,
    metrics: MetricsResult,
    model: Model,
    output_dir: Path | str = Path("outputs"),
) -> None:
```

### Output filename

```python
run_id = metrics.run_context.run_id
filename = f"{run_id}.xlsx" if run_id else f"{metrics.model_name}_Results.xlsx"
```

### Benchmark tab

The benchmark ticker gets a hub tab like any other asset. It appears in
`metrics.asset_metrics` and `result.period_returns_df` under its ticker key.
Its tab name is the bare ticker string (e.g. "VFINX").

Charts on other tabs reference this tab by name for the benchmark series.
This is why the benchmark tab must be written **before** other hub tabs —
xlsxwriter requires the referenced sheet to exist before chart series reference it.

---

## New Sheet Write Order in render()

```python
# 1. Benchmark asset tab first (chart cross-references require it)
bm_ticker = model.benchmark_ticker.ticker
write_asset_sheet(wb, bm_ticker, result, metrics, model, styles)

# 2. Model tab
write_hub_sheet(wb, "Model", COL_KEY_MODEL, metrics, result, model, styles)

# 3. Parameters tab
write_parameters_sheet(wb, model, metrics, styles)

# 4. Metrics tab
write_metrics_sheet(wb, metrics, model, styles)

# 5. Possession tab (stub)
write_possession_sheet(wb, styles)

# 6. Offensive tab
write_hub_sheet(wb, "Offensive", COL_KEY_OFFENSIVE,
                metrics.universe_metrics.get(COL_KEY_OFFENSIVE),
                result, model, styles)

# 7. Defensive tab
write_hub_sheet(wb, "Defensive", COL_KEY_DEFENSIVE,
                metrics.universe_metrics.get(COL_KEY_DEFENSIVE),
                result, model, styles)

# 8. Remaining asset tabs (all except benchmark, already written)
for ticker in sorted(metrics.asset_metrics or {}):
    if ticker != bm_ticker:
        write_asset_sheet(wb, ticker, result, metrics, model, styles)
```

**Tab order in the workbook** will be the write order above. To get the desired
visible tab order (`Model | Parameters | Metrics | Possession | Offensive |
Defensive | [assets]`), xlsxwriter writes tabs in the order sheets are added.
The benchmark asset tab written first will appear last in the tab bar — which
is actually fine since assets sort after Defensive. If exact tab ordering
matters, use `wb.worksheets_objs` reordering or write in exact display order.

**Revised write order for correct tab display:**
```python
write_hub_sheet(wb, "Model", ...)        # tab 1
write_parameters_sheet(wb, ...)          # tab 2
write_metrics_sheet(wb, ...)             # tab 3
write_possession_sheet(wb, ...)          # tab 4
write_hub_sheet(wb, "Offensive", ...)    # tab 5
write_hub_sheet(wb, "Defensive", ...)    # tab 6
# Asset tabs in sorted order (benchmark tab is just another asset tab)
for ticker in sorted(metrics.asset_metrics or {}):
    write_asset_sheet(wb, ticker, ...)   # tabs 7+
```

Charts referencing the benchmark tab by name will work as long as xlsxwriter
resolves cross-sheet references at `wb.close()` time — which it does. The
referenced sheet does not need to be written first.

---

## Core Architecture: write_hub_sheet()

The key insight is a single reusable function for all hub tabs:

```python
def write_hub_sheet(
    wb,
    sheet_name: str,
    col_key: str,                    # COL_KEY_MODEL, COL_KEY_OFFENSIVE, ticker, etc.
    tab_metrics: MetricsResult,      # the MetricsResult for this tab
    result: BacktestResult,
    model: Model,
    styles: dict,
) -> None:
```

Internally it calls:
1. `_write_summary_section(ws, tab_metrics, model, styles)` → returns next_row
2. `_write_annual_section(ws, col_key, result, model, start_row, styles)` → returns next_row, table_width
3. `_write_monthly_section(ws, col_key, result, start_row, styles)`
4. `_write_hub_charts(wb, ws, sheet_name, col_key, result, model, start_row=0, col_offset=table_width+2, styles)`

`write_asset_sheet(wb, ticker, ...)` is just `write_hub_sheet()` with
`col_key=ticker` and `tab_metrics=metrics.asset_metrics[ticker]`.

---

## Data Builder Functions

### Keep (no changes needed)
- `build_monthly_returns_grid(period_returns, label)` — unchanged
- `build_metrics_table(metrics, model)` — already updated in prior session

### Replace / New

**`build_annual_hub_table(col_key, result, model) -> pd.DataFrame`**

Columns: Year, Return, Cumulative Return, Portfolio Value, Drawdown

```python
# Return
annual_ret = result.annual_returns_df[col_key]  # already year-indexed

# Cumulative Return = running sum of period returns, sampled at year-end
period_ret = result.period_returns_df[col_key]
cumulative = period_ret.cumsum().resample("YE").last()
cumulative.index = cumulative.index.year

# Portfolio Value
port_val = result.portfolio_values_df[col_key].resample("YE").last()
port_val.index = port_val.index.year

# Drawdown at year-end
dd = result.drawdown_df[col_key].resample("YE").last()
dd.index = dd.index.year
```

**`build_summary_row(tab_metrics, model) -> dict`**

Single row dict for the Performance Summary table. Called twice (strategy +
benchmark). Benchmark always uses `metrics.benchmark_metrics`.

**`build_parameters_table(model) -> list[tuple[str, str, bool]]`**

Returns list of `(section_or_key, value, is_section_header)` tuples.
Section headers have `is_section_header=True` and get bold formatting.

---

## Field Reference Changes (old → new)

| Old reference | New reference |
|---|---|
| `result.benchmark_value` | `result.portfolio_values_df[bm_ticker]` |
| `result.drawdown_series` | `result.drawdown_df[COL_KEY_MODEL]` |
| `result.benchmark_drawdown_series` | `result.drawdown_df[bm_ticker]` |
| `result.annual_asset_returns` | `result.annual_returns_df` (all columns) |
| `metrics.parameters.get("run_id")` | `metrics.run_context.run_id` |
| `metrics.parameters.get("start_balance")` | `model.start_balance` |
| `metrics.parameters.get("start_date")` | `model.start_date` |
| `metrics.parameters.get("end_date")` | `model.end_date` |
| `render(result, metrics, output_dir)` | `render(result, metrics, model, output_dir)` |

---

## Files to Create / Modify

```
src/tassall/presentation/excel.py     ← Full rewrite (primary deliverable)
tests/presentation/test_excel.py      ← Update helpers + add hub layout tests
src/tassall/orchestrator.py           ← Add model= to render() call
```

---

## Test Structure

### Keep
- `TestBuildMetricsTable` — no changes needed
- `TestBuildMonthlyReturnsGrid` — no changes needed
- `TestOutputPath` — update to use `run_context.run_id`

### Replace / New

**`TestBuildAnnualHubTable`**
- `test_has_required_columns` — Year, Return, Cumulative Return, Portfolio Value, Drawdown
- `test_year_index_is_integer`
- `test_return_column_matches_annual_returns_df`
- `test_portfolio_value_positive`
- `test_drawdown_non_positive`

**`TestBuildSummaryRow`**
- `test_strategy_row_uses_tab_metrics`
- `test_benchmark_row_uses_benchmark_metrics`
- `test_dates_from_model`
- `test_balance_from_model`

**`TestBuildParametersTable`**
- `test_has_model_identity_section`
- `test_has_simulation_section`
- `test_has_universe_section`
- `test_ticker_format_source_prefix`

**`TestHubSheetIntegration`**
- `test_model_tab_written`
- `test_offensive_tab_written`
- `test_defensive_tab_written`
- `test_asset_tabs_written_for_each_ticker`
- `test_parameters_tab_written`
- `test_metrics_tab_written`
- `test_possession_tab_is_stub`

**`TestExcelFileOutput`** (update existing)
- Update `_make_backtest_result()` to use `period_returns_df`, `portfolio_values_df`,
  `drawdown_df`, `annual_returns_df` instead of old fields
- Update `_make_metrics()` to include `universe_metrics` and `asset_metrics`
- Update all `render()` calls to pass `model=_make_model()`

---

## What NOT to Do

- Do not compute anything in the Presentation layer — zero computation.
  `build_annual_hub_table()` reads from pre-computed DataFrames on
  `BacktestResult`; it does not call `resample().prod()` on raw prices.
  Exception: `cumulative_return = period_ret.cumsum().resample("YE").last()`
  is a pure formatting operation on an already-computed series, acceptable here.
- Do not import or use openpyxl — xlsxwriter only.
- Do not use `metrics.parameters` — it no longer exists.
- Do not hardcode `start_balance = 10_000.0` — always use `model.start_balance`.
- Do not skip the benchmark column on any tab — benchmark appears on all hub tabs.
- Do not add the Possession tab content — stub only.
- Do not write asset tabs before the Metrics/Parameters/Possession tabs — maintain
  the tab order specified above.
- Do not define dataclasses in this module — all imports from tassall.contracts.

---

## Integration Test

After implementation, run:
    tassall models TDM
    tassall models TDM --generate-excel

Open the generated Excel and verify:
- Tab order: Model, Parameters, Metrics, Possession, Offensive, Defensive, [assets]
- Model tab: Performance Summary at top, Annual + Monthly tables at left,
  3 charts at right
- Offensive and Defensive tabs: same layout as Model
- Asset tabs: one per ticker (VFINX, VGTSX, VBMFX, CASH, etc.)
- Parameters tab: grouped key-value table, no charts
- Metrics tab: full metrics table, Strategy + Benchmark columns
- Possession tab: placeholder message only
