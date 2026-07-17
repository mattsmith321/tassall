# Signal Layer — Session Handoff
# TASSALL / 2026-03

---

## Context

The Indicator layer is complete and tested (195 tests passing). The Orchestrator
is wired through `indicator_layer.compute()`. The Signal layer is the next layer
to implement.

Read `docs/ARCHITECTURE.md` and `docs/DECISIONS.md` in full before writing any code.
The decisions below are final — do not re-open them.

---

## What the Signal Layer Does

The Signal layer is the **"Playbook"**. It consumes `IndicatorData` and `Model` and
applies the Dual Momentum rules mechanically to produce `SignalData`.

It answers three questions per rebalance period:
1. **POSSESSION** — Are we risk-on (offensive) or risk-off (defensive)?
2. **OFFENSIVE** — If offensive, which asset(s) do we hold?
3. **DEFENSIVE** — If defensive, which asset(s) do we hold?

All output represents **end-of-period recommendations for the NEXT period**.
No shifting happens here. The Allocation layer applies shift(1).

---

## Inputs and Outputs

**Consumes:** `IndicatorData`, `Model`
**Produces:** `SignalData`

```python
# IndicatorData structure reminder:
indicator_data.by_universe["possession"]  # DataFrame, MultiIndex cols (ticker, "lbp_score")
indicator_data.by_universe["offensive"]   # DataFrame, MultiIndex cols (ticker, "lbp_score")
indicator_data.by_universe["defensive"]   # DataFrame, MultiIndex cols (ticker, "lbp_score")
indicator_data.trading_frequency          # str, e.g. "ME"

# Extract scores for a universe:
df = indicator_data.by_universe["offensive"]
scores = df.xs("lbp_score", axis=1, level="indicator")  # date × ticker, flat columns
```

```python
@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    # "possession" → DataFrame with column "next_possession" ("offensive"/"defensive")
    # "offensive"  → DataFrame with columns "next_asset_1"[.."next_asset_N"], scores
    # "defensive"  → DataFrame with columns "next_asset_1"[.."next_asset_N"], scores
    decision_log:      pd.DataFrame
    # columns: date, universe, recommended_assets (list), scores (list), signal_reason
    trading_frequency: str
```

---

## Signal Rules — All Decided

### POSSESSION signal

Extract scores from `by_universe["possession"]`. This DataFrame includes the
risk_free ticker as a regular column.

```python
scores = possession_df.xs("lbp_score", axis=1, level="indicator")
asset_tickers = model.possession_tickers or model.offensive_tickers  # resolved ticker strings
rf_ticker = model.risk_free_ticker.ticker

asset_scores = scores[asset_tickers]   # only the assets being checked
rf_scores    = scores[[rf_ticker]]     # risk_free as comparison threshold
```

**PERF mode** (`lbp_weighting == "PERF"`):
- If ANY asset score > risk_free score → `next_possession = "offensive"`
- Else → `next_possession = "defensive"`

**RANK mode** (`lbp_weighting == "RANK"`):
- Lower rank score = better. Risk_free beats an asset when rf_score < asset_score.
- If ANY asset score < risk_free score → `next_possession = "offensive"`
- Else → `next_possession = "defensive"`

The direction flip between PERF and RANK was validated against `xdm_strategy.py`:
```python
# from xdm_strategy.py calc_lbp_signals():
comparison_result = (
    assets > threshold
    if self.config.lbp_weighting == const.LBP_WEIGHT_BY_PERF
    else assets < threshold
)
signals_df[const.COL_NEXT_POSSESSION] = np.where(
    comparison_result.any(axis=1),
    const.UNIVERSE_OFFENSIVE,
    const.UNIVERSE_DEFENSIVE,
)
```

### OFFENSIVE signal

Extract scores from `by_universe["offensive"]`. This DataFrame contains offensive
tickers only (risk_free excluded).

```python
scores = offensive_df.xs("lbp_score", axis=1, level="indicator")
# Drop NaN tickers (unavailable) before ranking
```

**PERF mode**: pick top-N assets by `idxmax` (highest score = best)
**RANK mode**: pick top-N assets by `idxmin` (lowest score = best)

`N = model.num_assets`. Return `next_asset_1` through `next_asset_N` columns.

### DEFENSIVE signal

Identical logic to OFFENSIVE, using `by_universe["defensive"]`.
Defensive usually has 1-2 assets, but the same top-N logic applies.

### NaN handling

A NaN score means the ticker was unavailable on that date (availability mask applied
in Indicator layer). NaN tickers must be excluded from ranking before `idxmax`/`idxmin`.
`dropna(axis=1, how="all")` per-row is not the right approach — use `skipna` behaviour
of pandas rank/idxmax or mask before selecting.

---

## DecisionReason values to emit from Signal layer

The Signal layer emits `signal_reason` for each period. These feed into the Decision
layer's audit trail. For basic DM:

| Situation | signal_reason |
|-----------|---------------|
| Clean pick, no ambiguity | `DecisionReason.BEST_ASSET` |
| No assets beat risk_free → go defensive | `DecisionReason.PUNT` |
| No assets available (all NaN) → cash | `DecisionReason.TIMEOUT` |

The Decision layer may override these with `SUBSTITUTION`, `AUDIBLE`, or `TURNOVER`.
Signal layer does not produce those — they are Decision layer concerns.

---

## Files to Create

```
src/tassall/signals/signals.py      ← SignalLayer class (entry point)
tests/signals/test_signals.py       ← test suite
```

The `signals/__init__.py` should already exist (stub). Create `tests/signals/` directory.

---

## Patterns to Follow

The Signal layer should mirror the Indicator layer's structure:

- `SignalLayer` class with a single `compute(indicators: IndicatorData, model: Model) -> SignalData` method
- Internal helpers as module-level functions (not methods) for testability
- DEBUG logging via `logging.getLogger("tassall.signals")` — same pattern as Indicator layer
- No dataclasses defined in the layer — import from `tassall.contracts`

---

## Test Structure to Follow

Mirror `tests/indicators/test_lbp.py` and `tests/indicators/test_indicators.py`:

- One class per logical group: `TestPossessionSignal`, `TestOffensiveSignal`,
  `TestDefensiveSignal`, `TestNaNHandling`, `TestDecisionReasons`, `TestEdgeCases`
- Build minimal synthetic `IndicatorData` in test helpers — do not call `IndicatorLayer`
  from signal tests (unit tests, not integration tests)
- Use `np.allclose()` for float comparisons, never `pytest.approx` on Series
- Use label-based NaN injection (`df.loc[date, ticker] = np.nan`), not position-based

---

## What NOT to Do

- Do not apply `shift(1)` anywhere in this layer
- Do not resample anything — `IndicatorData` is already at `trading_frequency`
- Do not define any dataclasses — use `SignalData` from `tassall.contracts`
- Do not implement DD-as-indicator signal logic — that is deferred
- Do not implement the Decision layer overrides (AUDIBLE, SUBSTITUTION, TURNOVER) —
  those belong in the Decision layer

---

## Verification Target

When the Signal layer is wired into `orchestrator.py`, running `tassall TDM` should
print per-universe signal summaries similar to the current Indicator layer output.
The primary verification target is matching PortfolioVisualizer's historical signals
for TDM — the owner has reference data to compare against.