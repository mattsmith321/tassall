# Analytics Layer — Session Handoff / Kickoff
# TASSALL / 2026-03

---

## Context

The Simulation layer is complete and PV-verified (all tests passing, TDM
portfolio values and period returns match PortfolioVisualizer baseline exactly).
The pipeline now runs end-to-end through `simulation_layer.run()` in the
Orchestrator, producing `BacktestResult`.

The Analytics layer is the next layer to implement.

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
| Analytics    | 🔲 Stub only |
| Presentation | 🔲 Stub only |

---

## What the Analytics Layer Does

The Analytics layer is **"The Scoreboard"**. It consumes `BacktestResult` and
`Model`, computes summary performance metrics for both the model portfolio and
an optional benchmark, and produces `MetricsResult`.

The Analytics layer answers: "How did the portfolio perform?"

It has zero side effects. It reads `BacktestResult.portfolio_value` and
`BacktestResult.period_returns`, computes metrics, and returns a clean dataclass.
No I/O, no mutation of upstream contracts.

---

## Inputs and Outputs

**Consumes:** `BacktestResult`, `Model`
**Produces:** `MetricsResult`
```python
# BacktestResult fields relevant to this layer:
result.portfolio_value   # pd.Series: date → float, live period only (no warmup)
result.period_returns    # pd.Series: date → float, same index
result.price_data        # PriceData: needed for benchmark price series

# Model fields relevant to this layer:
model.start_date         # date
model.end_date           # date
model.start_balance      # float
model.benchmark_ticker   # TickerConfig — for benchmark MetricsResult
model.risk_free_ticker   # TickerConfig — for Sharpe/Sortino rf rate
model.trading_frequency  # str — needed to annualise correctly

# MetricsResult contract (from contracts.py):
@dataclass
class MetricsResult:
    model_name:        str
    parameters:        dict            # snapshot of Model for Presentation
    cagr:              float
    sharpe:            float
    sortino:           float
    max_drawdown:      float
    benchmark_metrics: MetricsResult | None   # parallel computation
```

---

## Decisions — FINAL (do not re-open)

### Analytics layer entry point is compute(), not run()
`AnalyticsLayer.compute(result, model)` — mirrors IndicatorLayer, SignalLayer,
DecisionLayer, AllocationLayer. `run()` is reserved for SimulationLayer (which
produces a result, not a transformation). Analytics transforms BacktestResult
into MetricsResult — `compute()` is the correct name.

### Presentation layer does zero computation
All metrics belong here. If something needs to be calculated to render it, it
belongs in the Analytics layer. The Presentation layer receives `MetricsResult`
and renders it directly with no further arithmetic.

### Model is not passed to the Presentation layer
`MetricsResult.parameters` carries a plain `dict` snapshot of the relevant Model
fields. The Presentation layer never receives a `Model` object.

---

## Decisions — OPEN (must be resolved in kickoff discussion)

### 1. Metric definitions

The four contracted metrics are CAGR, Sharpe, Sortino, and Max Drawdown.
Definitions must be locked before implementation to ensure PV-comparable output.

**(a) CAGR**
Standard: `(end_value / start_value) ^ (1 / years) - 1`
where `years = (end_date - start_date).days / 365.25`.
Use `portfolio_value.iloc[-1]` as end_value and `model.start_balance` as
start_value. Confirm.

**(b) Sharpe Ratio**
Standard: `(mean(period_returns) - rf_rate) / std(period_returns)` × sqrt(periods_per_year)
Questions:
- What is `rf_rate` per period? Options: (i) use the risk_free_ticker price series
  from `PriceData` to compute actual period returns for the rf asset, or (ii) use
  a fixed annualised rate (e.g. from Model) divided by periods_per_year.
  Option (i) is more accurate and already available in `result.price_data`.
- Use population std (`ddof=0`) or sample std (`ddof=1`)?
  PV uses `ddof=1` (sample). Recommend matching PV. Confirm.
