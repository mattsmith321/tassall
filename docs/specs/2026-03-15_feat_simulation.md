# Simulation Layer — Session Handoff / Kickoff
# TASSALL / 2026-03

---

## Context

The Allocation layer is complete and tested (307 tests passing). The pipeline is
now wired through `allocation_layer.compute()` in the Orchestrator. The Simulation
layer is the next layer to implement.

Read `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and `docs/AGENTS.md` in full
before writing any code. The decisions marked **FINAL** below are closed —
do not re-open them. The decisions marked **OPEN** must be resolved in the
kickoff discussion before any code is written.

---

## Build Status at Start of This Session

| Layer | Status |
|-------|--------|
| Market Data | ✅ Complete |
| Model Store | ✅ Complete |
| Indicator | ✅ Complete |
| Signal | ✅ Complete |
| Decision | ✅ Complete (pass-through) |
| Allocation | ✅ Complete |
| Simulation | 🔲 Stub only |
| Analytics | 🔲 Stub only |
| Presentation | 🔲 Stub only |

---

## What the Simulation Layer Does

The Simulation layer is **"The Game Clock"**. It consumes `AllocationSeries`,
`PriceData`, and `Model`, applies the portfolio weights to asset returns, and
produces `BacktestResult` — the time series of portfolio value and period returns.

This is the only layer that truncates warmup rows. No other layer does this.

The Simulation layer answers: "Given the weights the Allocation layer has
determined for each period, what would the portfolio have been worth?"

---

## Inputs and Outputs

**Consumes:** `AllocationSeries`, `PriceData`, `Model`
**Produces:** `BacktestResult`

```python
# AllocationSeries reminder (current contract):
allocation.weights        # date × ticker DataFrame, float64, sums to 1.0 per non-NaN row
                          # indexed at trading_frequency dates
allocation.possession     # pd.Series, date → "offensive"|"defensive"|"cash"|NaN
allocation.chosen_assets  # pd.DataFrame, date × slot (final_asset_1..N)
allocation.signal_period  # pd.Series, date → date (audit trail)

# PriceData fields relevant to this layer:
price_data.prices         # date × ticker, daily adj_close
price_data.returns        # date × ticker, daily period returns (pct_change of adj_close)
price_data.availability   # date × ticker, bool mask

# Model fields relevant to this layer:
model.start_date          # date — first live rebalance period (warmup boundary)
model.end_date            # date
model.start_balance       # float — initial portfolio value
model.trading_frequency   # str — pandas offset alias ("ME", "W-FRI", etc.)
model.risk_free_ticker    # TickerConfig — for cash/TIMEOUT periods (deferred)

# BacktestResult contract (from contracts.py):
@dataclass
class BacktestResult:
    portfolio_value:  pd.Series         # date → float, starts at start_balance
    period_returns:   pd.Series         # date → float
    allocations:      AllocationSeries  # carried forward
    price_data:       PriceData         # carried forward for presentation
    signal_data:      SignalData        # carried forward for debug/presentation
    decision_data:    DecisionData      # carried forward for debug/presentation
```

Note: `BacktestResult` currently carries `signal_data` and `decision_data` for
debug/presentation purposes. The Simulation layer receives these as pass-through
parameters from the Orchestrator — it does not compute them.

---

## Decisions — FINAL (do not re-open)

### Warmup truncation happens here and only here
All upstream layers (Market Data through Allocation) operate on the full window
including warmup rows. The Simulation layer drops all rows where
`date < model.start_date` before computing returns. This is the single truncation
point in the entire pipeline. This is a hard architectural invariant documented in
ARCHITECTURE.md — do not move truncation to any other layer.

### period_returns are computed from resampled prices, not from PriceData.returns
`PriceData.returns` is a daily return series. The Simulation layer must compute
period returns at `trading_frequency` granularity, aligned to the same index as
`AllocationSeries.weights`. The approach: resample `PriceData.prices` to
`trading_frequency` (last price of each period) then compute `pct_change(1)`.
This gives clean period-to-period returns at rebalance frequency, consistent with
how PortfolioVisualizer computes them.

### portfolio_value starts at model.start_balance
The first value of `portfolio_value` is `model.start_balance`. Subsequent values
are `portfolio_value[t-1] * (1 + period_return[t])`.

### No transaction costs or slippage in the first build pass
Transaction costs and slippage are explicitly deferred. The first implementation
is frictionless — weights are applied directly to period returns with no haircut.
This matches PortfolioVisualizer's default behavior and is required to validate
against PV output. Costs are a future `Model` parameter.

---

## Decisions — OPEN (must be resolved in kickoff discussion)

### 1. Price alignment — how to join weights to period returns

`AllocationSeries.weights` is indexed at `trading_frequency` dates (e.g. month-end).
`PriceData.prices` is daily (for YF/FRED sources) or already monthly (for PV sources).

The core computation is:
```
period_return[t] = sum(weights[t][ticker] * asset_period_return[t][ticker])
                   for all tickers with non-zero weight
