# Presentation Layer — Session Handoff / Kickoff
# TASSALL / 2026-03

---

## Context

The Analytics layer is complete and fully PV-verified. The pipeline now runs
end-to-end through `analytics_layer.compute(result, model)` in the Orchestrator,
producing a 45-field `MetricsResult` where every metric that PV reports has been
independently confirmed to match PV's output for TDM (Jan 1998 – Feb 2026).

The Presentation layer is the final layer in the pipeline. This session focuses
on **Excel output only** — the `presentation/excel.py` module.

Read `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and `docs/AGENTS.md` in full
before writing any code. The decisions marked **FINAL** below are closed.
The decisions marked **OPEN** must be resolved in the kickoff discussion before
any code is written.

---

## Build Status at Start of This Session

| Layer | Status |
|-------|--------|
| Market Data  | ✅ Complete |
| Model Store  | ✅ Complete |
| Indicator    | ✅ Complete |
| Signal       | ✅ Complete |
| Decision     | ✅ Complete (pass-through) |
| Allocation   | ✅ Complete |
| Simulation   | ✅ Complete — PV-verified |
| Analytics    | ✅ Complete — PV-verified, 45-field MetricsResult |
| Presentation | 🔲 Stub only |

---

## What the Presentation Layer Does

The Presentation layer is **"The Display Board"**. It consumes `BacktestResult`
and `MetricsResult` and renders output for human consumption.

**Hard invariants (from ARCHITECTURE.md and DECISIONS.md):**
- **Zero computation.** If something must be calculated to render it, it belongs
  in the Analytics layer. The Presentation layer formats and arranges — nothing more.
- **Never receives `Model`.** All model parameters arrive via `MetricsResult.parameters`
  (a plain `dict` snapshot). The layer never imports or touches `Model`.
- Analytics and Presentation layers never see warmup data — that was truncated in
  the Simulation layer.

This session implements the Excel output format only. CLI and Web UI are out of scope.

---

## Inputs

```python
# What the Presentation layer receives:
result:  BacktestResult    # carries portfolio_value, period_returns,
                           # allocations, price_data, signal_data, decision_data
metrics: MetricsResult     # 45-field dataclass; carries benchmark_metrics: MetricsResult | None
                           # MetricsResult.parameters is a plain dict — no Model object
```

Key fields available for Excel output:

```python
# From BacktestResult:
result.portfolio_value      # pd.Series: date → float, 338 rows for TDM
result.period_returns       # pd.Series: date → float, same index
result.allocations.weights  # pd.DataFrame: date × ticker, period weights
result.allocations.possession  # pd.Series: date → "offensive"|"defensive"
result.allocations.chosen_assets  # pd.DataFrame: date × slot
result.allocations.signal_period  # pd.Series: audit trail

# From MetricsResult (strategy):
metrics.cagr, metrics.sharpe, metrics.sortino, metrics.max_drawdown
metrics.calmar_ratio, metrics.treynor_ratio, metrics.alpha, metrics.beta
metrics.r_squared, metrics.market_correlation
metrics.tracking_error, metrics.information_ratio, metrics.active_return
metrics.gain_loss_ratio
metrics.arithmetic_mean_period, metrics.arithmetic_mean_annual
metrics.geometric_mean_period, metrics.geometric_mean_annual
metrics.annualised_volatility, metrics.volatility_period
metrics.downside_deviation_period
metrics.ulcer_index, metrics.ulcer_performance_index
metrics.max_drawdown_start, metrics.max_drawdown_end, metrics.max_drawdown_duration
metrics.num_periods, metrics.positive_periods, metrics.negative_periods
metrics.win_rate, metrics.average_gain, metrics.average_loss
metrics.best_period_return, metrics.worst_period_return
metrics.best_period_date, metrics.worst_period_date
metrics.best_year_return, metrics.worst_year_return
metrics.best_year, metrics.worst_year
metrics.total_return, metrics.simple_return
metrics.parameters           # dict — model name, tickers, dates, etc.
metrics.benchmark_metrics    # MetricsResult | None — parallel structure

