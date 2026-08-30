# Decision Layer

**Pipeline position:** Consumes `SignalData` + `Model`, produces `DecisionData`
**Status:** Built ✓ — as a deliberate confirmed pass-through; all override logic deferred
**Entry point:** `src/tassall/decisions/decisions.py` — `DecisionLayer` class
**Output contract:** `DecisionData` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-14

---

## Responsibility

The "sideline coach": check field conditions against the Signal layer's
recommended play, then confirm it or call an audible. Owns `DecisionReason`
and the per-period audit trail.

**Current state — confirmed pass-through.** Every non-warmup Signal
recommendation is confirmed as `BEST_ASSET` with `overridden=False`. This is
a deliberate first build: it establishes the `DecisionData` contract for
Allocation/Simulation without blocking end-to-end verification. The override
logic below is deferred, not missing by accident.

**Invocation:** TAA strategies (`XDM`, `BAA`) via `TAABaseStrategy`.
Buy-and-hold strategies bypass this layer and construct a minimal stub
`DecisionData` in `buy_and_hold.py` (all periods held, `offensive`).

**Consumers:** Allocation (drives weights), and Presentation's three signal
tabs (reads `final_possession`, `final_assets`, and `universe_assets` as the
unshifted Signal columns).

---

## Files

```
src/tassall/decisions/
    __init__.py
    decisions.py    ← DecisionLayer entry point + pass-through helpers
    reasons.py      ← re-export shim only; DecisionReason lives in contracts.py
```

---

## Contracts

### Input

- **`SignalData`** — defined in `contracts.py`; producing behavior in
  `signals.md`. Properties relied on: the `"possession"` frame's
  `next_possession` column, and the `"offensive"`/`"defensive"` frames'
  `next_asset_1..N` columns, all on the same trading-frequency index.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. Fields read today: `num_assets` only. (The signature
  deliberately takes the whole `Model` so deferred override logic can add
  threshold fields without a signature change.)

### Output

This layer owns three types — canonical definitions and semantics
(string-enum storage, pass-through state, schema roles) live in their
docstrings in `src/tassall/contracts.py`:

- **`DecisionData`** - the output contract. `universe_assets` carries copies
  of both unshifted offensive and defensive `next_asset_1..N` frames so
  Allocation can lag the always-invested reference sleeves without reaching
  back to `SignalData`.
- **`DecisionReason`** — the six-value reason enum. Only `BEST_ASSET` is
  produced today; the other five await the deferred override logic below.
- **`PeriodDecision`** — schema documentation for the `decisions` frame's
  rows; nothing constructs instances.

---

## Pass-Through Pipeline — `DecisionLayer.compute(signals, model)`

1. Extract the `next_possession` series from `SignalData`.
2. **Build the decisions audit frame** — per period: NaN possession (warmup
   / data gap) → NaN across all columns; otherwise
   `signal_reason = final_reason = "best_asset"`, `overridden = False`,
   `override_cause = None`.
3. **Build `final_assets`** by mirroring Signal selections with vectorized,
   pd.NA-safe possession masks: offensive stance copies the offensive universe's
   `next_asset_1..N`, defensive copies defensive. Only dates present in the
   matching source frame are assigned, preserving source `None` / NaN cells
   verbatim; NaN stance or an absent source date leaves actual `None` slots. An
   unrecognized possession value is treated as NaN with an aggregated WARNING
   that retains each offending date and value (defensive-in-depth; Signal
   shouldn't produce one).
4. Copy both offensive and defensive `next_asset_1..N` frames into
   `universe_assets` unchanged. Both frames are retained regardless of the
   confirmed possession because the reference sleeves are always invested.
5. Carry `next_possession` through unchanged as `final_possession`.

No shifting here — outputs remain end-of-period recommendations for the
next period; `shift(1)` is applied once, in Allocation.

---

## Deferred Override Logic

Explicitly deferred pending a dedicated decision-flags design session
(see `docs/decisions/2026-03.md` [2026-03] Decision Layer — Pass-Through):

- **Gate 2** — each selected offensive asset individually vs. the risk-free
  score (Signal deliberately does not do this).
- **Asset drawdown threshold** → `SUBSTITUTION`. (No threshold field exists
  on `Model` today — `asset_drawdown_threshold` sits commented-out in
  `defaults.ini`; reintroducing it is part of this work.)
- **Model drawdown threshold** → `TIMEOUT` — requires this layer to maintain
  running portfolio state independently of Simulation.
- **AUDIBLE / TURNOVER / PUNT** — transition-period overrides.
- **Decision flags** — per-period override trace parameters in config.
- **DecisionProfile** — decision switches/levers defined separately from the
  model, so one model can run multiple ways without duplicate INI sections;
  would be passed alongside `Model` to this layer.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there):

- **Confirmed pass-through as the first build** — establishes the contract
  and unblocks end-to-end TDM/ADM verification; override logic gets its own
  design session rather than being improvised.
- **Signature is `(SignalData, Model)` now, by design** — deferred override
  logic will need model thresholds; taking `Model` from day one avoids a
  breaking signature change later.
- **`final_possession` added to the contract** — Allocation and Presentation
  need the confirmed stance without re-deriving it from Signal output.
- **String enum values, object dtype in the `decisions` frame** — values
  like `"best_asset"` rather than enum members; NaN-compatible and
  serialization-friendly.
- **`DecisionReason` is entirely this layer's concern** — Signal produces
  none; the enum lives in `contracts.py` per the single-contracts-file rule,
  with `reasons.py` kept only as an import convenience.
- **Object-dtype construction (NumPy 2.x)** — same `DTypePromotionError`
  avoidance as the Signal layer: build columns as Python lists, construct
  `pd.Series(..., dtype=object)`.
- **Object-array construction for `final_assets`** — initialize from a
  full-width NumPy object array containing actual `None` values, then assign only
  present-date stance rows. Scalar-`None` DataFrame construction is not
  equivalent because pandas fills those cells with NaN.

---

## Debugging

Head of the possession series, decisions frame, and final assets logs at
DEBUG via `logging.getLogger("tassall.decisions")` — enable with the CLI
`--debug` flag.
