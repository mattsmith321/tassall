# Decouple defensive selection cardinality from num_assets (#301)

**Type:** mod - new flat int Model field `num_defensive_assets` (default 1); the
defensive universe selects its own top-N independent of `num_assets`
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/signals/signals.py`,
`src/tassall/decisions/decisions.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Branch:** mod/defensive-cardinality  (this PR closes #301)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`num_assets` is applied symmetrically today: `_compute_asset_signal`
(signals.py:344) runs the same top-N selection for both role universes, so an
N=2 model in a defensive month holds the top-2 defensive assets 50/50. The DM
literature treats the two cardinalities as separate parameters (Keller's BAA
selects top-T offensive but top-TD=3 defensive; GEM/VAA hold a single
defensive asset). This change adds `num_defensive_assets` (default 1) so the
defensive universe selects top-`num_defensive_assets` while `num_assets`
becomes the offensive-side control only.

Default 1 is locked (owner decision on #301): it matches the GEM/VAA lineage
and the maintainer's mental model, and is the only defensive behavior PV can
cross-validate. All shipped TAA configs run `num_assets=1`, so nothing
shipped changes (PORTFOLIO models in `configs/portfolios.ini` carry
`num_assets` values 2-11, but they bypass the TAA signal/decision path
entirely and are untouched here). The one N>1 TAA model (lab `MJS-Fab-Five-Best`) changes defensive months
from 50/50 top-2 to top-1, accepted knowingly; reproducing its old workbooks
needs `num_defensive_assets = 2` in the lab INI (lab-side note, not this
repo).

Keller-shaped configs with `num_defensive_assets > num_assets` (T=1, TD=3)
are explicitly legal - that shape is the flagship config of the BAA paper.

## Scope

In scope:
- `Model.num_defensive_assets` flat int field, default 1, plus the
  `max_asset_slots` property.
- Per-universe selection widths in the Signal layer; max-of-two merged frame
  width in the Decision layer.
- Hydration validation `>= 1` for BOTH `num_defensive_assets` and
  `num_assets` (the `num_assets` check is an owner-agreed freebie; today it
  is bare `int()` coercion at model_store.py:757), re-checked on the
  override path.
- Analytics one-asset gates switch to `max_asset_slots == 1`.
- Excel role-signal-tab widths per universe + a "Num Defensive Assets"
  Parameters row.
- Docs and decision-log entry.

Out of scope:
- Updating shipped BAA configs toward the paper-faithful TD=3 (separate
  decision if ever).
- The #298 workbook slot-1-only rendering defect and the #299 Trades gate
  extension (both must treat frame width as `max_asset_slots`, and #298/#299
  reference this spec's property, but their work stays theirs).
- Any change to possession-signal computation (per-ticker columns, no slot
  width).

## Design

All decisions below are owner-approved on the #301 body or in the spec
session, except D2's override-path re-check, which is a spec-time extension
flagged for review.

### D1. Contract: field + property (contracts.py)

- Add `num_defensive_assets: int = 1` to `Model`, directly after
  `num_assets` (contracts.py:505), in the "Execution - all strategies"
  block.
- Add a property on `Model`:

  ```python
  @property
  def max_asset_slots(self) -> int:
      """Widest asset-slot count across the offensive and defensive sleeves."""
      return max(self.num_assets, self.num_defensive_assets)
  ```

  This is the single source for merged-frame width; #298 and #299 will
  consume it. (A method on an existing dataclass; no contracts.py rule is
  violated.)
- Update the stale-width comments that hard-code `num_assets` semantics:
  - `AllocationData.chosen_assets` comment (contracts.py:693): slots run up
    to `max_asset_slots`; `chosen_universe_assets` frames are per-sleeve
    width (offensive `num_assets`, defensive `num_defensive_assets`).
  - `MetricsResult.trades_report` comment (contracts.py:1100):
    `num_assets == 1` becomes `max_asset_slots == 1`.

### D2. Hydration + validation (model_store.py, orchestrator.py)

- `_parse_core` (model_store.py:737) parses the new key as optional with
  default 1: absent or empty-after-strip means 1; otherwise `int(value)`.
  A non-integer value fails hydration with a `ModelError` naming the model
  and field (a small parse helper is fine; do not silently fall back).
- A shared validator (module-level in model_store.py, e.g.
  `validate_asset_cardinalities(model_name, num_assets,
  num_defensive_assets)`) raises `ModelError` when either field is `< 1`,
  message carrying the model name, field name, and offending value, e.g.
  `Model 'X': num_defensive_assets must be >= 1 (got 0)`.
- Called from hydration (`_parse_core` or `_hydrate`, implementer's choice
  within the existing structure) so a bad INI fails fast.
- ALSO called from `_validate_model_overrides` (orchestrator.py:1334), the
  existing cross-field validator applied to every final override result.
  Without this, `--set num_assets=0` / `--sweep num_defensive_assets={0,1}`
  would bypass the hydration check via `dataclasses.replace`
  (orchestrator.py:1679). **Spec-time extension of the agreed
  "fail fast at hydration" decision - Codex: challenge if this seam is
  wrong.**

### D3. Signal layer: per-universe widths (signals.py)

- `_compute_asset_signal` (signals.py:344) selects the slot count by
  universe: `model.num_assets` for `_UNIVERSE_OFFENSIVE`,
  `model.num_defensive_assets` for `_UNIVERSE_DEFENSIVE`. Column names stay
  `next_asset_1..k` with k the per-universe count. Docstring updated.
- `_select_top_n` and the possession signal are untouched.
- Downstream `DecisionData.universe_assets` (decisions.py:119) copies these
  frames verbatim, so per-sleeve widths flow through with no further code.

### D4. Decision layer: merged frame at max width (decisions.py)

- `_build_final_assets` (decisions.py:268): output columns become
  `final_asset_1..max_asset_slots`. Offensive rows copy the offensive
  frame's `num_assets` slots into the leading output columns; defensive
  rows copy the defensive frame's `num_defensive_assets` slots into the
  leading output columns; remaining columns keep None (the frame is
  pre-filled with None, so only the `.loc` assignments change - each mask's
  assignment targets `output_cols[:k]` for its sleeve's k).
- `_apply_empty_offensive_fallback` (decisions.py:246): replace the single
  `num_assets` slot list with per-sleeve lists - the offensive emptiness
  check reindexes on `num_assets` slots, the defensive availability check
  on `num_defensive_assets` slots. Behavior-identical at defaults;
  membership models only, as today.
- Update the module docstring width wording (decisions.py:31-34) and the
  `_build_final_assets` docstring. Optionally add `num_defensive_assets` to
  the layer's debug log line (decisions.py:102-104).

### D5. Allocation / Simulation: no code change

`_shift_chosen_assets`, `_build_weights`, and `_build_signal_period`
(allocation.py) iterate the frame's actual columns and already handle None
slots (equal weight over filled slots). Simulation consumes weights only.
Verify via tests, not edits; the graceful-degradation behavior (fewer
defensive tickers than slots leaves trailing None slots) is unchanged and
deliberate - no `len(defensive_tickers)` validation (owner decision).

### D6. Analytics: one-asset gates (analytics.py)

Two gates use `num_assets == 1` to mean "holds one asset at a time"; that
predicate is now `max_asset_slots == 1`:

- `_supports_activity_metrics` (analytics.py:342-346): the TAA arm becomes
  `model.taa_config is not None and model.max_asset_slots == 1`. The
  `strategy == "ASSET"` arm is untouched.
- The Model Trades gate (analytics.py:377): `model.num_assets != 1` becomes
  `model.max_asset_slots != 1`.

A T=1/TD=3 model must NOT claim single-asset semantics (it holds three
assets in defensive months). Nothing changes for any existing config. #299
relaxes the Trades half properly on its own schedule; this only keeps the
gate honest meanwhile.

### D7. Excel: per-universe role-tab widths + Parameters row (excel.py)

- `_role_signal_col_names` (excel.py:1223) keeps its signature (a slot
  count); its two callers stop passing `model.num_assets` unconditionally.
  Add a tiny helper, e.g. `_role_slot_count(model, universe)`, returning
  `num_assets` for `Universe.OFFENSIVE` and `num_defensive_assets` for
  `Universe.DEFENSIVE`; both call sites (excel.py:1258 inside
  `build_role_signals_table`, excel.py:3215 inside the universe-taking
  sheet writer) take `universe` already. Without this the Defensive
  Signals tab reads `next_asset_2` from a 1-column frame and crashes at
  N=2. The `count == 1 -> ["Asset Signal"]` naming rule now applies per
  tab (an Offensive tab can show `Asset Signal 1..2` while the Defensive
  tab shows a single `Asset Signal`; deliberate).
- Parameters tab, "Decision Parameters" section (`build_parameters_table`
  / `write_parameters_sheet`): add `_row("Num Defensive Assets",
  model.num_defensive_assets)` directly after the existing "Num Assets"
  row (excel.py:1107).
- Nothing else in Excel changes. The hub/Model-tab slot-1-only rendering is
  #298's; the frames this change produces carry the columns #298 will
  need.

### D8. CLI sweep / --set: no code change (verified)

The #300 mechanism is type-driven: `_is_scalar_int_sweep_field`
(cli.py:892) resolves Model field types via `get_type_hints(Model)`, so a
new flat `int` field sweeps as a scalar and coerces under `--set` with zero
CLI edits. Pinned by a test, not by code.

## Implementation

Single tier; suggested order matches the data flow: D1 (contract) -> D2
(hydration/validation) -> D3 (signals) -> D4 (decisions) -> D6 (analytics)
-> D7 (excel) -> tests -> docs. No migration: absent INI key means 1, which
reproduces today's computational behavior for every `num_assets=1` config
exactly - all weights, signals, decisions, and metrics identical; the only
intended workbook difference is D7's new Parameters row (see the parity
acceptance criterion).

## Tests

New/changed cases (house layout: layer subdirs under `tests/`):

- `tests/model_store/`:
  - absent key hydrates to `num_defensive_assets == 1`;
  - INI value parsed (e.g. 3);
  - `num_defensive_assets = 0` and negative fail with `ModelError` naming
    model + field;
  - `num_assets = 0` now fails the same way (freebie pin);
  - non-integer value fails with a clear `ModelError`.
- `tests/test_contracts.py`: `max_asset_slots` returns the max in both
  directions (T=2/TD=1 -> 2, T=1/TD=3 -> 3, 1/1 -> 1).
- `tests/test_orchestrator.py`: override path - a `--set`/`--sweep`-shaped
  override forcing `num_assets=0` or `num_defensive_assets=0` is rejected
  by `_validate_model_overrides`; a valid `num_defensive_assets=2` override
  lands on the final Model.
- `tests/signals/`: defensive frame has `num_defensive_assets` columns and
  offensive `num_assets` columns for T=2/TD=1 and T=1/TD=3; selection
  content of the defensive top-1 equals slot 1 of today's top-2 (decoupling
  does not reorder).
- `tests/decisions/`: `final_assets` width equals `max_asset_slots`;
  offensive months fill the leading `num_assets` slots (rest None);
  defensive months fill the leading `num_defensive_assets` slots (rest
  None), for both T>TD and TD>T shapes; `_apply_empty_offensive_fallback`
  on a membership model uses per-sleeve slot lists (defensive availability
  detected when the defensive frame is wider than the offensive one).
- `tests/allocation/`: a TD=3 defensive month produces 1/3-weights over the
  three filled slots via the existing None-slot path (regression pin, no
  production change expected).
- `tests/analytics/`: T=1/TD=3 -> `trades_report is None` and activity
  metrics unsupported; T=1/TD=1 unchanged (existing tests should already
  cover; extend only if not).
- `tests/presentation/`: Defensive Signals tab column count follows
  `num_defensive_assets`, Offensive follows `num_assets` (T=2/TD=1: single
  "Asset Signal" defensive header alongside "Asset Signal 1..2"
  offensive); the Parameters tab's "Decision Parameters" section shows the
  "Num Defensive Assets" row;
  CLI: `--sweep "num_defensive_assets={1,2}"` parses as a scalar int sweep
  (mirror the #300 `num_assets` test).

Acceptance criteria:

- Full suite green; all local CI gates (ruff, xenon max-absolute B, etc.).
- A real `tassall TDM --excel-results` run on the branch matches main on
  all computational content: every sheet's data fields identical EXCEPT the
  Parameters tab's "Decision Parameters" section, which differs only by the
  new "Num Defensive Assets" row (D7). Any other diff is a defect. (Byte
  identity of the workbook is impossible by design because of that row;
  compare fields/sheets, e.g. via openpyxl or `--excel-dump` frames.)
- A real run with `--set num_defensive_assets=2` on a TAA shelf model
  completes and its Defensive Signals tab shows two pick columns.

## Constraints

- xenon complexity gate: max-absolute B, CC <= 10 - `_build_final_assets`
  and `_parse_core` must stay within budget (extract helpers if needed).
- ALL dataclasses stay in contracts.py; `max_asset_slots` is a property on
  the existing `Model`, not a new home.
- Layer boundaries: width selection in Signal, merging in Decision,
  presentation computes nothing.
- No em-dashes in prose/code/logs; `snake_case` throughout.
- Registry keys untouched.

## Docs

- `docs/MODEL-CONFIG.md`: `num_defensive_assets` field entry (default 1,
  `>= 1`, Keller T/TD vs GEM/VAA framing, PV-validation note, sweepable as
  a scalar int); note the new `num_assets >= 1` constraint on the existing
  entry.
- `docs/layers/signals.md`: per-universe slot widths.
- `docs/layers/decisions.md`: merged `max_asset_slots` frame width.
- `docs/layers/allocation.md`: `final_assets`/`chosen_assets` described at
  `max_asset_slots` width and the per-sleeve `universe_assets` widths
  (authoritative contract wording; Allocation production code itself is
  unchanged).
- `docs/layers/analytics.md`: gate wording (`max_asset_slots == 1`).
- `docs/layers/presentation.md`: role-tab widths + Parameters row.
- `docs/layers/model-store.md`: hydration validation.
- Decision-log entry in `docs/decisions/2026-09.md` (+ `docs/DECISIONS.md`
  index line): defensive selection cardinality decoupled; max-width merged
  frames; default 1 rationale. No old entry is superseded.

## Files

- `src/tassall/contracts.py` - field, property, two comment fixes
- `src/tassall/model_store/model_store.py` - parse + shared validator
- `src/tassall/orchestrator.py` - validator call in
  `_validate_model_overrides`
- `src/tassall/signals/signals.py` - per-universe width
- `src/tassall/decisions/decisions.py` - max-width merge, fallback slot
  lists, docstrings
- `src/tassall/analytics/analytics.py` - two gate predicates
- `src/tassall/presentation/excel.py` - `_role_slot_count` helper, two call
  sites, Parameters row
- tests as listed above
- docs as listed above

## Deferred

- Shipped BAA configs toward TD=3 (owner decision if ever).
- #298 slot rendering, #299 Trades extension (consume `max_asset_slots`
  there).
- Any defensive-side weighting scheme other than equal weight over filled
  slots.
- Lab INI updates (`MJS-Fab-Five-Best` old-workbook reproduction) - Matt's,
  lab-side.
