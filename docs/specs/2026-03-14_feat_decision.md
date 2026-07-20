# Decision Layer — Session Handoff
# TASSALL / 2026-03

---

## Context

The Signal layer is complete and tested (248 tests passing). The Orchestrator
is wired through `signal_layer.compute()`. The Decision layer is the next layer
to implement.

Read `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`, and `docs/AGENTS.md` in full
before writing any code. The decisions marked **FINAL** below are closed —
do not re-open them. The decisions marked **OPEN** must be resolved in the
kickoff discussion before any code is written.

---

## What the Decision Layer Does

The Decision layer is the **"Sideline"**. It consumes `SignalData` and `Model`,
checks real-world field conditions against the Signal layer's mechanical
recommendations, and either confirms or overrides them.

The Signal layer always makes the clean, unambiguous, by-the-book pick. The
Decision layer asks: "Given what the playbook says, is there any reason to do
something different right now?"

It produces `DecisionData` — the final confirmed asset selections plus a full
audit trail of what was recommended, what was chosen, and why.

---

## Inputs and Outputs

**Consumes:** `SignalData`, `Model`
**Produces:** `DecisionData`

```python
# SignalData structure reminder:
signal_data.by_universe["possession"]   # DataFrame, column "next_possession"
                                        # values: "offensive" | "defensive" | NaN
signal_data.by_universe["offensive"]   # DataFrame, columns "next_asset_1".."next_asset_N"
                                        # values: ticker string | NaN (slot unfilled)
signal_data.by_universe["defensive"]   # DataFrame, columns "next_asset_1".."next_asset_N"
signal_data.trading_frequency          # str, e.g. "ME"

# Model fields relevant to this layer:
model.asset_drawdown_threshold          # float, 0.0 = disabled
model.num_assets                        # int
model.risk_free_ticker                  # TickerConfig
```

```python
@dataclass
class PeriodDecision:
    signal_reason:  DecisionReason    # what Signal recommended
    final_reason:   DecisionReason    # what Decision actually chose
    overridden:     bool              # did Decision override Signal?
    override_cause: str | None        # e.g. "asset_dd_threshold", "gate_2_fail"

@dataclass
class DecisionData:
    decisions:         pd.DataFrame   # date × PeriodDecision fields (flattened)
    final_assets:      pd.DataFrame   # date × slot (up to num_assets), ticker strings
    trading_frequency: str
```

---

## DecisionReason Enum (defined in contracts.py)

```python
class DecisionReason(Enum):
    BEST_ASSET   = "best_asset"    # clean case — Signal recommendation confirmed
    SUBSTITUTION = "substitution"  # asset DD threshold triggered; used next-ranked asset
    AUDIBLE      = "audible"       # stayed with current possession asset (override)
    PUNT         = "punt"          # fell to defensive/offensive cross
    TIMEOUT      = "timeout"       # cash
    TURNOVER     = "turnover"      # defensive → offensive cross
```

The Decision layer **owns this enum entirely**. Signal produces no `DecisionReason`.
The Decision layer pre-populates all periods as `BEST_ASSET` and overrides where
conditions warrant.

---

## Decisions — FINAL (do not re-open)

### Gate 2 belongs here
Gate 2 is the check that the Signal layer deliberately deferred: before confirming
an offensive asset selection, verify that the individual asset's lbp_score beats
the risk-free lbp_score. If Gate 1 says "offensive" but no individual offensive asset
beats rf, the Decision layer must handle this case.

This check requires access to `IndicatorData` scores — which means the Decision layer
needs `IndicatorData` passed in alongside `SignalData`. **This is a contract change**
relative to what ARCHITECTURE.md currently shows.

**FINAL:** Decision layer signature is:
```python
def compute(self, signals: SignalData, indicators: IndicatorData, model: Model) -> DecisionData:
```
`IndicatorData` is needed for Gate 2 score lookups and for any future DD-as-indicator
work. Passing it here avoids re-deriving scores from scratch.

