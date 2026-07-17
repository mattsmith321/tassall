# Allocation Layer — Session Handoff / Kickoff
# TASSALL / 2026-03

---

## Context

The Decision layer is complete and tested (26 tests passing). The pipeline is
now wired through `decision_layer.compute()` in the Orchestrator. The Allocation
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
| Allocation | 🔲 Stub only |
| Simulation | 🔲 Stub only |
| Analytics | 🔲 Stub only |
| Presentation | 🔲 Stub only |

---

## What the Allocation Layer Does

The Allocation layer is **"Field Execution"**. It consumes `DecisionData` and
`Model`, applies the one-period lag that prevents look-ahead bias, and produces
`AllocationSeries` — the actual portfolio weights to be applied in each period.

This is the only layer that applies `shift(1)`. No other layer does this.

The Allocation layer answers: "Given what the Decision layer confirmed at the
end of period T, what weights should the portfolio hold during period T+1?"

---

## Inputs and Outputs

**Consumes:** `DecisionData`, `Model`
**Produces:** `AllocationSeries`

```python
# DecisionData reminder (current contract):
decision_data.final_assets       # date × slot DataFrame (final_asset_1..N)
                                  # ticker strings | None, indexed at trading_frequency
decision_data.final_possession   # pd.Series, date → "offensive"|"defensive"|NaN
decision_data.trading_frequency  # str, e.g. "ME"

# Model fields relevant to this layer:
model.num_assets                 # int — number of slots
model.trading_frequency          # str — pandas offset alias

# AllocationSeries contract (from contracts.py):
@dataclass
class AllocationSeries:
    weights:        pd.DataFrame   # date × ticker, sums to 1.0 per row
    possession:     pd.Series      # date → "offensive"|"defensive"|"cash"
    chosen_assets:  pd.DataFrame   # date × slot (up to num_assets)
    signal_period:  pd.Series      # date → date (audit trail: which signal drove this)
```

---

## Decisions — FINAL (do not re-open)

### shift(1) is applied here and only here
The single one-period lag that prevents look-ahead bias lives in this layer.
`weights[t]` is always and provably driven by `decisions[t-1]`.
The shift is frequency-relative: monthly data = 1-month lag, weekly = 1-week lag.
This is a hard architectural invariant documented in ARCHITECTURE.md — do not
move the shift to any other layer.

### weights sum to 1.0 per row regardless of num_assets
When `num_assets > 1`, weight is distributed equally across filled slots.
Example: `num_assets=2`, both slots filled → each asset gets 0.5.
If only one slot is filled (the other is NaN), that asset gets 1.0.
Unfilled slots do not receive weight and do not appear in the weights DataFrame.

### Warmup rows pass through as NaN weights
Warmup rows arrive from DecisionData with NaN final_assets. The Allocation
layer propagates these as NaN rows in `weights` and `chosen_assets`. Truncation
is still the Simulation layer's job — do not truncate here.

### No resampling here
`DecisionData` is already indexed at `trading_frequency` dates. The Allocation
layer never resamples.

### No computation here beyond shift and weight distribution
This layer does not touch prices, returns, or indicators. It only reorganises
the confirmed Decision layer output into the weight format the Simulation layer
needs. Any future features that require price data (e.g. dynamic position sizing)
belong in the Decision layer or a new layer, not here.

---

## Decisions — OPEN (must be resolved in kickoff discussion)

### 1. weights DataFrame column set — which tickers appear?

`AllocationSeries.weights` is `date × ticker`. The question is which tickers
appear as columns.

Options:
- **(a) Union of all possible tickers** — every ticker that could ever be held
  (all offensive + all defensive tickers). Rows have many zeros/NaNs for
  tickers not held in a given period.
- **(b) Only tickers actually held at some point** — the column set is derived
  from the full history of `final_assets`. Tighter, but requires a scan pass
  before building the DataFrame.
- **(c) Sparse: only the ticker(s) held in each period** — variable column set
  per row, which doesn't work for a rectangular DataFrame.

Option (a) is the cleanest for the Simulation layer, which needs to align
weights against a price DataFrame with a fixed column set. What is the
preferred approach?

### 2. Cash representation in weights

When the Decision layer eventually emits a `TIMEOUT` (cash) decision, the
portfolio holds cash. Cash is not a normal asset — it has no price return to
apply in Simulation.

Two questions:
- Does cash appear as a column in `weights` (e.g. `weights["CASH"] = 1.0`),
  or is it represented as a row that sums to 0.0 (no assets held)?
- The `risk_free_ticker` (`model.risk_free_ticker.ticker`, typically "CASH")
  is the natural candidate for the cash column. Should the Allocation layer
  use it by name, or should there be a sentinel value?

Note: TIMEOUT is deferred in the current Decision layer, so cash handling is
not needed for the first build pass. But the weights schema needs to be decided
now since it affects the Simulation layer's price alignment logic.

### 3. signal_period audit trail — what exactly is the value?

`AllocationSeries.signal_period` is specified as `date → date` — the date of
the signal that drove the weight in this period.

After `shift(1)`, `weights[t]` is driven by `decisions[t-1]`. So
`signal_period[t]` should be the index date of the decision that was shifted
forward, i.e. `decisions.index[t-1]`.

