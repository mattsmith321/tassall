# Simulation Layer

**Pipeline position:** Seventh — consumes `AllocationSeries` + `PriceData` + `Model`, produces `BacktestResult`  
**Status:** Built ✓  
**Entry point:** `src/tassall/simulation/simulation.py` — `SimulationLayer` class  
**Output contract:** `BacktestResult`

---

## Responsibility

Apply allocation weights to period returns to produce portfolio performance.
This is the single truncation point for the warmup window.
Compound the portfolio value from `start_balance`.

---

## Files

```
src/tassall/simulation/
    __init__.py
    simulation.py    ← SimulationLayer entry point
```

---

## Output Contract

```python
@dataclass
class BacktestResult:
    portfolio_value:  pd.Series         # date → float, starts at start_balance
    period_returns:   pd.Series         # date → float
    allocations:      AllocationSeries  # carried forward
    price_data:       PriceData         # carried forward for presentation
    signal_data:      SignalData        # carried forward for debug/presentation
    decision_data:    DecisionData      # carried forward for debug/presentation
```

Notes:
- Warmup rows are dropped HERE and only here
- This is the single truncation point in the entire pipeline
- `indicator_data` intentionally omitted — deferred until Presentation layer is scoped
- `period_returns`: first value reflects actual first live period return (not zero);
  the prior period price (last warmup month-end) anchors the `pct_change` computation

---

## Warmup Truncation

The warmup window truncation rule is absolute:
- Market Data, Indicator, Signal, Decision, and Allocation layers all operate on the
  full window including warmup
- **Truncation happens ONCE here — in `SimulationLayer.run()`**
- Analytics and Presentation layers never see warmup data
- The truncation point is `model.start_date`

---

## Portfolio Compounding

```
portfolio_value[0] = start_balance
portfolio_value[t] = portfolio_value[t-1] × (1 + period_returns[t])
```

Where:
```
period_returns[t] = sum(weights[t, ticker] × asset_returns[t, ticker])
                   for all tickers in weights
```

This is a dot product of the weights row against the returns row for each period.

---

## Future-Proofing

### Transaction Costs and Slippage (deferred)
Not yet implemented. When added, this layer will deduct costs from returns at each
rebalance event. Rebalance events are detectable by comparing `weights[t]` vs `weights[t-1]`.