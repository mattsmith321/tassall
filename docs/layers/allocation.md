# Allocation Layer

**Pipeline position:** Sixth — consumes `DecisionData` + `Model`, produces `AllocationSeries`  
**Status:** Built ✓  
**Entry point:** `src/tassall/allocation/allocation.py` — `AllocationLayer` class  
**Output contract:** `AllocationSeries`

---

## Responsibility

Convert final decisions into portfolio weights. This is the layer that owns and applies
the `shift(1)` look-ahead bias prevention. Weights produced here drive the Simulation layer.

---

## Files

```
src/tassall/allocation/
    __init__.py
    allocation.py    ← AllocationLayer entry point
```

---

## Output Contract

```python
@dataclass
class AllocationSeries:
    weights:        pd.DataFrame   # date × ticker, sums to 1.0 per row
    possession:     pd.Series      # date → "offensive"|"defensive"|"cash"
    chosen_assets:  pd.DataFrame   # date × slot (up to num_assets)
    signal_period:  pd.Series      # date → date (audit trail: which signal drove this)
```

Notes:
- `shift(1)` is applied HERE and only here
- `weights[t]` is always driven by `decisions[t-1]`
- weights sum to 1.0 per row regardless of `num_assets`

---

## shift(1) — Look-Ahead Bias Prevention

This is the single most important invariant in the pipeline:

- Signal layer output represents end-of-period recommendations for the NEXT period
- Decision layer confirms or overrides those recommendations (still unshifted)
- **Allocation layer applies `shift(1)` when converting to weights**
- `weights[t]` is always driven by `decisions[t-1]`
- The shift is frequency-relative: monthly data = 1-month lag, weekly = 1-week lag
- No other layer touches the shift — this ownership is absolute

---

## Weight Distribution

- Equal weight across `num_assets` slots by default
- If fewer than `num_assets` eligible assets exist for a period, weight distributes
  across available slots only; remaining weight goes to cash (risk-free)
- weights always sum to 1.0 per row