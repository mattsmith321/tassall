# BacktestResult Unification — Session Kickoff
# TASSALL / 2026-04

---

## Context

This session unifies the derived data fields on `BacktestResult` and extends
`AnalyticsLayer` to compute per-universe and per-asset `MetricsResult` objects.
It is a prerequisite for the Presentation layer redesign (hub layout tabs for
Model, Offensive, Defensive, and individual Assets).

All decisions below are **FINAL** — resolved in design discussion before this
document was written. Do not re-open them.

---

## Decisions — ALL FINAL

### 1. Unified DataFrame fields replace individual named Series

**Rejected pattern (current):**
```python
benchmark_value:             pd.Series | None
drawdown_series:             pd.Series | None
benchmark_drawdown_series:   pd.Series | None
annual_asset_returns:        pd.DataFrame | None
```

**Adopted pattern (new):**
```python
period_returns_df:   pd.DataFrame | None   # date × key
portfolio_values_df: pd.DataFrame | None   # date × key
drawdown_df:         pd.DataFrame | None   # date × key
annual_returns_df:   pd.DataFrame | None   # year × key
```

Column keys are: `COL_KEY_MODEL`, `COL_KEY_OFFENSIVE`, `COL_KEY_DEFENSIVE`,
benchmark ticker string, and per-asset ticker strings. Lookup by key matches
the existing `price_data.prices` pattern.

### 2. Column key constants defined in contracts.py

```python
COL_KEY_MODEL     = "model"
COL_KEY_OFFENSIVE = "offensive"
COL_KEY_DEFENSIVE = "defensive"
```

Benchmark key is always `model.benchmark_ticker.ticker` — dynamic, no constant.
Asset keys are bare ticker strings (e.g. `"VFINX"`, `"CASH"`).

### 3. portfolio_value and period_returns remain as named Series

These are load-bearing fields touched by every layer. They are the weighted
composite strategy output and cannot live in the ticker-keyed DataFrames.
The asymmetry is intentional.

### 4. Asset tickers = full union of all model ticker categories

```python
asset_tickers = sorted(set(
    [model.risk_free_ticker.ticker]
    + [tc.ticker for tc in model.possession_tickers]
    + [tc.ticker for tc in model.offensive_tickers]
    + [tc.ticker for tc in model.defensive_tickers]
    + [model.benchmark_ticker.ticker]
))
```

De-duped and sorted. All five categories included. Benchmark appears once even
if it also appears in offensive/defensive lists.

### 5. Universe returns = always-invested hypothetical (Option A)

`COL_KEY_OFFENSIVE` column = return of the chosen offensive asset (`final_asset_1`)
each period, regardless of whether the portfolio was in the offensive stance.
`COL_KEY_DEFENSIVE` column = same for the chosen defensive asset.
This is a "what if you always ran these picks" series — a complete, gap-free
hypothetical portfolio.

Possession universe is excluded — it is a signal source, not a tradeable universe.

### 6. Multi-asset: slot 1 only for universe returns

When `num_assets > 1`, `final_asset_1` is used for the universe hypothetical.
Equal-weighting of top-N slots is deferred.

### 7. NaN periods in universe return series stay as NaN

When `final_asset_1` is NaN for a period (data gap or edge case), the value
remains NaN. Do not fill with 0.0 — surface gaps for diagnosis.

### 8. Individual asset returns = raw buy-and-hold for full duration

Each asset column in `period_returns_df` is the raw period return of that ticker
for every period in the backtest window — not just periods when the portfolio
held it. This is the hypothetical "what if I just held this asset the whole time."

### 9. Per-universe and per-asset MetricsResult computed in AnalyticsLayer

Zero-computation rule in Presentation layer is maintained. Analytics computes
a full `MetricsResult` for each universe and each asset by re-applying the
existing `_compute_metrics()` to the corresponding return series.

Fields added to `MetricsResult`:
```python
universe_metrics: dict[str, MetricsResult] | None = None
asset_metrics:    dict[str, MetricsResult] | None = None
```

Keys match the DataFrame column keys. `benchmark_metrics` remains a separate
named field (already established contract).

### 10. benchmark_value computed in SimulationLayer, not AnalyticsLayer

`portfolio_values_df[bm_ticker]` is computed in `SimulationLayer.run()` using
`price_data` already in hand, following the same resample + pct_change + cumprod
pattern used for the model portfolio. `AnalyticsLayer._compute_benchmark_value()`
is deleted — Analytics reads from `result.portfolio_values_df[bm_ticker]` instead.

This is a layer responsibility shift: Simulation owns all value/return series
computation; Analytics owns all metrics computation.

### 11. drawdown_df computed in SimulationLayer

All drawdown series (model, benchmark, each asset, each universe) are computed
in `SimulationLayer.run()` from the corresponding `portfolio_values_df` columns
using `_compute_drawdown_series()`. Analytics still uses `_compute_drawdown_series()`
internally for metrics (max_drawdown, ulcer_index etc.) but does not write to
`BacktestResult`.

### 12. Cumulative Return = arithmetic sum of period returns (UI label)