```

where `asset_period_return[t]` is the return of ticker from the end of period t-1
to the end of period t.

Questions:
- **(a) Resample prices first, then pct_change** — `prices.resample(trading_frequency).last().pct_change(1)`.
  Clean, vectorised, aligns naturally with the weights index.
- **(b) Use PriceData.returns directly, resample the return series** — less accurate
  because daily return compounding is lost in the resample.

Option (a) is the correct approach. Confirm.

### 2. Index alignment — weights index vs. price index

After resampling prices to `trading_frequency`, the resulting index may not align
perfectly with the weights index due to calendar effects (e.g. a month-end that
falls on a weekend producing different date values in PV vs. YF data).

How should misalignment be handled?
- **(a) Reindex the period returns to the weights index using `reindex` with `ffill`.**
  The weights index (from AllocationSeries, which came from DecisionData, which came
  from IndicatorData) is the authoritative rebalance date sequence. Period returns
  should align to it, not the other way around.
- **(b) Assert alignment and raise on mismatch** — stricter but may be too brittle
  given mixed PV/YF source data.

Recommendation: (a), with a DEBUG log if any dates required ffill. Confirm.

### 3. Multi-asset period return computation

When `num_assets > 1`, the portfolio holds multiple assets simultaneously with
equal weights. The period return is the weighted sum of each asset's return:

```
period_return[t] = sum(weights[t][ticker] * asset_return[t][ticker])
```

This is a straightforward dot product: `(weights_row * returns_row).sum()`.
The weights DataFrame already has zeros for unheld tickers and sums to 1.0 per row.
No special multi-asset logic is needed — the dot product handles it correctly.

Confirm this interpretation, or is there an edge case to address?

### 4. Cash / TIMEOUT period return

When the Decision layer eventually emits TIMEOUT, `AllocationSeries.weights` will
have `weights["CASH"] = 1.0` for that period. The risk-free return for that period
needs to come from `PriceData.prices["CASH"]` (or whichever `risk_free_ticker` is
configured).

Since TIMEOUT is deferred in the Decision layer, CASH rows won't appear in the
first build pass. But the weights schema already has a CASH column (always present,
zero during non-cash periods). This means the dot product handles cash correctly
for free — as long as CASH prices are present in `PriceData.prices`.

Confirm: CASH return is handled by the dot product automatically once TIMEOUT is
implemented in the Decision layer, with no special-case logic needed in Simulation?

### 5. BacktestResult — signal_data and decision_data pass-through

`BacktestResult` currently carries `signal_data: SignalData` and
`decision_data: DecisionData` as pass-through fields for debug/presentation.

The Simulation layer receives these from the Orchestrator and passes them straight
into `BacktestResult` unchanged. The Orchestrator signature will be:

```python
result = simulation_layer.run(allocation, prices, signals, decisions, config)
```

Does this match the intended orchestrator call? Or should the Simulation layer
receive only what it needs to compute (`allocation`, `prices`, `config`) and the
Orchestrator assemble `BacktestResult` itself?

The tradeoff: keeping assembly in Simulation keeps the Orchestrator clean but
gives Simulation responsibility for fields it doesn't use. Assembling in the
Orchestrator is more principled but splits `BacktestResult` construction across
two places.

### 6. Warmup truncation boundary — inclusive or exclusive of start_date?

The ARCHITECTURE.md states warmup rows are rows where `date < model.start_date`.
This means `start_date` itself is included in the live period — `portfolio_value`
starts on `start_date`.

Confirm: truncation drops `date < model.start_date`; the first row of
`BacktestResult` is `start_date`.

### 7. period_returns dtype and NaN handling

After truncation, are any NaN period returns expected in the live period?

Scenarios where NaN could appear:
- A ticker in the weights has no price data for a given period (availability gap).
- The first period after truncation has no prior price to compute a return from
  (the `pct_change(1)` first row is always NaN).

For the first period NaN: `portfolio_value[start_date] = start_balance` (no return
applied). For subsequent NaN returns (data gaps in live period): options are to
treat as 0.0 (hold at prior value) or propagate NaN (surface the data issue).
Recommendation: treat as 0.0 with a WARNING logged. Confirm.

---

## Contract Note — BacktestResult in contracts.py

The current `BacktestResult` in `contracts.py` does not carry `IndicatorData`.
Scores are in `IndicatorData`, which the Presentation layer needs to render the
per-universe indicator tabs. Two options:

- **(a) Add `indicator_data: IndicatorData` to `BacktestResult`** — complete
  pass-through of all upstream data.
- **(b) Leave it out** — Presentation layer joins scores from a separate path.

This should be resolved before implementing Simulation, since it affects the
`BacktestResult` contract and the orchestrator call signature.

---

## Files to Create

```
src/tassall/simulation/simulation.py    ← SimulationLayer class (entry point)
tests/simulation/test_simulation.py     ← test suite
```

`simulation/__init__.py` should already exist as a stub.

---

## Orchestrator Change Required

The orchestrator currently ends at:
```python
allocation = self.allocation_layer.compute(decisions, config)
```

It will need:
```python
self.simulation_layer = SimulationLayer()   # in __init__

