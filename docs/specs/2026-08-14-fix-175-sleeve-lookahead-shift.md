# Fix look-ahead bias and mislabeling in the Offensive/Defensive reference sleeves (#175)

**Type:** fix - the Offensive/Defensive reference tabs report unrealizable, mislabeled results; make them realizable and label them from the same shifted source.
**Files:** `src/tassall/contracts.py`, `src/tassall/decisions/decisions.py`, `src/tassall/allocation/allocation.py`, `src/tassall/simulation/simulation.py`, `src/tassall/presentation/excel.py`, plus tests and layer docs (see Files).
**Branch:** fix/sleeve-lookahead-shift  (this PR closes #175)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Excel report's `Offensive` and `Defensive` universe reference tabs are
diagnostic always-invested sleeves: each period they show the return of that
universe's #1 Signal pick, ignoring actual possession stance. Today both tabs are
wrong in two combining ways:

1. **Look-ahead in the sleeve return (serious).** `simulation/simulation.py`
   `_compute_all_period_returns` (`simulation/simulation.py:856-865`) looks up
   `signals.by_universe["offensive"|"defensive"]["next_asset_1"]` against the SAME
   period's return via `_lookup_per_period_returns`. `next_asset_1[t]` is the pick
   made with data through period t, intended to be held in period t+1, but it earns
   period t's return. The model column avoids this because Allocation applies
   `shift(1)`; these sleeve columns are built straight from the Signal layer and
   skip it. Proof (1987-03): the model held SCZ (the Feb-28 pick, correctly shifted)
   for 4.35%, but the offensive sleeve shows 27.45%, which is VGPMX's March return,
   and VGPMX is `next_asset_1` at Mar-31 (chosen with March's own data). This is the
   fictional 56% CAGR / 18.96 UPI sleeve seen on MJS-Great-Eight. The defensive
   sleeve has the same bug but it is nearly invisible because TLT/BIL have low return
   dispersion.

2. **Wrong ticker label (cosmetic).** `presentation/excel.py`
   `_resolve_ticker_series` (`presentation/excel.py:1196-1198`) labels the universe
   tabs with `result.allocations.chosen_assets["final_asset_1"]` (the model's
   actually-held, post-shift asset), so defensive picks (BIL, TLT) appear on the
   Offensive tab. The tab pairs the offensive sleeve's Return column with the
   model's realized-holding Ticker column — two unrelated series.

The fix makes the sleeves realizable — hold the prior period's pick, mirroring the
model's `shift(1)` — and labels each tab from that same shifted pick, so the Return
column and the Ticker column share one provable source. The always-invested
diagnostic itself is preserved; only its correctness is fixed.

## Scope

**In scope**

- Thread the per-universe offensive AND defensive picks through `DecisionData` (new
  field) as an unshifted pass-through of `SignalData.by_universe`.
- Apply `shift(1)` to those picks in the Allocation layer and expose them on
  `AllocationSeries` (new field). Allocation remains the single `shift(1)` site.
- Simulation builds the `COL_KEY_OFFENSIVE`/`COL_KEY_DEFENSIVE` sleeve returns from
  the shifted picks on `AllocationSeries` (its immediate neighbor) and STOPS reading
  `SignalData.by_universe` for them — removing the current cross-layer reach.
- Presentation labels the Offensive/Defensive tabs from the same `AllocationSeries`
  field. The Model tab's Ticker column is unchanged.
- A look-ahead regression test that pins the sleeve return to the prior-period pick.

**Out of scope**

- Any change to the model's own results/return path (`COL_KEY_MODEL`), which is
  already correct.
- Any change to the Signal layer's `next_asset_1` semantics or `SignalData.by_universe`.
- Removing the always-invested reference diagnostic itself.
- The `possession` universe frame in `by_universe` (only `offensive`/`defensive`
  carry asset picks; the sleeves are asset sleeves).

## Design

Two hard architectural rules are both honored by threading the data through the
layers rather than reaching for it:

- `shift(1)` is applied only in the Allocation layer (single look-ahead-prevention
  point; `allocation/allocation.py` docstring + `docs/ARCHITECTURE.md`).
- Layers consume only the contract from their immediate neighbor above; no reaching
  across or skipping.

A Simulation-side `.shift(1)` was considered and rejected in `/review-issue`: it
would create a second shift site AND entrench an existing defect (Simulation reaching
back past Decision into `signals.by_universe`). Declining it is deliberate — see the
DECISIONS addendum on close.

### New contract fields (owner-approved)

Reuse the existing `by_universe` dict idiom rather than inventing a flat shape.

- **`DecisionData.universe_assets: dict[str, pd.DataFrame]`** — keyed `"offensive"`
  and `"defensive"`; each frame is date × `next_asset_1..N`, object dtype,
  ticker-string-or-NaN, on the full trading_frequency index (same index/window as
  `SignalData.by_universe` and `final_assets`). It is an **unshifted pass-through**
  of the two asset universes from `SignalData.by_universe`. Unlike `final_assets`
  (only the confirmed possession's picks, columns `final_asset_1..N`), this carries
  BOTH universes because the sleeves are always-invested and ignore possession.
  Column names stay `next_asset_1..N` — these are raw per-universe picks, never
  possession-gated, so the `final_asset` name would misdescribe them.

- **`AllocationSeries.chosen_universe_assets: dict[str, pd.DataFrame]`** — the same
  dict with `.shift(1)` applied to each frame. The `universe_assets` →
  `chosen_universe_assets` naming deliberately parallels the existing `final_assets`
  → `chosen_assets` ("chosen" = the shifted, held version), so the same word signals
  the same shift.

### Warmup / NaN handling

Mirror `chosen_assets` exactly: `.shift(1)` each universe frame; the first row
becomes all-NaN (object None/NaN); no fill. This places the new fields on the same
warmup rows as `weights`, `possession`, and `signal_period`. Simulation's existing
warmup truncation and the NaN-tolerant `_lookup_per_period_returns` (returns NaN when
the pick is NaN or missing) handle it with no special-casing. Truncation still happens
only in Simulation.

### Layer-by-layer changes

**Decision** (`decisions/decisions.py`):
- In `DecisionLayer.compute`, build `universe_assets` as
  `{"offensive": signals.by_universe["offensive"], "defensive": signals.by_universe["defensive"]}`
  (copy the frames; do not mutate `signals`). Pass N-slot frames through as-is —
  no reshaping. Add to the `DecisionData(...)` construction.
- Update the module's `## DecisionData contract` docstring block to list the field.

**Allocation** (`allocation/allocation.py`):
- Add a `_shift_universe_assets(universe_assets: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]`
  helper that returns `{k: v.shift(1) for k, v in universe_assets.items()}`,
  matching `_shift_chosen_assets`'s single-responsibility shape.
- Call it in `compute` (Step 1, alongside the existing shifts) and pass the result
  into `AllocationSeries(chosen_universe_assets=...)`.
- Update the class docstring note that lists what `shift(1)` is applied to.

**Simulation** (`simulation/simulation.py`):
- Change `_compute_all_period_returns` to take `allocation: AllocationSeries` in
  place of `signals: SignalData` (the helper used `signals` only for the two sleeve
  reads at 856/862; the `signal_data=signals` carry-forward into `BacktestResult`
  is in `run()` and is untouched).
- Build the sleeve picks from `allocation.chosen_universe_assets["offensive"]["next_asset_1"]`
  and `["defensive"]["next_asset_1"]`, each `.reindex(weights_index)`, then feed
  `_lookup_per_period_returns` exactly as before. Preserve the existing guards:
  skip the column if the universe key is absent or lacks `next_asset_1` (buy-and-hold
  strategies have no such frames).
- Update the `SimulationLayer.run` call site to pass `allocation=allocation`.

**Presentation** (`presentation/excel.py`):
- In `_resolve_ticker_series`, split the universe-key branch: `COL_KEY_MODEL` keeps
  `result.allocations.chosen_assets["final_asset_1"]` (correct — the model's held
  asset). `COL_KEY_OFFENSIVE` / `COL_KEY_DEFENSIVE` read
  `result.allocations.chosen_universe_assets[<universe>]["next_asset_1"]`. Preserve
  the existing None-guard shape (keep the `source_tickers is None` gate, then return
  None when the universe key is absent from `chosen_universe_assets` (empty dict for
  buy-and-hold) or the frame lacks `next_asset_1`) and the trailing month-end
  resample. The Ticker column now uses the configured ticker name from the shifted
  pick, so the BIL/TLT mislabel is gone.

**Buy-and-hold stubs** (`strategies/buy_and_hold.py`):
- The buy-and-hold strategies construct `DecisionData` and `AllocationSeries`
  directly (`buy_and_hold.py:175`, `:268` for DecisionData; `:147`, `:250` for
  AllocationSeries), so the new required fields must be supplied there or
  construction fails before Simulation's guards run. Add `universe_assets={}` to both
  `DecisionData` stubs and `chosen_universe_assets={}` to both `AllocationSeries`
  builders. Use explicit empty dicts (not a `default_factory`) to match the existing
  required-field contract style — these strategies have no per-universe asset picks,
  and the empty dict is exactly what the Simulation/Presentation absent-key guards
  expect.

## Implementation

Single tier, contract-first ordering so each layer compiles against the one above:

1. `contracts.py` — add `universe_assets` to `DecisionData`, `chosen_universe_assets`
   to `AllocationSeries`, with docstrings.
2. Decision — populate `universe_assets`.
3. Allocation — shift into `chosen_universe_assets`.
4. Simulation — consume from `AllocationSeries`; drop the `signals` sleeve reads.
5. Presentation — relabel the two universe tabs.
6. Buy-and-hold stubs — add the two empty-dict fields to the four `buy_and_hold.py`
   constructors so ASSET/PORTFOLIO strategies still build.
7. Tests + docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

- **Look-ahead regression, both sleeves (the acceptance test).** Construct a small
  TAA fixture (or extend an existing simulation fixture) where the offensive
  universe's `next_asset_1` changes between two adjacent periods and the two
  candidate tickers have clearly distinct returns. Assert the `COL_KEY_OFFENSIVE`
  period return **equals** the return of the pick from the PRIOR period
  (`next_asset_1[t-1]`) **and does not equal** the same-period pick's return — i.e.
  reproduce the 1987-03 shape (sleeve shows the shifted pick's return, never the
  same-period pick's). Add the **symmetric defensive assertion**: offensive and
  defensive are separate code branches (`simulation/simulation.py:855`/`:861`), so
  pin `COL_KEY_DEFENSIVE` to its own prior-period pick with the same
  equals/not-equals pair. This test must FAIL against current `main`.
- **Contract wiring, num_assets=2.** With `num_assets=2`, assert
  `DecisionData.universe_assets` carries both `"offensive"` and `"defensive"` keys
  with the full `next_asset_1..N` column set (Simulation consumes only slot 1, but
  Decision and Allocation must preserve and shift **every** slot);
  `AllocationSeries.chosen_universe_assets` equals the Decision frames shifted by
  one, with an all-NaN first row.
- **Label/return share one source (overlap-safe).** In the assembled
  `BacktestResult`, the ticker named for the Offensive tab at period t equals
  `chosen_universe_assets["offensive"]["next_asset_1"][t]`, and the Defensive tab
  label equals `chosen_universe_assets["defensive"]["next_asset_1"][t]`; each tab's
  sleeve return equals that same ticker's period-t return. Do **not** assert
  "defensive tickers never appear on the Offensive tab" — universe membership can
  legitimately overlap (an existing model puts SPY in both universes,
  `tests/simulation/test_simulation.py:1525`). Include an **overlap case** where the
  offensive and defensive frames select the same ticker in a period, to prove no
  membership-based filtering is introduced and each label still tracks its own frame.
- **Shifted-NaN behavior.** Update the existing mid-series NaN test
  (`test_universe_nan_stays_nan`, `tests/simulation/test_simulation.py:1469`): after
  this change a raw NaN pick at period t must produce a sleeve NaN at period **t+1**
  (the shifted held pick), while period t itself is driven by the t-1 pick.
  First-row NaN coverage alone does not pin this.
- **Model path unchanged.** Assert `COL_KEY_MODEL` returns and the Model tab's Ticker
  series are byte-for-byte unchanged from prior behavior (regression guard on the
  out-of-scope path).
- **Buy-and-hold safety.** An ASSET/PORTFOLIO strategy (whose stubs now carry empty
  `universe_assets`/`chosen_universe_assets` dicts) still constructs, simulates, and
  reports — the absent-key/absent-column guards hold; no `KeyError`.
- Update any existing tests that construct `DecisionData` or `AllocationSeries`
  directly to supply the new fields.

## Constraints

- Xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. Keep the new
  Allocation shift helper and the Simulation/Presentation branches small; do not push
  `_compute_all_period_returns` or `_resolve_ticker_series` over the threshold (extract
  a helper if a branch pushes them over).
- Run the full local CI gate set before hand-off to `/close-issue` (see
  `docs/CHEATSHEET.md`): full pytest, ruff, xenon, and any type check in the gate.
- No em-dashes in prose, code, comments, or log strings.
- `contracts.py` stays the single home for all dataclasses; do not split it.
- Warmup truncation stays in Simulation; `shift(1)` stays in Allocation.

## Docs

Code-adjacent docstring corrections land **with the code** (step 1/4, not on close),
because they describe contract semantics this change alters:
- `contracts.py:474` (`SignalData` "Consumed by") — Simulation no longer consumes
  `SignalData` for the universe hypotheticals; drop that consumer.
- `contracts.py:613-619` (`BacktestResult` docstring) — the offensive/defensive
  columns are the **shifted prior-period** #1 pick held this period, not "each
  period's #1 Signal pick"; correct the NaN-policy note and the always-invested
  description accordingly.

On close:
- `docs/layers/decisions.md` — document `DecisionData.universe_assets`.
- `docs/layers/allocation.md` — document `chosen_universe_assets` and that the
  per-universe picks are shifted here.
- `docs/layers/simulation.md` — the sleeve returns now source from `AllocationSeries`,
  not `SignalData`.
- `docs/layers/presentation.md` — the Offensive/Defensive Ticker column sources from
  `chosen_universe_assets`.
- `docs/layers/strategies.md:122` — note the buy-and-hold stubs now also carry empty
  `universe_assets` / `chosen_universe_assets` dicts.
- `docs/ARCHITECTURE.md:240` — the `SignalData` consumer row: Simulation no longer
  functionally reads it, only carries it forward. Mirror the `IndicatorData` row's
  phrasing: `Decision, Simulation (carried on BacktestResult for Presentation)`.
- `docs/DECISIONS.md` — addendum recording the boundary-clean thread choice and the
  rejected Simulation-side shift (with the "one sanctioned exception erodes every
  contract" rationale). Never edit old entries; append newest-first.
- Refresh guardrails if any land-time detail changed.

## Files

- `src/tassall/contracts.py` — two new dataclass fields + docstrings.
- `src/tassall/decisions/decisions.py` — populate `universe_assets`.
- `src/tassall/allocation/allocation.py` — `_shift_universe_assets` + wire into `compute`.
- `src/tassall/simulation/simulation.py` — consume `AllocationSeries`; drop `signals`
  sleeve reads from `_compute_all_period_returns`; update the `run` call site.
- `src/tassall/presentation/excel.py` — split the universe-key branch in
  `_resolve_ticker_series`.
- `src/tassall/strategies/buy_and_hold.py` — add empty `universe_assets` /
  `chosen_universe_assets` dicts to the four DecisionData/AllocationSeries stubs.
- `tests/` — both-sleeve look-ahead regression + num_assets=2 contract wiring +
  overlap-safe label/return + shifted-NaN update + model-unchanged guard
  (place per existing layer test layout).
- `docs/layers/*.md`, `docs/DECISIONS.md` — on close.

## Deferred

- Nothing outstanding. The open question (field shape + NaN handling) is resolved in
  Design above.