# NOTE: IndicatorData is NOT on BacktestResult yet (deferred per DECISIONS.md).
# The decision to add it lives in "indicator_data omitted from BacktestResult (deferred)"
# in DECISIONS.md. If indicator scores are needed for the Excel output, that deferred
# decision must be resolved first.
```

---

## Decisions — FINAL (do not re-open)

### Entry point is render(), not run() or compute()
`ExcelPresenter.render(result, metrics)` — consistent with the Presentation layer's
role as a pure renderer. It produces a file and returns nothing.

### Zero computation
The Presentation layer never computes a metric. It formats, labels, and arranges
values already in `MetricsResult` and `BacktestResult`. Any field that doesn't
exist yet belongs in the Analytics layer, not here.

### Never receives Model
`MetricsResult.parameters` carries the model snapshot as a plain dict. The
Presentation layer accesses `metrics.parameters["name"]`, etc. — never imports
`Model`.

### Output path from parameters dict
The output file path is derived from `metrics.parameters` (which carries
`output_path` and `timestamp_format` from the original Model). The Presentation
layer never reads from Model directly.

### Benchmark is rendered in parallel
`metrics.benchmark_metrics` is a `MetricsResult | None`. When non-None, the
benchmark appears as a comparison column alongside the strategy in the summary
sheet. The structure mirrors PV's side-by-side layout.

### xlsxwriter is the engine
Already a project dependency (used for debug Excel output in the Orchestrator).
Use `xlsxwriter` exclusively — do not introduce `openpyxl`.

---

## Decisions — OPEN (must be resolved in kickoff discussion)

### 1. Sheet structure

The debug Excel dump (already implemented in the Orchestrator for `--dump-excel`)
is a raw audit tool — one sheet per DataFrame, no formatting, debug-only.

The **Presentation Excel** is the user-facing output — formatted, labelled,
PV-comparable. These are different files with different purposes.

Proposed sheet structure for the Presentation Excel:

| Sheet | Contents |
|-------|----------|
| `Summary` | `MetricsResult` fields formatted as a labelled two-column table (Metric / Value), mirroring PV's "Portfolio Performance" + "Risk and Return Metrics" layout. Strategy and benchmark side-by-side. |
| `Annual Returns` | Year × {strategy return, benchmark return, strategy balance, benchmark balance}. Mirrors PV's annual returns table. |
| `Monthly Returns` | Month-end period returns as a calendar grid (years as rows, months as columns) — the classic heat-map table. Strategy only, or strategy + benchmark? |
| `Portfolio` | Date × {portfolio_value, period_return, possession, chosen_asset_1..N, weights}. The full period-by-period allocation audit trail. |
| `Drawdowns` | Top-N drawdown periods with start, end, depth, duration, recovery date. Mirrors PV's drawdown table. |

Questions:
- Is this the right set of sheets? Any to add, remove, or rename?
- Monthly Returns: strategy only, or strategy + benchmark side by side?
- Should `Trailing Returns` (3M, YTD, 1Y, 3Y, 5Y, 10Y) be a section of `Summary`
  or a separate sheet? These are deferred from Analytics Tier 3 — they would need
  to be added to `MetricsResult` before they can appear here.
- Should the `Portfolio` sheet include indicator scores? This requires resolving the
  deferred `indicator_data on BacktestResult` decision.

### 2. Formatting conventions

Proposed:
- Percentages: `0.00%` (two decimal places — matches PV)
- Currency: `$#,##0.00`
- Ratios/multipliers: `0.00`
- Integers: `0`
- Dates: `YYYY-MM-DD`
- Freeze top row and index column on all sheets
- Header row: bold, light grey background
- Alternating row shading on data tables (light grey / white) for readability

Questions:
- Any formatting preferences that override the above?
- Should the Monthly Returns sheet use conditional formatting (colour gradient) to
  produce a heat map, or just plain numbers? Heat maps require more xlsxwriter work
  but match what most people expect from a "monthly returns" table.

### 3. Drawdown detail

The `Summary` sheet can show `max_drawdown`, `max_drawdown_start`, `max_drawdown_end`,
`max_drawdown_duration` from `MetricsResult`. PV also shows the **top-10 drawdown
periods** in a separate table.

The top-N drawdown list is not currently in `MetricsResult` — computing it would
require a new Analytics helper and new fields. Two options:
**(a) Add top-N drawdown list to MetricsResult** — clean, but expands the Analytics
layer and the contract before the Presentation layer is designed.
**(b) Compute in the Presentation layer** — violates the zero-computation rule.
**(c) Show only the single max drawdown from MetricsResult for now**, defer top-N
to a second Analytics pass.

Recommendation: (c) for the first build. Confirm.

### 4. Entry point wiring in Orchestrator

The Orchestrator currently has `SimulationLayer` and `AnalyticsLayer` fully wired.
The Presentation layer needs to be instantiated and called after Analytics.

Proposed addition to `Orchestrator.__init__`:
```python
from tassall.presentation.excel import ExcelPresenter
self.excel_presenter = ExcelPresenter()
```

Proposed addition to `Orchestrator.run()` after `metrics = self.analytics_layer.compute(...)`:
```python
if generate_excel:
    self.excel_presenter.render(result, metrics, output_dir=output_dir)
```

