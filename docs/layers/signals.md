# Signal Layer

**Pipeline position:** Fourth — consumes `IndicatorData` + `Model`, produces `SignalData`  
**Status:** Built ✓  
**Entry point:** `src/tassall/signals/signals.py` — `SignalLayer` class  
**Output contract:** `SignalData`

---

## Responsibility

Apply strategy rules mechanically to indicator scores to produce asset selection signals.
Rank assets, determine possession state (Gate 1 — absolute momentum check), and select
the top-N offensive and defensive assets. Scores are NOT carried forward — they remain in
`IndicatorData` (on `BacktestResult`) and are joined at presentation time.

This layer is the "playbook": pure rules, no overrides, no state.

---

## Files

```
src/tassall/signals/
    __init__.py
    signals.py    ← SignalLayer entry point
```

---

## Output Contract

```python
@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    # "possession" → DataFrame with column "next_possession"
    #                values: "offensive" | "defensive" | NaN (warmup / all-NaN row)
    # "offensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # "defensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # Scores are NOT carried here — they remain in IndicatorData (on BacktestResult)
    # and are joined at presentation time.
    # DecisionReason is entirely a Decision layer concern — not produced here.
    trading_frequency: str    # carried forward
```

Notes:
- All values represent END-of-period recommendations for the NEXT period
- No shifting happens in this layer — `shift(1)` is the Allocation layer's responsibility
- Possession state (Gate 1) is the central output — determines offensive/defensive stance
- Gate 2 (individual offensive asset vs. rf check) is the Decision layer's responsibility
- Signal layer is the "playbook": rules applied mechanically to indicators
- NaN scores from `IndicatorData` propagate naturally — no special warmup logic needed
- All-NaN rows produce NaN selections with a warning logged; full index always preserved

---

## Gate 1 — Absolute Momentum (Possession)

Gate 1 determines whether the portfolio is in offensive or defensive stance for the
next period. It is computed from the POSSESSION universe:

- If any offensive asset's `lbp_score` > risk_free `lbp_score` → `"offensive"`
- Otherwise → `"defensive"`
- If `possession_tickers` is non-empty in `Model`, those tickers are ranked instead;
  the top-ranked possession ticker determines stance
- NaN rows (warmup) → NaN possession

---

## Asset Ranking

- PERF mode (`lbp_weighting = "PERF"`): rank descending by score (`idxmax` for top-1)
- RANK mode (`lbp_weighting = "RANK"`): rank ascending by score (`idxmin` for top-1)
- Top-N assets selected per `Model.num_assets`; slots beyond available assets are NaN
- Availability mask (NaN scores) excludes tickers naturally — no special handling needed

---

## NumPy 2.x Compatibility Note

`np.where` raises `DTypePromotionError` when mixing float (NaN) with str/bool/None.
Fix: build columns as Python list comprehensions, then construct `pd.Series(..., dtype=object)`.
Applied consistently across this layer.