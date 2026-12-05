# Allocation Layer

**Pipeline position:** Consumes `DecisionData` + `Model`, produces `AllocationSeries`
**Status:** Built ✓
**Entry point:** `src/tassall/allocation/allocation.py` — `AllocationLayer` class
**Output contract:** `AllocationSeries` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-14

---

## Responsibility

"Field Execution": convert confirmed decisions into portfolio weights. This
layer owns and applies the **single `shift(1)`** that prevents look-ahead
bias for the entire pipeline — `weights[t]` is always and provably driven by
`decisions[t-1]`. No other layer touches the shift; this ownership is
absolute.

**Invocation:** TAA strategies (`XDM`, `BAA`) via `TAABaseStrategy`.
Buy-and-hold strategies **bypass this layer entirely** — it computes equal
weights only and has no target-weight concept; `buy_and_hold.py` builds its
own constant/target-weight `AllocationSeries` (with no shift — there is no
signal-driven decision to lag).

**Not this layer's job:** resampling (input is already at
`trading_frequency`), touching prices or returns, truncating warmup rows
(Simulation's single truncation point).

---

## Files

```
src/tassall/allocation/
    __init__.py
    allocation.py    ← AllocationLayer entry point + shift/weight helpers
```

---

## Contracts

### Input

- **`DecisionData`** — defined in `contracts.py`; producing behavior in
  `decisions.md`. Properties relied on: `final_assets`
  (`final_asset_1..max_asset_slots`, object dtype, ticker strings / None /
  NaN), `universe_assets` (offensive `next_asset_1..num_assets` and defensive
  `next_asset_1..num_defensive_assets` frames),
  `final_possession`, and their shared trading-frequency index.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. Fields read: `offensive_tickers`, `defensive_tickers`,
  `risk_free_ticker` (they define the weights column set); `num_assets`
  appears in debug logging only — weights derive from the count of
  *filled* slots, not from `num_assets`.

### Output

**`AllocationSeries`** — canonical definition, the fixed-column-set /
sums-to-1.0 / equal-weight-across-filled-slots semantics, and the
shift-vs-no-shift producer distinction live in the class docstring in
`src/tassall/contracts.py`.

---

## Pipeline — `AllocationLayer.compute(decisions, model)`

1. **`shift(1)`** applied to `final_assets`, every frame in
   `universe_assets`, and `final_possession`; the first row becomes NaN
   (nothing to shift from - a warmup row). The shifted universe frames are
   exposed as `chosen_universe_assets` with every sleeve's configured slots
   intact. `chosen_assets` retains the merged `max_asset_slots` width.
2. **`signal_period` audit series** — `index.to_series().shift(1)`:
   for each period, the decision date whose recommendation drove that
   period's weights (`NaT` on the first row).
3. **Fixed ticker column set** — offensive tickers (config order), then
   defensive (config order), then `risk_free_ticker`, deduplicated. The
   benchmark ticker is excluded — it is never held. The column set is
   constant across all rows regardless of what's held.
4. **Weights** from the shifted `chosen_assets`, per row:
   - all slots empty/NaN (warmup) → whole row NaN;
   - otherwise each filled slot's ticker gets `1.0 / n_filled`; every other
     column gets `0.0`; the row sums to exactly 1.0. **Unfilled slots do
     not redirect weight to cash** — weight concentrates in what was
     actually selected. A ticker occupying k slots accumulates `k / n_filled`
     (slots add rather than overwrite — 2026-07-18 fix; previously a
     duplicate would have silently produced a row summing below 1.0).
     Since #337, loaded and overridden models select distinct tickers per
     sleeve. The k/n rule still applies to directly supplied slots.
   - A chosen ticker missing from the column set logs a WARNING and its
     weight is deliberately dropped (the row will not sum to 1.0) —
     surfacing the upstream model/decision inconsistency instead of
     silently renormalizing over it.

---

## shift(1) — The Look-Ahead Invariant

- Signal output is an end-of-period recommendation for the **next** period;
  Decision confirms it, still unshifted.
- Allocation applies the one-period lag, once, to the model decision and both
  always-invested universe sleeve picks.
- The shift is frequency-relative: monthly data → one-month lag, weekly →
  one-week lag (it's a positional `shift(1)` on the trading-frequency index).
- Downstream: Simulation dots `weights[t]` against period-`t` returns, so
  every held return is earned by a decision made with only prior-period
  information.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there) plus decisions
that so far live only in code:

- **`shift(1)` owned exclusively here** — one auditable point of look-ahead
  prevention for the whole pipeline (core architecture decision).
- **Both universe sleeves shift here too** - Simulation and Presentation read
  `chosen_universe_assets`; neither reaches back to unshifted Signal picks.
- **Equal weight across filled slots only** — no cash remainder for
  unfilled slots; fewer available assets means more concentration, not a
  defensive drift. (The old layer doc claimed remainder-to-cash; the code
  has never done that.)
- **Fixed weights column set, benchmark excluded** — offensive + defensive
  + risk-free, stable across every row; downstream consumers never see a
  ragged column set.
- **Risk-free is in the column set today, unused today** — reserved for the
  Decision layer's future TIMEOUT/"cash" output, which will flow through
  this layer without any translation.
- **Warmup rows propagate as NaN** — truncation happens once, in
  Simulation; this layer never drops rows.
- **Inconsistent ticker = lost weight + WARNING, not renormalization** —
  a row that doesn't sum to 1.0 is a deliberate tripwire for upstream
  config/decision bugs.
- **B&H strategies bypass this layer** — it has no target-weight concept;
  portfolio target weights and drift live in `buy_and_hold.py`.
- **List-comprehension construction (NumPy 2.x)** — same
  `DTypePromotionError` avoidance pattern as Signal/Decision layers.

---

## Debugging

Shifted assets, possession, signal_period, column set, and weights head all
log at DEBUG via `logging.getLogger("tassall.allocation")` — enable with the
CLI `--debug` flag.