Confirm this interpretation: `signal_period` is simply the shifted index of
`DecisionData` — the date on which the confirmed recommendation was made.

### 4. possession in AllocationSeries — source of truth

`AllocationSeries.possession` is `date → "offensive"|"defensive"|"cash"`.
After `shift(1)`, this is the confirmed possession state from the prior period.

This should be derived directly from `DecisionData.final_possession.shift(1)`.
Confirm, or is there additional logic needed (e.g. NaN handling for the first
period after shift)?

### 5. chosen_assets — mirrors final_assets after shift?

`AllocationSeries.chosen_assets` is `date × slot`. This should simply be
`DecisionData.final_assets.shift(1)` — the confirmed asset selections from the
prior period, now being executed.

Column names: carry forward `final_asset_1..N` from DecisionData, or rename
to something else in AllocationSeries? The ARCHITECTURE.md spec says
`date × slot (up to num_assets)` but doesn't specify column names.

### 6. First period after shift — NaN row or drop?

After `shift(1)`, the first row of `weights`, `possession`, and `chosen_assets`
will be NaN (there is no prior period to shift from). This row is effectively
part of the warmup.

Options:
- **(a) Leave it as NaN** — consistent with the warmup pass-through pattern
  used by all upstream layers. Simulation truncates.
- **(b) Drop it** — the Allocation layer is the one creating this NaN row
  (it didn't come from upstream), so arguably it should clean up after itself.

Recommendation: (a), consistent with the single-truncation-point invariant.
The Simulation layer already knows warmup rows exist and truncates them all at
once. Adding a second truncation point here complicates the audit trail.
Confirm?

---

## Contract Note — DecisionData in contracts.py

The current `contracts.py` in the repo still has the **pre-session** version
of `DecisionData` (without `final_possession`). The updated version from this
session added `final_possession: pd.Series` as the third field. Make sure
`contracts.py` is updated before implementing the Allocation layer, since
`AllocationLayer.compute()` will consume `DecisionData.final_possession`
directly.

Current (repo):
```python
@dataclass
class DecisionData:
    decisions:         pd.DataFrame
    final_assets:      pd.DataFrame
    trading_frequency: str
```

Required (post-session):
```python
@dataclass
class DecisionData:
    decisions:         pd.DataFrame
    final_assets:      pd.DataFrame
    final_possession:  pd.Series      # date → "offensive"|"defensive"|NaN
    trading_frequency: str
```

---

## Files to Create

```
src/tassall/allocation/allocation.py    ← AllocationLayer class (entry point)
tests/allocation/test_allocation.py     ← test suite
```

`allocation/__init__.py` should already exist as a stub.

---

## Orchestrator Change Required

The orchestrator currently ends at:
```python
decisions = self.decision_layer.compute(signals, config)
```

It will need:
```python
self.allocation_layer = AllocationLayer()   # in __init__

allocation = self.allocation_layer.compute(decisions, config)   # in run()
```

`AllocationSeries` should be added to the debug Excel dump with sheets:
- `alloc_weights` — `AllocationSeries.weights`
- `alloc_possession` — `AllocationSeries.possession` as single-column DataFrame
- `alloc_assets` — `AllocationSeries.chosen_assets`
- `alloc_signal_period` — `AllocationSeries.signal_period` as single-column DataFrame

---

## Patterns to Follow

Mirror the Decision layer's structure exactly:

- `AllocationLayer` class with a single `compute(decisions, model)` method
- Internal helpers as module-level functions for testability
- DEBUG logging via `logging.getLogger("tassall.allocation")`
- No dataclasses defined in this layer — all imports from `tassall.contracts`
- `allocation/__init__.py` exports `AllocationLayer`
- List comprehensions rather than `np.where` for any mixed-type column
  construction (NumPy 2.x `DTypePromotionError` avoidance — see DECISIONS.md)

---

## Test Structure to Follow

Mirror `tests/decisions/test_decisions.py`:

- One class per logical group:
  `TestShift`, `TestWeightDistribution`, `TestNaNPassthrough`,
  `TestMultiAsset`, `TestAuditTrail`, `TestEdgeCases`
- Build minimal synthetic `DecisionData` in test helpers — do not call
  `DecisionLayer` from allocation tests (unit test boundary)
- Use `np.allclose()` for float comparisons, never `pytest.approx` on Series
- Use label-based NaN injection, not position-based

---

## Verification Target

When the Allocation layer is wired into `orchestrator.py`, running TDM should
produce `AllocationSeries` where:
- `weights` has exactly one non-zero column per row (num_assets=1 for TDM)
- Every non-warmup row sums to exactly 1.0
- The first non-NaN weight row is driven by the first non-NaN Decision row
  (i.e. the shift is exactly 1 period)
- `possession` matches the prior period's `final_possession` from DecisionData

The primary verification target remains matching PortfolioVisualizer's
historical signals for TDM.

---

## What NOT to Do

- Do not apply `shift(1)` anywhere other than this layer
- Do not truncate warmup rows — that is the Simulation layer's job
- Do not resample anything
- Do not define any dataclasses — import from `tassall.contracts`
- Do not touch prices or returns — this layer has no access to PriceData
- Do not implement cash/TIMEOUT handling beyond what is needed to not crash
  (TIMEOUT is still deferred in the Decision layer)