result = self.simulation_layer.run(         # in run()
    allocation, prices, signals, decisions, config
)
```

(Exact signature subject to resolution of Open Question 5.)

`BacktestResult` should be added to the debug Excel dump with sheets:
- `sim_portfolio_value` — `BacktestResult.portfolio_value` as single-column DataFrame
- `sim_period_returns`  — `BacktestResult.period_returns` as single-column DataFrame

---

## Patterns to Follow

Mirror the Allocation layer's structure exactly:

- `SimulationLayer` class with a single `run(allocation, prices, signals, decisions, model)` method
  (method named `run` not `compute` — it produces a result, not a transformation)
- Internal helpers as module-level functions for testability
- DEBUG logging via `logging.getLogger("tassall.simulation")`
- No dataclasses defined in this layer — all imports from `tassall.contracts`
- `simulation/__init__.py` exports `SimulationLayer`
- List comprehensions rather than `np.where` for any mixed-type construction
  (NumPy 2.x `DTypePromotionError` avoidance — see DECISIONS.md)

---

## Test Structure to Follow

Mirror `tests/allocation/test_allocation.py`:

- One class per logical group:
  `TestWarmupTruncation`, `TestPeriodReturns`, `TestPortfolioValue`,
  `TestWeightAlignment`, `TestMultiAsset`, `TestEdgeCases`
- Build minimal synthetic `AllocationSeries` and `PriceData` in test helpers —
  do not call upstream layers from simulation tests (unit test boundary)
- Use `np.allclose()` for float comparisons, never `pytest.approx` on Series
- Use label-based NaN injection, not position-based

---

## Verification Target

When the Simulation layer is wired into `orchestrator.py`, running TDM should
produce `BacktestResult` where:
- `portfolio_value` starts at `model.start_balance` on `model.start_date`
- `portfolio_value` ends within a reasonable range of PortfolioVisualizer's
  reported final value for TDM
- No NaN values in `portfolio_value` or `period_returns` for the live period
- Row count equals the number of rebalance periods between `start_date` and
  `end_date` inclusive

The primary verification target remains matching PortfolioVisualizer's
historical signals and portfolio values for TDM.

---

## What NOT to Do

- Do not truncate warmup rows anywhere other than this layer
- Do not apply `shift(1)` — that was the Allocation layer's job
- Do not implement transaction costs or slippage — explicitly deferred
- Do not define any dataclasses — import from `tassall.contracts`
- Do not resample `PriceData.returns` — resample `PriceData.prices` instead
- Do not implement TIMEOUT/cash special-casing beyond what the dot product
  already handles for free
- Do not name the entry point method `compute` — use `run`