- Annualisation factor: `sqrt(12)` for monthly, `sqrt(52)` for weekly.
  Derived from `trading_frequency`. Confirm.

**(c) Sortino Ratio**
Same as Sharpe but denominator uses downside deviation only:
`std` of `period_returns` where `period_returns < rf_rate_per_period`.
Same rf_rate and annualisation questions as Sharpe apply.

**(d) Max Drawdown**
Standard: maximum peak-to-trough decline in `portfolio_value`.
`(trough - peak) / peak` where peak is the running maximum.
Result is a negative float (e.g. `-0.35` = 35% drawdown). Confirm sign convention.

### 2. Risk-free rate source for Sharpe/Sortino

Two options:
**(a) Compute rf period returns from `result.price_data.prices[rf_ticker]`**
Most accurate. The rf asset's actual price series is already in PriceData (fetched
by MarketData alongside the strategy tickers). Resample to `trading_frequency` and
compute `pct_change(1)`, same as the Simulation layer did for strategy assets.

**(b) Use a fixed annualised rf rate from Model**
Simpler but requires a new `Model` field and a fixed rate is less accurate over
long backtests with changing interest rates.

Recommendation: (a), consistent with how the Simulation layer accesses price data.
The rf ticker is already fetched and available. Confirm.

### 3. Benchmark computation

`MetricsResult.benchmark_metrics` is a recursive `MetricsResult | None`.
The benchmark is `model.benchmark_ticker` (default: VFINX).

The benchmark `portfolio_value` is computed the same way as the strategy:
resample benchmark prices to `trading_frequency`, compute period returns,
compound from `model.start_balance`.

Two options for where this computation lives:
**(a) Inside `AnalyticsLayer.compute()`** — call a shared internal helper with
both the strategy returns and the benchmark returns. Single entry point, clean
orchestration.
**(b) The Orchestrator calls `analytics_layer.compute()` twice** — once for
the strategy result, once for a synthetic benchmark BacktestResult.

Recommendation: (a) — the benchmark is an Analytics concern, not an
Orchestration concern. The Orchestrator does not need to know that a benchmark
exists. Confirm.

### 4. parameters dict — what goes in it?

`MetricsResult.parameters` is a plain `dict` snapshot of Model for the
Presentation layer. The Presentation layer never receives `Model` directly.

What fields should be included? Suggested set:
- `name`, `description`, `strategy`, `link`
- `start_date`, `end_date`, `start_balance`, `trading_frequency`
- `lbp_lengths`, `lbp_units`, `lbp_weights`, `lbp_weighting`
- `num_assets`, `asset_drawdown_threshold`
- `offensive_tickers` (as list of ticker strings, not TickerConfig objects)
- `defensive_tickers` (same)
- `possession_tickers` (same)
- `benchmark_ticker` (ticker string)
- `risk_free_ticker` (ticker string)

Should per-universe LBP overrides be included if non-None? They are currently
all None for TDM/ADM. Recommendation: include if non-None, omit if None (keep
the dict tidy for the common case).

### 5. Additional metrics beyond the four contracted ones

`MetricsResult` currently has four fields: CAGR, Sharpe, Sortino, Max Drawdown.
Are any additional metrics needed for the first Analytics build?

Candidates that are cheap to add now:
- `total_return: float` — `(end_value / start_value) - 1`
- `num_periods: int` — row count of `portfolio_value`
- `num_offensive_periods: int` — from `result.allocations.possession`
- `num_defensive_periods: int` — same
- `best_period_return: float`
- `worst_period_return: float`

Recommendation: add `total_return` and `num_periods` as they are trivially
computed and useful for the Presentation layer. Defer the rest unless specifically
needed for TDM verification. Confirm which to include — this affects the
`MetricsResult` contract in `contracts.py`.

### 6. annualisation_factor derivation from trading_frequency

