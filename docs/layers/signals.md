# Signal Layer

**Pipeline position:** Consumes `IndicatorData` + `Model`, produces `SignalData`
**Status:** Built ✓
**Entry point:** `src/tassall/signals/signals.py` — `SignalLayer` class
**Output contract:** `SignalData` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-10

---

## Responsibility

Apply strategy rules mechanically to indicator scores: determine possession
stance (Gate 1) and select the top-N offensive and defensive assets. This
layer is the "playbook" — pure rules, no overrides, no state, no shifting.
Scores are not carried forward; they stay in `IndicatorData` (on
`BacktestResult`) and are joined at presentation time.

**Invocation:** TAA strategies (`XDM`, `BAA`) via `TAABaseStrategy`.
Buy-and-hold strategies bypass this layer and construct a minimal stub
`SignalData` (empty per-universe frames) in `buy_and_hold.py`.

**Not this layer's job:** Gate 2 (each selected offensive asset individually
vs. rf) — Decision layer. `shift(1)` — Allocation layer. `DecisionReason` —
entirely a Decision layer concern; Signal produces none.

---

## Files

```
src/tassall/signals/
    __init__.py
    signals.py    ← SignalLayer entry point + Gate 1 / top-N helpers
```

---

## Contracts

### Input

- **`IndicatorData`** — defined in `contracts.py`; producing behavior in
  `indicators.md`. Properties relied on: the `lbp_score` MultiIndex level
  (extracted via `.xs("lbp_score", axis=1, level="indicator")`); index
  already at `trading_frequency`; NaN score = ineligible. A flat
  (non-MultiIndex) frame — the missing-`indicators: LBP` misconfiguration —
  crashes here with `TypeError: Index must be a MultiIndex`.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. Fields read: `taa_config` (`possession_mode`,
  `possession_breadth_threshold`, `lbp(universe).weighting`),
  `possession_tickers` / `offensive_tickers`, `risk_free_ticker`,
  `num_assets`, `num_defensive_assets`, `start_date` (warmup-vs-live logging
  only).

### Output

**`SignalData`** — canonical definition, per-universe frame shapes, and the
next-period selection semantics live in the class docstring in
`src/tassall/contracts.py`.

When the period-loss screen is active, Signal ranks offensive scores once at
the greater of the configured slot count and the number of score columns.
The leading slots supply the ordinary offensive pick. `offensive_ranking`
carries the complete stable ordering, and `offensive_period_returns` carries
the matching ticker returns to Decision. Both optional frames default to
`None`. NaN scores remain unranked and a live all-NaN row is logged once.

`possession_winners` is the Signal-owned boolean audit frame for Gate 1, on
the same index as the possession stance. In ABSOLUTE mode its deduplicated
columns contain risk-free first and then the possession assets: beating assets
are True on offensive rows, while risk-free is True on defensive rows only
when its score was available. Missing-rf and all-NaN rows have no winner. In
BREADTH mode the columns contain possession assets only; positive-momentum
contributors are True on offensive rows, and every defensive or NaN row is
all False. Buy-and-hold stubs leave the field as `None`.

---

## Compute Pipeline — `SignalLayer.compute(indicators, model)`

Answers three questions per rebalance period, one per universe:

1. **POSSESSION** — offensive or defensive stance? (Gate 1, below)
2. **OFFENSIVE** — if offensive, which top-T assets?
3. **DEFENSIVE** — if defensive, which top-TD assets?

All output is an end-of-period recommendation for the **next** period. The
full input index is always preserved — warmup rows and data gaps produce NaN
rows, never dropped rows.

---

## Gate 1 — Possession

The possession asset set is `model.possession_tickers` if non-empty,
otherwise `model.offensive_tickers` (derived-possession case). The listed
tickers are **substituted into the comparison** — they are not ranked among
themselves.

**`ABSOLUTE` mode** (default — TDM/ADM style): compare each possession
asset's `lbp_score` against the risk-free ticker's `lbp_score`.

- PERF: any `asset_score > rf_score` → `"offensive"`
- RANK: any `asset_score < rf_score` → `"offensive"` (lower = better)
- **Strict inequality** — an asset exactly equal to rf does not count;
  all assets failing → `"defensive"`.
- NaN scores count as False (an unavailable ticker cannot beat rf).

**`BREADTH` mode** (BAA/VAA style): count possession assets with
`score > 0` (positive momentum); count ≥ `possession_breadth_threshold` →
`"offensive"`, else `"defensive"`. **The risk-free score is not used at
all** in this mode. NaN scores are excluded from the count.

Both modes: an all-NaN row yields NaN possession. Rows before
`model.start_date` are warmup (logged DEBUG, expected); rows on/after it are
live-period data gaps (logged WARNING).

Expected tickers missing from `IndicatorData` columns raise `ValueError`.

---

## Asset Selection — Top-N

Per date, per universe (`_select_top_n`):

1. Drop NaN tickers (unavailable → ineligible).
2. Sort by `lbp_score` in the direction the universe's
   `LbpConfig.weighting` dictates — PERF descending (highest wins), RANK
   ascending (lowest wins). Selection is vectorized across dates with a stable
   NumPy argsort; NaN scores sort behind all valid scores in either direction.
3. Fill `next_asset_1..T` for the offensive universe, where T is
   `model.num_assets`, and `next_asset_1..TD` for the defensive universe,
   where TD is `model.num_defensive_assets`. Fewer than the configured count
   of available tickers leaves the remaining slots missing - not an error.
   The selection helper always returns full-width, object-dtype rows padded
   with `None`, even when the universe has fewer columns than its slot count.

All-NaN row → all slots missing (`None` before DataFrame inference; warmup
DEBUG / live WARNING, as above).
Stable sorting makes tie order deterministic, but slot order among tied scores
is not a contract; at a cutoff tie, the admitted member set is not a contract.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there):

- **Gate 1 / Gate 2 separation** — Signal owns only the stance decision;
  whether each selected offensive asset individually beats rf is checked
  later, by the Decision layer. Signal picks top-N purely by score.
- **Possession derived from offensive when `possession_tickers` empty** —
  stay offensive as long as at least one offensive asset beats rf.
- **Strict inequality, equal-score goes defensive** — deliberate
  conservative tie handling in ABSOLUTE mode.
- **`possession_mode` on `TaaConfig`** — `ABSOLUTE` (rf-relative) vs
  `BREADTH` (zero-relative count with threshold, default 1); parsed by
  Model Store, consumed here.
- **Full index preserved; per-row NaN exclusion** — warmup and gap rows
  produce NaN outputs with logging, never shortened frames.
- **`SignalData` carries selections and possession winner identity** — scores
  stay in `IndicatorData`; no decision log here (the period decision audit
  trail is the Decision layer's output).
- **No shifting in this layer** — look-ahead prevention is applied once, in
  Allocation.
- **Object-dtype Series construction (NumPy 2.x)** — `np.where` mixing
  float NaN with str raises `DTypePromotionError`; possession/selection
  columns are built as object-dtype Series to hold both.
- **Sort direction comes from `LbpConfig.weighting` per universe** —
  Signal never knows how the score was computed, only which direction wins.

---

## Debugging

Head/tail of each universe's signal frame logs at DEBUG via
`logging.getLogger("tassall.signals")` — enable with the CLI `--debug` flag.