The `simple_return` field on `MetricsResult` is displayed as "Cumulative Return"
in all Presentation layer output. The field name in code stays `simple_return`
for consistency with existing analytics code.

---

## New BacktestResult (contracts.py)

```python
# ---------------------------------------------------------------------------
# BacktestResult column key constants
# ---------------------------------------------------------------------------
COL_KEY_MODEL     = "model"
COL_KEY_OFFENSIVE = "offensive"
COL_KEY_DEFENSIVE = "defensive"


@dataclass
class BacktestResult:
    # Strategy — named fields, load-bearing, touched by every layer
    portfolio_value:      pd.Series           # date → float, model compounded value
    period_returns:       pd.Series           # date → float, model period returns

    # Carried-forward layer outputs (unchanged)
    allocations:          AllocationSeries
    price_data:           PriceData
    signal_data:          SignalData
    decision_data:        DecisionData

    # Unified derived DataFrames (all default None — populated by SimulationLayer)
    # Column keys: COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE,
    #              bm_ticker string, per-asset ticker strings
    period_returns_df:    pd.DataFrame | None = None
    portfolio_values_df:  pd.DataFrame | None = None
    drawdown_df:          pd.DataFrame | None = None
    annual_returns_df:    pd.DataFrame | None = None
```

**Fields removed vs current:**
- `benchmark_value` → `portfolio_values_df[bm_ticker]`
- `drawdown_series` (Series) → `drawdown_df[COL_KEY_MODEL]`
- `benchmark_drawdown_series` → `drawdown_df[bm_ticker]`
- `annual_asset_returns` → `annual_returns_df[ticker]` for each ticker

---

## New MetricsResult additions (contracts.py)

Add two optional fields at the end of `MetricsResult`, before `benchmark_metrics`:

```python
    # Per-universe and per-asset MetricsResult (computed by AnalyticsLayer)
    # Keys match BacktestResult DataFrame column keys.
    # benchmark_metrics remains a separate named field (established contract).
    universe_metrics:     dict[str, MetricsResult] | None = None
    asset_metrics:        dict[str, MetricsResult] | None = None

    # Recursive benchmark (unchanged)
    benchmark_metrics:    MetricsResult | None = None
```

---

## SimulationLayer changes (simulation.py)

### New helpers to add

**`_compute_all_period_returns(period_prices, weights_index, decisions, model)`**
→ `pd.DataFrame`

Builds the full `period_returns_df` with all column keys:
- `COL_KEY_MODEL`: carried from existing `period_returns` Series
- `COL_KEY_OFFENSIVE`: `final_asset_1` from `decisions.final_assets` for offensive,
  looked up per-period in `period_prices.pct_change()`. NaN stays NaN.
- `COL_KEY_DEFENSIVE`: same for defensive
- `bm_ticker`: raw period return of `model.benchmark_ticker.ticker`
- Each `asset_tickers` ticker: raw period return

**`_compute_all_portfolio_values(period_returns_df, start_balance)`**
→ `pd.DataFrame`

For each column in `period_returns_df`, compound from `start_balance` using
`(1 + col).cumprod() * start_balance`. NaN in a column propagates through
cumprod — acceptable, surfaces gaps.

**`_compute_all_drawdowns(portfolio_values_df)`**
→ `pd.DataFrame`

Apply `_compute_drawdown_series()` to each column of `portfolio_values_df`.
Returns DataFrame with same columns.

**`_compute_all_annual_returns(period_returns_df)`**
→ `pd.DataFrame`

`(1 + period_returns_df).resample("YE").prod() - 1`, index converted to
integer years.

**`_resolve_asset_tickers(model)`**
→ `list[str]`

Returns the de-duped sorted union of all model ticker categories (Decision 4).

**`_compute_universe_period_returns(decisions, asset_returns_df)`**
→ `dict[str, pd.Series]`

For offensive and defensive: iterate `decisions.final_assets["final_asset_1"]`,
look up that ticker's return from `asset_returns_df` for each period. Returns
`{COL_KEY_OFFENSIVE: pd.Series, COL_KEY_DEFENSIVE: pd.Series}`.

### Updated `run()` method

After steps 1–5 (existing), add:

```python
# Step 6 — Build unified derived DataFrames
asset_tickers  = _resolve_asset_tickers(model)
period_ret_df  = _compute_all_period_returns(
    period_prices, live_weights.index, decisions, model, asset_tickers)
portfolio_vals = _compute_all_portfolio_values(period_ret_df, model.start_balance)
drawdown_df    = _compute_all_drawdowns(portfolio_vals)
annual_ret_df  = _compute_all_annual_returns(period_ret_df)

result = BacktestResult(
    portfolio_value=portfolio_value,
    period_returns=period_returns,
    allocations=allocation,
    price_data=prices,
    signal_data=signals,
    decision_data=decisions,
    period_returns_df=period_ret_df,
    portfolio_values_df=portfolio_vals,
    drawdown_df=drawdown_df,
    annual_returns_df=annual_ret_df,
)
```

---

## AnalyticsLayer changes (analytics.py)

### Deletions
- `_compute_benchmark_value()` — deleted entirely. Benchmark value is now in
  `result.portfolio_values_df[bm_ticker]`.