Sharpe and Sortino require annualisation. The factor must be derived from
`model.trading_frequency` rather than hardcoded.

Proposed mapping (a module-level dict in analytics.py):
```python
_PERIODS_PER_YEAR: dict[str, float] = {
    "ME": 12.0,
    "MS": 12.0,
    "W-MON": 52.0, "W-TUE": 52.0, "W-WED": 52.0,
    "W-THU": 52.0, "W-FRI": 52.0,
    "W":    52.0,
    "QS":   4.0,
    "Q":    4.0,
    "D":    252.0,
    "B":    252.0,
}
```

For unrecognised frequencies: raise `ValueError` with a clear message.
For CAGR, use actual calendar days (`(end - start).days / 365.25`) rather than
this table — the table is only needed for Sharpe/Sortino annualisation. Confirm.

---

## Contract Change Required — contracts.py

If additional metrics are approved in Open Question 5, `MetricsResult` in
`contracts.py` must be updated before any Analytics code is written.

Current contract:
```python
@dataclass
class MetricsResult:
    model_name:        str
    parameters:        dict
    cagr:              float
    sharpe:            float
    sortino:           float
    max_drawdown:      float
    benchmark_metrics: MetricsResult | None = None
```

Fields to consider adding (pending Q5 resolution):
```python
    total_return:      float = 0.0
    num_periods:       int   = 0
```

---

## Files to Create
```
src/tassall/analytics/analytics.py    ← AnalyticsLayer class (entry point)
tests/analytics/test_analytics.py     ← test suite
```

`analytics/__init__.py` should already exist as a stub.

---

## Orchestrator Change Required

The orchestrator currently ends the live pipeline at:
```python
result = self.simulation_layer.run(allocation, prices, signals, decisions, config)
```

It will need:
```python
self.analytics_layer = AnalyticsLayer()   # in __init__

metrics = self.analytics_layer.compute(result, config)   # in run()
```

Console output to add after the Simulation line:
```python
print(f"[{model_name}] Analytics:    "
      f"CAGR={metrics.cagr:.2%}, "
      f"Sharpe={metrics.sharpe:.2f}, "
      f"MaxDD={metrics.max_drawdown:.2%}")
```

---

## Patterns to Follow

Mirror the Allocation and Simulation layers exactly:

- `AnalyticsLayer` class with a single `compute(result, model)` method
- Internal helpers as module-level functions for testability
- DEBUG logging via `logging.getLogger("tassall.analytics")`
- No dataclasses defined in this layer — all imports from `tassall.contracts`
- `analytics/__init__.py` exports `AnalyticsLayer`
- List comprehensions rather than `np.where` for any mixed-type construction

---

## Test Structure to Follow

Mirror `tests/simulation/test_simulation.py`:

- One class per logical group:
  `TestCAGR`, `TestSharpe`, `TestSortino`, `TestMaxDrawdown`,
  `TestBenchmark`, `TestParametersSnapshot`, `TestEdgeCases`
- Build minimal synthetic `BacktestResult` in test helpers —
  do not call upstream layers from analytics tests (unit test boundary)
- Use `np.isclose()` for float comparisons, never `pytest.approx` on Series
- Known-value tests: construct portfolio_value series with exact arithmetic
  outcomes and assert against hand-computed expected values

---

## Verification Target

After wiring into the Orchestrator, running TDM should produce `MetricsResult`
where CAGR, Sharpe, Sortino, and Max Drawdown are within rounding tolerance of
PortfolioVisualizer's reported values for TDM.

The primary verification target remains matching PV output for TDM.

---

## What NOT to Do

- Do not compute metrics in the Presentation layer — zero computation there
- Do not pass `Model` to the Presentation layer — use `parameters` dict only
- Do not define any dataclasses — import from `tassall.contracts`
- Do not hardcode annualisation factors — derive from `trading_frequency`
- Do not name the entry point method `run` — use `compute`
- Do not implement metrics beyond what is agreed in the kickoff discussion