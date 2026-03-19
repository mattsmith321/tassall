# Indicator Layer

**Pipeline position:** Third — consumes `PriceData` + `Model`, produces `IndicatorData`  
**Status:** Built ✓  
**Entry point:** `src/tassall/indicators/indicators.py` — `IndicatorLayer` class  
**Output contract:** `IndicatorData`

---

## Responsibility

Compute all indicators (currently LBP only) for all universes.
Apply the availability mask from `PriceData`.
Return results aligned to `trading_frequency`.
All intermediate work is on the full warmup window — no truncation here.

---

## Files

```
src/tassall/indicators/
    __init__.py
    indicators.py     ← IndicatorLayer entry point
    lbp.py            ← LBP implementation (compute_lbp, internal helpers)
```

---

## Output Contract

```python
@dataclass
class IndicatorData:
    by_universe:       dict[str, pd.DataFrame]
    # Keys: Universe.value strings — "possession", "offensive", "defensive"
    # Each DataFrame: date × (ticker, indicator_name) MultiIndex columns
    #   - ticker level: e.g. "SPY", "CASH"
    #   - indicator level: e.g. "lbp_score"
    # Indexed at trading_frequency dates
    # Includes warmup window — NOT truncated here
    trading_frequency: str    # carried forward
```

Notes:
- Availability mask from `PriceData` is applied: unavailable (date, ticker) cells are NaN
- Signal layer reads scores with: `df.xs("lbp_score", axis=1, level="indicator")`
- PERF mode: higher `lbp_score` = better → Signal uses `idxmax`
- RANK mode: lower `lbp_score` = better → Signal uses `idxmin`
- POSSESSION universe output includes the risk_free ticker as a regular column;
  Signal layer compares asset scores against risk_free score for absolute momentum check
- OFFENSIVE universe output excludes risk_free
- DEFENSIVE universe output is defensive tickers only
- `lbp_weighting` must be carried forward so Signal layer knows which direction to sort

---

## LBP (Lookback Period) Indicator

### Overview
LBP computes weighted momentum scores across one or more lookback periods.
Each period has a `length`, `unit` (`"M"` monthly or `"D"` daily), and `weight`.
The final score is the weighted sum across all periods.

### PERF vs RANK
`IndicatorData` carries a single `lbp_score` column per ticker. Its meaning depends on
`lbp_weighting` (carried in `Model`):
- `PERF`: weighted sum of period returns. Higher = better. Signal uses `idxmax`.
- `RANK`: weighted sum of per-period ranks + tie-breaking. Lower = better. Signal uses `idxmin`.

Tie-breaking lives in `lbp.py` (`_break_ranking_ties`). It is an Indicator layer concern —
part of producing the correct score, not a selection decision.

---

## LBP Frequency Handling

The Indicator layer is responsible for aligning all indicator output to `trading_frequency`
before returning `IndicatorData`. The resample strategy per (native, indicator unit, trading):

| native | indicator | trading | approach |
|--------|-----------|---------|----------|
| ME | M | ME | resample ME → pct_change(N months) |
| D  | M | ME | resample ME → pct_change(N months) → reindex to daily → resample ME |
| D  | M | W  | pct_change(N × 21 days) on daily → resample W-FRI |
| D  | D | ME | pct_change(N days) on daily → resample ME |
| D  | D | W  | pct_change(N days) on daily → resample W-FRI |

Key rules:
- `_compute_period_perf()` always returns a DataFrame with the **same index as input prices**
  (never a resampled index). This ensures mixed-unit LBPs can be safely accumulated.
  For `D/M/ME`, prices are resampled internally then reindexed back via ffill.
- The `× 21` approximation for `D/M/W` is the correct and intended behavior, confirmed
  by PortfolioVisualizer author Tuomo Lampinen. It is not a fallback — it is how
  sub-monthly rebalance on monthly-unit lookbacks must work.
- Final `resample(trading_frequency).last()` is called once in `compute_lbp()` after all
  periods are accumulated.

---

## Mixed-Unit LBP

A single LBP may contain up to 5 periods with different units (e.g. `30D 60D 6M 250D`).
Each period is computed independently on the same daily price series. `M` periods use
`length × 21`, `D` periods use `length` directly. All results share the same daily index
and can be safely added. The final resample to `trading_frequency` happens once at the end.

---

## LBP Ticker Scope

| Universe | Compute set | Output set |
|----------|-------------|------------|
| POSSESSION | risk_free + possession + offensive | risk_free + (possession or offensive) |
| OFFENSIVE | risk_free + possession + offensive | offensive only |
| DEFENSIVE | defensive | defensive |

Risk_free is included in POSSESSION output because the Signal layer uses its `lbp_score`
as the absolute momentum comparison threshold. It is excluded from OFFENSIVE and DEFENSIVE.

---

## Debug Logging

All intermediate DataFrames are logged at `DEBUG` level via `logging.getLogger("tassall.indicators")`.
Enable with `--debug` flag or `logging.basicConfig(level=logging.DEBUG)`.

---

## Future-Proofing

### DD as Indicator (deferred)
Asset-level drawdown as a ranking/threshold indicator. Distinct from the standard max drawdown
reported in simulation results (which always measures from the start of the backtest period).
The `drawdown.py` file is reserved for this implementation when needed.

### Per-Universe LBP Parameters (deferred)
`Model` already has per-universe LBP override fields and `Model.lbp(universe)` resolves them.
Currently all universes use the same model-level LBP config. When this feature is activated,
no changes to contracts or the Indicator layer interface are needed.

### Drawdown Rolling Window (deferred)
Deferred from Indicator layer design. Will be added when DD-as-indicator is activated.