### DecisionReason pre-population
All periods start as `BEST_ASSET`. Overrides are applied in a defined precedence order
(see Open Decisions below for the order question). The `overridden` flag and
`override_cause` string are set only when a period deviates from `BEST_ASSET`.

### No shifting here
`SignalData` already represents end-of-period recommendations for the NEXT period.
Decision layer confirms or overrides those recommendations. The index is unchanged.
`shift(1)` remains the Allocation layer's exclusive responsibility.

### No resampling here
`SignalData` is already indexed at `trading_frequency` dates. The Decision layer
never resamples.

### Model-level DD threshold operates independently of Simulation layer
The Decision layer maintains its own running portfolio state for the purpose of
computing model-level drawdown. It does NOT call into or depend on the Simulation
layer. This is intentional — the Decision layer must make decisions before simulation
runs, so it computes a simplified running balance using only the asset returns from
`PriceData` (which it needs access to — see contract note above).

**This means the Decision layer also needs `PriceData`** to look up asset returns
for the running DD calculation. Full signature:
```python
def compute(
    self,
    signals:    SignalData,
    indicators: IndicatorData,
    prices:     PriceData,
    model:      Model,
) -> DecisionData:
```

### TIMEOUT and PUNT are Decision layer concerns — deferred for now
Per the Signal layer session: `TIMEOUT` (cash fallback) and `PUNT` (no assets beat rf
→ forced defensive) are deferred until basic models are verified. They will be
implemented in this layer, but not in the first build pass. The first build targets
`BEST_ASSET` (confirmed picks) and `SUBSTITUTION` (asset DD override) only.

### Warmup rows pass through
Same pattern as Signal: Decision operates on the full window including warmup rows.
Warmup rows will have NaN selections from SignalData — Decision should propagate
those NaNs without attempting to resolve them. Truncation is still the Simulation
layer's job.

---

## Decisions — OPEN (must be resolved in kickoff discussion)

### 1. Gate 2 failure — what is the outcome?

Gate 2 fires when `next_possession == "offensive"` but no individual offensive asset
in `next_asset_1..N` has a lbp_score that beats the risk-free lbp_score.

Options:
- **(a) Fall to defensive** — treat as a `PUNT`, pick from defensive universe instead
- **(b) Stay offensive, pick best available** — Gate 1 said offense; trust it, even if
  the best offensive asset is negative
- **(c) Go to cash** — `TIMEOUT`; neither offensive nor defensive qualifies

Which outcome, and what `DecisionReason` does it emit?

### 2. Override precedence order

When multiple conditions could apply in the same period, which fires first?
Proposed order (needs confirmation):
1. All-NaN (no signal at all) → pass through NaN
2. Gate 2 fail → (outcome per #1 above)
3. Asset DD threshold → `SUBSTITUTION` (try next-ranked asset; if all fail, → ?)
4. Model DD threshold → `TIMEOUT`
5. Otherwise → `BEST_ASSET`

Is this the right order? What happens at the end of the `SUBSTITUTION` chain if all
available assets are below the DD threshold?

### 3. Asset DD threshold — what is the lookback?

`model.asset_drawdown_threshold` is a float (e.g. `-0.10`). An asset is disqualified
if its drawdown from recent peak exceeds this threshold.

"Drawdown from recent peak" requires a lookback window. Options:
- **(a) Rolling max over the full history available to date** — standard max drawdown
- **(b) Rolling max over a fixed window (e.g. 12 months)** — recency-sensitive
- **(c) Same as the LBP lookback window** — tied to the model's indicator horizon

Which definition, and is the drawdown computed from `PriceData.prices` (adj_close)
directly, or from `PriceData.returns`?

### 4. Model DD threshold — running balance calculation

The model-level DD check requires a running portfolio balance. The Decision layer
computes this independently of the Simulation layer using asset returns from `PriceData`.

Questions:
- Does the running balance use the Signal layer's `next_asset_1` pick (i.e., what
  *would* have been held per the playbook), or the Decision layer's prior confirmed
  `final_asset` (i.e., what was *actually* held after overrides)?
- Start balance: use `model.start_balance`, or normalise to 1.0?
- Is the model DD threshold a "since inception" max drawdown, or a rolling window?