### Updated `compute()`

Replace the `bm_portfolio_value = _compute_benchmark_value(...)` block with:

```python
bm_ticker = model.benchmark_ticker.ticker
bm_portfolio_value = result.portfolio_values_df[bm_ticker]
bm_period_returns  = result.period_returns_df[bm_ticker]
```

After computing strategy and benchmark `MetricsResult`, add:

```python
# Per-universe MetricsResult
universe_metrics = _compute_universe_metrics(
    result, rf_returns, bm_period_returns, ppy, model.start_balance, run_context)

# Per-asset MetricsResult
asset_metrics = _compute_asset_metrics(
    result, rf_returns, bm_period_returns, ppy, model.start_balance, run_context)

metrics.universe_metrics = universe_metrics
metrics.asset_metrics    = asset_metrics
```

### New helpers

**`_compute_universe_metrics(result, rf_returns, bm_returns, ppy, start_balance, run_context)`**
→ `dict[str, MetricsResult]`

For each of `COL_KEY_OFFENSIVE`, `COL_KEY_DEFENSIVE` — if the column exists in
`result.period_returns_df`, call `_compute_metrics()` with that Series.
Uses `result.portfolio_values_df[key]` for the portfolio value input.

**`_compute_asset_metrics(result, rf_returns, bm_returns, ppy, start_balance, run_context)`**
→ `dict[str, MetricsResult]`

For each ticker column in `result.period_returns_df` (excluding `COL_KEY_MODEL`,
`COL_KEY_OFFENSIVE`, `COL_KEY_DEFENSIVE`): call `_compute_metrics()`.
Uses `result.portfolio_values_df[ticker]` for portfolio value.

---

## Files to Create / Modify

```
src/tassall/contracts.py          ← Add constants, update BacktestResult,
                                    add universe_metrics/asset_metrics to MetricsResult
src/tassall/simulation/simulation.py  ← Add 6 new helpers, update run()
src/tassall/analytics/analytics.py   ← Delete _compute_benchmark_value,
                                        update compute(), add 2 new helpers
src/tassall/presentation/excel.py    ← Update all result.benchmark_value,
                                        result.drawdown_series,
                                        result.benchmark_drawdown_series,
                                        result.annual_asset_returns references
tests/simulation/test_simulation.py  ← Delete TestDerivedFieldsIntegration,
                                        add TestUnifiedDataFrames
tests/analytics/test_analytics.py    ← Delete _compute_benchmark_value tests,
                                        add TestUniverseMetrics, TestAssetMetrics
tests/presentation/test_excel.py     ← Update _make_backtest_result() helper
                                        and all field references
```

---

## Test Classes to Delete

| File | Class/test | Reason |
|------|-----------|--------|
| `test_simulation.py` | `TestDerivedFieldsIntegration` | Tests fields being removed |
| `test_analytics.py` | `test_benchmark_value_anchored_at_start_balance` | `_compute_benchmark_value` deleted |
| `test_analytics.py` | `test_benchmark_ticker_missing_raises` | `_compute_benchmark_value` deleted |
| `test_excel.py` | `_make_drawdown_series` helper | Replaced by `drawdown_df` column |

---

## Test Classes to Add

### `test_simulation.py` — `TestUnifiedDataFrames`

- `test_period_returns_df_has_model_column`
- `test_period_returns_df_has_offensive_column`
- `test_period_returns_df_has_defensive_column`
- `test_period_returns_df_has_benchmark_column`
- `test_period_returns_df_has_asset_columns`
- `test_model_column_matches_period_returns_series`
- `test_portfolio_values_df_model_matches_portfolio_value`
- `test_drawdown_df_model_all_non_positive`
- `test_annual_returns_df_integer_index`
- `test_universe_nan_stays_nan` (Decision 7)
- `test_asset_tickers_deduped_sorted`

### `test_analytics.py` — `TestUniverseMetrics`

- `test_universe_metrics_keys_present`
- `test_offensive_metrics_is_metrics_result`
- `test_defensive_metrics_is_metrics_result`
- `test_universe_metrics_no_nested_benchmark`

### `test_analytics.py` — `TestAssetMetrics`

- `test_asset_metrics_keys_are_tickers`
- `test_asset_metrics_values_are_metrics_result`
- `test_asset_metrics_no_nested_benchmark`
- `test_benchmark_ticker_has_asset_metrics_entry`

---

## What NOT to Do

- Do not compute drawdowns or portfolio values in AnalyticsLayer —
  Simulation owns all series computation
- Do not fill NaN universe returns with 0.0 — leave as NaN (Decision 7)
- Do not add a "possession" column to universe DataFrames — possession is a
  signal source, not a tradeable universe (Decision 5)
- Do not add a separate "benchmark" key — the benchmark is identified by
  `model.benchmark_ticker.ticker` (established pattern)
- Do not define dataclasses in simulation.py or analytics.py —
  all imports from tassall.contracts
- Do not use equal-weighting for multi-asset universe returns —
  slot 1 only (Decision 6)
- Do not reorder `benchmark_metrics` on MetricsResult — it must remain
  the last field (default None) for dataclass field ordering rules