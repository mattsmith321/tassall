# Analytics Layer

**Pipeline position:** Eighth — consumes `BacktestResult` + `Model`, produces `MetricsResult`  
**Status:** Built ✓ — PV-verified for TDM (Jan 1998–Feb 2026, n=338)  
**Entry point:** `src/tassall/analytics/analytics.py` — `AnalyticsLayer` class  
**Output contract:** `MetricsResult`

---

## Responsibility

Compute all performance metrics from simulation results. Zero I/O, zero side effects,
no mutation of upstream contracts. Produces a fully PV-verified 45-field `MetricsResult`
including benchmark metrics. Benchmark is computed inside this layer — the Orchestrator
does not call `compute()` twice.

---

## Files

```
src/tassall/analytics/
    __init__.py
    analytics.py    ← AnalyticsLayer entry point
```

---

## Entry Point

```python
AnalyticsLayer.compute(result: BacktestResult, model: Model) -> MetricsResult
```

---

## Output Contract

45-field dataclass. Full field list in `src/tassall/contracts.py`.

```python
@dataclass
class MetricsResult:
    # Identity
    model_name:              str
    parameters:              dict    # plain dict snapshot — Presentation never sees Model

    # Core returns
    cagr:                    float
    total_return:            float   # compound return
    simple_return:           float   # arithmetic sum

    # Mean returns
    arithmetic_mean_period:  float
    arithmetic_mean_annual:  float

    # Risk-adjusted ratios (all annualised)
    sharpe:                  float
    sortino:                 float
    calmar_ratio:            float
    ulcer_performance_index: float
    treynor_ratio:           float

    # Volatility
    annualised_volatility:   float
    volatility_period:       float
    downside_deviation_period: float
    max_drawdown:            float   # negative float, e.g. -0.35 = 35% drawdown
    gain_loss_ratio:         float

    # Drawdown detail
    ulcer_index:             float
    max_drawdown_start:      date
    max_drawdown_end:        date
    max_drawdown_duration:   int     # periods

    # Period stats
    num_periods:             int
    positive_periods:        int
    negative_periods:        int
    win_rate:                float
    average_gain:            float
    average_loss:            float
    best_period_return:      float
    best_period_date:        date
    worst_period_return:     float
    worst_period_date:       date

    # Annual stats
    best_year_return:        float
    best_year:               int
    worst_year_return:       float
    worst_year:              int
    geometric_mean_period:   float
    geometric_mean_annual:   float

    # Benchmark-relative
    active_return:           float
    beta:                    float
    alpha:                   float
    r_squared:               float
    market_correlation:      float
    tracking_error:          float
    information_ratio:       float

    benchmark_metrics:       MetricsResult | None = None
```

Notes:
- All return metrics are decimal floats (0.10 = 10%)
- `max_drawdown` is a negative float (-0.35 = 35% drawdown)
- All ratio metrics (Sharpe, Sortino, Calmar, Treynor, UPI) are annualised
- `market_correlation` = Pearson corr vs model benchmark; will differ from PV's
  "Stock Market Correlation" when benchmark is not a broad market index
- Presentation layer never receives `Model` — `parameters` dict carries the snapshot
- `benchmark_metrics` is computed in parallel inside `AnalyticsLayer.compute()`
  (not by the Orchestrator calling `compute()` twice)

---

## Key Formula Decisions

These are binding — do not change without an explicit `DECISIONS.md` entry.

### CAGR
```
CAGR = (1 + geometric_mean_period)^periods_per_year - 1
where gm_period = prod(1 + r_i)^(1/N) - 1
```
Matches PV exactly. A date-ratio formula (elapsed days / 365.25) does NOT match PV.

### Sharpe
```
Sharpe = mean(excess) / std(excess, ddof=1) × sqrt(ppy)
where excess = period_returns - rf_returns
```

### Sortino
```
Sortino = mean(excess) / sqrt(mean(min(0, excess)²)) × sqrt(ppy)
```
Denominator divides by N (all periods), not count of negative periods. Matches PV.

### Alpha
```
Alpha = OLS intercept × ppy  (arithmetic annualisation)
```
Matches PV.

### R²
OLS regression R². Not `corr²`.

### Treynor
```
Treynor = mean_period_excess / beta × ppy
```

---

## Annualisation

Derived from `model.trading_frequency` via `_get_periods_per_year()`:

| Frequency | Periods per Year |
|-----------|-----------------|
| ME / MS   | 12              |
| W*        | 52              |
| QS / Q    | 4               |
| D / B     | 252             |

Unknown frequencies raise `ValueError`.

---

## Guard Conventions

- `n < 2` guard on all functions calling `np.cov`, `std(ddof=1)`, `np.corrcoef`
- `abs(val) < 1e-14` for near-zero float checks (not `== 0.0`)
- NaN in risk-free data raises `ValueError` — do not fill silently

---

## Benchmark

`MetricsResult.benchmark_metrics` is computed inside `AnalyticsLayer.compute()`
using the same `_compute_metrics()` helper with `is_benchmark=True`.
The Orchestrator does NOT call `compute()` twice — the benchmark is an Analytics
layer concern.

Benchmark portfolio value is anchored at `model.start_balance`.

---

## PV Verification

Fully PV-verified for TDM (Jan 1998–Feb 2026, n=338).
Golden values live in `tests/analytics/test_analytics.py::TestPVVerification`.