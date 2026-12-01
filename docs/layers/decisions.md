# Decision Layer

**Pipeline position:** Consumes `SignalData` + `Model`, produces `DecisionData`
**Status:** Built - offensive period-loss screen and membership fallback
**Entry point:** `src/tassall/decisions/decisions.py` — `DecisionLayer` class
**Output contract:** `DecisionData` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-12-01

---

## Responsibility

The "sideline coach": check field conditions against the Signal layer's
recommended play, then confirm it or call an audible. Owns `DecisionReason`
and the per-period audit trail.

Decision normally confirms the Signal picks. A configured period-loss screen can
replace offensive picks. The membership fallback can change possession when
an offensive selection is empty and defensive assets are available.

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
    decisions.py    ← DecisionLayer entry point, screen and audit helpers
    reasons.py      ← re-export shim only; DecisionReason lives in contracts.py
```

---

## Contracts

### Input

- **`SignalData`** — defined in `contracts.py`; producing behavior in
  `signals.md`. Properties relied on: the `"possession"` frame's
  `next_possession` column, and the `"offensive"`/`"defensive"` frames'
  per-sleeve `next_asset` columns. Each sleeve keeps its own score grid.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. Decision reads the slot counts, membership, and
  `period_loss_threshold`. Screened runs also consume the offensive ranking and
  period returns carried by Signal.

### Output

This layer owns three types — canonical definitions and semantics
(string-enum storage, pass-through state, schema roles) live in their
docstrings in `src/tassall/contracts.py`:

- **`DecisionData`** - the output contract. `universe_assets` carries the confirmed
  unshifted offensive and defensive frames at their distinct
  `num_assets` and `num_defensive_assets` widths so
  Allocation can lag the always-invested reference sleeves without reaching
  back to `SignalData`.
- **`DecisionReason`** — the six-value reason enum. `BEST_ASSET` is normal;
  substitutions emit `SUBSTITUTION` and the empty-offensive fallback emits `PUNT`.
- **`PeriodDecision`** — schema documentation for the `decisions` frame's
  rows; nothing constructs instances.

---

## Decision Pipeline - `DecisionLayer.compute(signals, model)`

1. Extract the `next_possession` series from `SignalData`.
2. Evaluate the membership fallback on the original offensive and defensive
   slots: detect offensive rows with no offensive selection and an available
   defensive selection, flip confirmed possession to defensive, and emit one
   count/first/last warning.
3. **Build the decisions audit frame** - warmup remains NaN; normal rows are
   `best_asset`; fallback rows record `final_reason=punt`, `overridden=True`,
   and `override_cause=no_eligible_offensive`.
4. **Screen the offensive sleeve**, when `period_loss_threshold` is set, on
   every row including defensive-possession rows (see "Period-loss screen"
   below). Offensive-possession rows whose held names changed are rewritten in
   the audit frame as `final_reason=substitution`, `overridden=True`,
   `override_cause=period_loss_screen`, and one INFO line summarizes them.
5. **Build `final_assets`** with vectorized, pd.NA-safe possession masks:
   offensive stance copies the confirmed (screened, when configured) offensive
   sleeve's leading `num_assets` slots, while defensive stance copies the
   defensive universe into the leading `num_defensive_assets` slots. The
   output is `max_asset_slots` wide and unused trailing slots remain `None`.
   Only dates present in the matching source frame are assigned, preserving
   source `None` / NaN cells verbatim; NaN stance or an absent source date
   leaves actual `None` slots. An unrecognized possession value is treated as
   NaN with an aggregated WARNING that retains each offending date and value
   (defensive-in-depth; Signal shouldn't produce one).
6. Store both confirmed sleeves in `universe_assets`: the screened offensive
   frame (or a copy of the Signal frame when no screen is configured) and a
   copy of the defensive frame. Both are retained regardless of the confirmed
   possession because the reference sleeves are always invested.
7. Carry the confirmed possession through as `final_possession`.

No shifting here - outputs remain end-of-period recommendations for the
next period; `shift(1)` is applied once, in Allocation.

## Deferred Override Logic

Explicitly deferred pending a dedicated decision-flags design session
(see `docs/decisions/2026-03.md` [2026-03] Decision Layer — Pass-Through):

- **Gate 2** — each selected offensive asset individually vs. the risk-free
  score (Signal deliberately does not do this).
- **Asset drawdown threshold** remains deferred. The placeholder in `defaults.ini` is reserved for that work.
- **Model drawdown threshold** → `TIMEOUT` — requires this layer to maintain
  running portfolio state independently of Simulation.
- **AUDIBLE / TURNOVER / PUNT** — transition-period overrides.
- **Decision flags** — per-period override trace parameters in config.
- **DecisionProfile** — decision switches/levers defined separately from the
  model, so one model can run multiple ways without duplicate INI sections;
  would be passed alongside `Model` to this layer.

---

## Layer Decisions

### Period-loss screen (#335)

On each row, place candidates with a return above the loss limit first,
preserving rank within each group. A missing return passes. Equality fails
with a tolerance of 1e-9 in decimal return units. Fill the configured slots
from that ordering. If too few candidates pass, the best-ranked failures fill
the remaining slots. An all-failed row therefore keeps the original picks.

`offensive_screen` records the original and screened slots, the failed names
skipped before the last held eligible candidate (`screened_out`), and failures
still held (`failed_held`). The audit follows the possession index. A change
of held names during offensive possession records `overridden=True` and
`override_cause=period_loss_screen`. One INFO message summarizes those dates.
A same-set reorder retains the same model weights, while the Offensive
reference curve follows the new slot 1.

### Empty-offensive fallback (#199)

Scoped to membership models (any universe ticker carrying membership
windows). When a membership model's possession is
offensive but every offensive slot is empty and at least one defensive slot
is filled, Decision mirrors the defensive slots and changes final possession
to defensive. The audit row retains `signal_reason=best_asset`
and records `final_reason=punt`, `overridden=True`, and
`override_cause=no_eligible_offensive`. The period-loss screen preserves the number of filled slots.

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
