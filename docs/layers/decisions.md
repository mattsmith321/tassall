# Decision Layer

**Pipeline position:** Fifth — consumes `SignalData` + `Model`, produces `DecisionData`  
**Status:** Pass-through built ✓ — override logic deferred  
**Entry point:** `src/tassall/decisions/decisions.py` — `DecisionLayer` class  
**Output contract:** `DecisionData`

---

## Responsibility

Check field conditions against the Signal layer's recommended play, then confirm or
call an audible. The Decision layer is the "sideline coach": it can override Signal
recommendations based on drawdown thresholds, availability conditions, or other
guard logic.

**Current state:** The Decision layer is a confirmed pass-through. All signals are
confirmed as `BEST_ASSET`. Override logic is explicitly deferred — see below.

---

## Files

```
src/tassall/decisions/
    __init__.py
    decisions.py    ← DecisionLayer entry point
    reasons.py      ← DecisionReason enum
```

---

## Output Contract

```python
@dataclass
class PeriodDecision:
    signal_reason:  DecisionReason    # what Signal recommended
    final_reason:   DecisionReason    # what Decision actually chose
    overridden:     bool              # did Decision override Signal?
    override_cause: str | None        # "model_dd_threshold", "asset_dd_threshold", etc.

@dataclass
class DecisionData:
    decisions:         pd.DataFrame   # date × PeriodDecision fields
    final_assets:      pd.DataFrame   # date × slot (up to num_assets)
    trading_frequency: str
```

---

## DecisionReason Enum

```python
class DecisionReason(Enum):
    BEST_ASSET   = "best_asset"    # clean case, no fallback needed
    SUBSTITUTION = "substitution"  # asset DD threshold triggered, used 2nd asset
    AUDIBLE      = "audible"       # stayed with possession asset
    PUNT         = "punt"          # fell to defensive/offensive cross
    TIMEOUT      = "timeout"       # cash
    TURNOVER     = "turnover"      # defensive → offensive cross
```

Notes:
- Decision layer owns `DecisionReason` entirely
- Signal feeds a recommendation; Decision confirms or overrides
- Asset-level DD threshold: computed in Indicator layer, evaluated in Decision layer
- Model-level DD threshold: Decision layer maintains running portfolio state
  for this purpose independently of Simulation layer

---

## Deferred Override Logic

The following override logic is explicitly deferred and not yet implemented:

- **Gate 2** — individual offensive asset vs. risk-free check
- **Asset drawdown threshold** — `asset_drawdown_threshold` from `Model`; triggers `SUBSTITUTION`
- **Model drawdown threshold** — running portfolio DD maintained internally by Decision layer
- **AUDIBLE** — stay with current possession asset
- **TURNOVER** — defensive → offensive cross
- **PUNT** — fall to defensive/offensive cross
- **TIMEOUT** — go to cash
- **Decision flags** — per-period override trace

These will be implemented in a dedicated session. See `DECISIONS.md` for the deferred
decision entry.

---

## DecisionProfile Concept (deferred)

A forward-looking architectural preference to define decision switches/levers separately
from model definitions, so one model can be run multiple ways without multiple INI files.
When implemented, `DecisionProfile` would be passed alongside `Model` to this layer.
See `DECISIONS.md` for the deferred decision entry.

---

## NumPy 2.x Compatibility Note

Same `DTypePromotionError` risk applies as in the Signal layer.
Build columns as Python list comprehensions, then construct `pd.Series(..., dtype=object)`.