### 5. `AUDIBLE`, `TURNOVER` — implement now or defer?

The enum defines these but they were not discussed in detail:
- `AUDIBLE` — "stayed with possession asset" — appears to mean: when the signal says
  to switch assets but the Decision layer overrides and keeps the current holding.
  When exactly does this fire?
- `TURNOVER` — "defensive → offensive cross" — appears to mean a transition period
  override. When exactly does this fire?

Recommend deferring both to a later session, same as `PUNT` and `TIMEOUT`. Confirm?

### 6. `decisions` DataFrame schema — flattened or nested?

`DecisionData.decisions` is specified as `date × PeriodDecision fields (flattened)`.
Proposed column names:
```
signal_reason | final_reason | overridden | override_cause
```
One row per rebalance period. All four fields per row, even for clean `BEST_ASSET`
periods (where `overridden=False` and `override_cause=None`).

Confirm this schema, or is a different structure preferred?

### 7. `final_assets` DataFrame schema

`DecisionData.final_assets` is `date × slot (up to num_assets)`. Proposed column names
mirror `SignalData`:
```
final_asset_1 | final_asset_2 | ... | final_asset_N
```

Should this also carry `final_possession` (the confirmed offensive/defensive/cash
stance), or is that derivable from `decisions` + `final_assets` at presentation time?

---

## Files to Create

```
src/tassall/decisions/decisions.py    ← DecisionLayer class (entry point)
tests/decisions/test_decisions.py     ← test suite
```

`decisions/__init__.py` and `decisions/reasons.py` should already exist as stubs.
`DecisionReason` is already defined in `contracts.py` — do not redefine it in
`reasons.py`. The `reasons.py` stub can remain empty or be removed.

---

## Orchestrator Change Required

The orchestrator currently calls:
```python
signals = self.signal_layer.compute(indicators, config)
```

It will need to pass `indicators` and `prices` to the Decision layer:
```python
decisions = self.decision_layer.compute(signals, indicators, prices, config)
```

Both `prices` and `indicators` are already in scope in the run loop. No structural
change to the orchestrator is needed beyond the additional arguments.

---

## Patterns to Follow

Mirror the Signal layer's structure exactly:

- `DecisionLayer` class with a single `compute(...)` method
- Internal helpers as module-level functions for testability
- DEBUG logging via `logging.getLogger("tassall.decisions")`
- No dataclasses defined in this layer — all imports from `tassall.contracts`
- `decisions/__init__.py` exports `DecisionLayer`

---

## Test Structure to Follow

Mirror `tests/signals/test_signals.py`:

- One class per logical group: `TestGate2`, `TestAssetDDThreshold`,
  `TestModelDDThreshold`, `TestBestAsset`, `TestNaNPassthrough`, `TestEdgeCases`
- Build minimal synthetic `SignalData` and `IndicatorData` in test helpers —
  do not call `SignalLayer` or `IndicatorLayer` from decision tests (unit tests)
- Use `np.allclose()` for float comparisons, never `pytest.approx` on Series
- Use label-based NaN injection, not position-based

---

## What NOT to Do

- Do not apply `shift(1)` anywhere in this layer
- Do not resample anything
- Do not define any dataclasses — import from `tassall.contracts`
- Do not implement `AUDIBLE` or `TURNOVER` until explicitly instructed
- Do not call into the Simulation layer for portfolio balance — compute independently
- Do not implement DD-as-indicator (drawdown.py is still reserved)

---

## Verification Target

When the Decision layer is wired into `orchestrator.py`, running a reference model
(TDM) should produce `DecisionData` where:
- The vast majority of periods show `BEST_ASSET` (no overrides for a clean model)
- Any periods where `asset_drawdown_threshold` is set show the correct
  `SUBSTITUTION` overrides, matching the prior `xdm_strategy.py` output
- The possession column matches the Signal layer's `next_possession` output
  (Decision should not change possession in the basic case)

The primary verification target remains matching PortfolioVisualizer's historical
signals for TDM.