# Model Store Layer

**Pipeline position:** Parallel to Market Data — feeds all layers via `Model`  
**Status:** Built ✓  
**Entry point:** `src/tassall/model_store/model_store.py` — `ModelStore` class  
**Output contract:** `Model`

---

## Responsibility

Load, validate, and hydrate model configuration from INI files into `Model` dataclass
instances. Resolve all ticker source prefixes at parse time. No downstream layer ever
reads INI files directly.

---

## Files

```
src/tassall/model_store/
    __init__.py
    model_store.py    ← ModelStore class (entry point)
```

---

## Output Contract

```python
@dataclass
class TickerConfig:
    ticker:     str
    source:     str                   # source registry key, e.g. "YF", "PV", "FRED"
                                      # always resolved at parse time — never None downstream
    valid_from: date | None = None    # None = use full available history
    valid_to:   date | None = None    # None = use full available history
    backfill:   TickerConfig | None = None   # recursive backfill chain

@dataclass
class Model:
    # Identity
    name:               str
    description:        str
    strategy:           str           # registry key e.g. "XDM" — resolves to a strategy class
    link:               str | None

    # Universe definitions
    possession_tickers: list[TickerConfig]   # empty = derive from offensive
    offensive_tickers:  list[TickerConfig]
    defensive_tickers:  list[TickerConfig]

    # Execution parameters
    trading_frequency:  str           # "ME", "W-FRI", "Q", etc. (pandas offset alias)
    num_assets:         int           # default 1; assets to hold simultaneously
    warmup_periods:     int           # derived from max indicator lookback

    # Indicator parameters
    indicators:         list[str]     # e.g. ["LBP"]
    lbp_lengths:        list[int]
    lbp_units:          list[str]     # "M" (monthly) or "D" (daily) per period
    lbp_weights:        list[int]     # sum to 100
    lbp_weighting:      str           # "PERF" or "RANK"

    # LBP per-universe overrides (None = use model-level default)
    # Fields: {possession|offensive|defensive}_lbp_{lengths|units|weights|weighting}
    # All default to None — Model.lbp(universe) resolves the effective params.

    # Decision parameters
    asset_drawdown_threshold: float   # 0.0 = disabled

    # Simulation parameters
    start_date:         date
    end_date:           date
    start_balance:      float
    risk_free_ticker:   TickerConfig
    benchmark_ticker:   TickerConfig

    # source is the model-level default registry key for tickers without an explicit prefix
    source:             str
```

Notes:
- Hydrated from INI config by this layer
- DEFAULT section in `defaults.ini` provides base values; model section overrides
- Presentation layer never receives `Model` — it receives `MetricsResult` which
  carries a `parameters` snapshot dict
- `strategy` field is a registry key, not a class name
- `risk_free_ticker` and `benchmark_ticker` are `TickerConfig` objects with source resolved
- `Model.lbp(universe)` returns resolved `(lengths, units, weights, weighting)` for a given
  universe, applying per-universe overrides over model-level defaults

---

## INI Config Structure

Models are defined in INI files. `defaults.ini` provides the `[DEFAULT]` section baseline;
model INI files override selectively.

```ini
[DEFAULT]
source = YF
trading_frequency = ME
start_balance = 10000
...

[TDM]
description = Tactical Dual Momentum
strategy = XDM
offensive_tickers = SPY AGG
defensive_tickers = SHY
...
```

Config file locations:
- `configs/defaults.ini` — committed baseline
- `configs/reference/*.ini` — canonical published models (committed)
- `configs/private/*.ini` — proprietary models (gitignored)

---

## Future-Proofing

### Per-Universe LBP Parameters (deferred)
`Model` already has per-universe LBP override fields and `Model.lbp(universe)` resolves them.
Currently all universes use the same model-level LBP config. When this feature is activated,
no changes to contracts or the Indicator layer interface are needed.

### DecisionProfile Concept (deferred)
A forward-looking architectural preference to define decision switches/levers separately
from model definitions, so one model can be run multiple ways without multiple INI files.