The existing `--dump-excel` flag produces the raw debug Excel (all raw DataFrames,
no formatting). The new `--generate-excel` flag (or a renamed equivalent) produces
the user-facing formatted Excel. They are separate outputs, separate flags.

Question: Should `--dump-excel` be renamed to `--debug-excel` to make the
distinction clearer? Or keep as-is?

### 5. File naming convention

Proposed: `{model_name}_backtest_{YYYYMMDD}.xlsx`
Example: `TDM_backtest_20260319.xlsx`

Current debug file: `{model_name}_debug_{YYYYMMDDTHHMMSS}.xlsx`

The debug file includes a timestamp to allow multiple runs without collision.
The presentation file could also include a timestamp, or overwrite the prior
output for the same date. PV names its downloads with a date only.

Question: Date only, or date+time for the presentation file?

---

## Files to Create / Modify

```
src/tassall/presentation/excel.py    ← ExcelPresenter class (entry point)
tests/presentation/test_excel.py     ← test suite
src/tassall/presentation/__init__.py ← export ExcelPresenter
src/tassall/orchestrator.py          ← wire ExcelPresenter, add --generate-excel flag
```

The `presentation/__init__.py` stub already exists.

---

## MetricsResult Reference (45 fields)

For quick reference when designing sheet layouts:

```python
# Identity
model_name, parameters

# Core returns
cagr, total_return, simple_return

# Mean return
arithmetic_mean_period, arithmetic_mean_annual

# Risk-adjusted ratios
sharpe, sortino, calmar_ratio, ulcer_performance_index, treynor_ratio

# Volatility / dispersion
annualised_volatility, volatility_period, downside_deviation_period
max_drawdown, gain_loss_ratio

# Drawdown detail
ulcer_index, max_drawdown_start, max_drawdown_end, max_drawdown_duration

# Period statistics
num_periods, positive_periods, negative_periods, win_rate
average_gain, average_loss
best_period_return, worst_period_return, best_period_date, worst_period_date

# Annual statistics
best_year_return, worst_year_return, best_year, worst_year
geometric_mean_period, geometric_mean_annual

# Benchmark-relative
active_return, beta, alpha, r_squared, market_correlation
tracking_error, information_ratio

# Recursive benchmark
benchmark_metrics  # MetricsResult | None
```

---

## Patterns to Follow

Mirror the Analytics layer exactly:

- `ExcelPresenter` class with a single `render(result, metrics, output_dir)` method
- Internal helpers as module-level functions for testability
- DEBUG logging via `logging.getLogger("tassall.presentation")`
- No dataclasses defined in this layer — all imports from `tassall.contracts`
- `presentation/__init__.py` exports `ExcelPresenter`
- Zero computation — every value written to Excel comes directly from `result` or
  `metrics`; no arithmetic, no aggregation, no derived fields

---

## Test Structure

```
tests/presentation/test_excel.py
```

Test classes:
- `TestSummarySheet` — verify correct fields appear, correct formatting codes applied
- `TestAnnualReturns` — verify year count, return values, balance compounding
- `TestMonthlyReturns` — verify grid shape, correct months/years, value placement
- `TestPortfolioSheet` — verify row count matches n_periods, correct column set
- `TestDrawdownSheet` — verify max drawdown row present with correct values
- `TestFileOutput` — verify file is created at expected path, can be opened
- `TestEdgeCases` — single period, no benchmark, zero drawdown

Tests should use the TDM golden constants from `test_analytics.py` where applicable
to ensure the Excel output reflects PV-verified values. Avoid Excel round-trip tests
for numeric values — assert on the data being written, not the rendered cell values.

---

## Verification Target

After implementation, opening the generated `TDM_backtest_*.xlsx` should produce
an output visually comparable to PV's Model_Backtest export, with:
- Matching CAGR, Sharpe, Sortino, Max Drawdown, and all other verified metrics
- Annual returns matching PV's annual returns table
- Monthly returns matching PV's monthly returns table
- Allocation audit trail showing correct possession / asset selections per period

---

## What NOT to Do

- Do not compute anything in the Presentation layer — zero computation
- Do not receive or import `Model` — use `metrics.parameters` dict only
- Do not use `openpyxl` — `xlsxwriter` only
- Do not add sheets or fields that require unimplemented Analytics metrics
- Do not conflate the debug Excel (`--dump-excel`) with the presentation Excel
- Do not name the entry point `run()` or `compute()` — use `render()`
- Do not add the top-N drawdown list without first adding it to MetricsResult
  in the Analytics layer