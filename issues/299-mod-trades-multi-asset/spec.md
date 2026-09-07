# Extend the Model Trades surface to multi-asset TAA (#299)

**Type:** mod - widen the Trades gate past `max_asset_slots == 1` with
combined-allocation episode keying and PV-style itemized trade cells
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Prerequisite:** #301 (landed, PR #302) and #298 (landed, PR #304)
**Branch:** mod/trades-multi-asset  (this PR closes #299)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Model Trades report is gated to single-asset monthly TAA:
`_compute_gated_trades_report` (analytics.py:369-381) returns None unless
`max_asset_slots == 1` and `trading_frequency == "ME"`, so the Trades sheet
is silently absent from any multi-slot workbook. That v1 scope was
deliberate and documented, but the assumption has changed: N>1 models are
in real use (MJS-Fab-Five-Best at N=2) and the Trades sheet is the
operational surface for running a model live.

This change removes the `max_asset_slots` half of the gate and makes the
trade log meaningful at N>1:

- A "trade" is a **combined-allocation episode**: a maximal run of periods
  with the same `(possession, canonical per-ticker weight allocation)`.
  Any allocation change starts a new row (a one-asset swap at N=2 closes
  the whole episode, matching PV); a pure rank reshuffle (SPY+EFA ->
  EFA+SPY) is NOT a trade, and neither is a duplicate-slot reshaping that
  leaves per-ticker weights unchanged (`("SPY","SPY")` and `("SPY",)` are
  both 100% SPY). Episode returns stay the model's blended compounded
  returns.
- The trade-log asset cell itemizes multi-asset holdings PV-style, one
  asset per line with its weight (`50.00% IWB` newline `50.00% IWM`);
  single-asset episodes keep today's bare-ticker rendering so every
  existing N=1 Trades tab is cell-identical.

All decisions above are owner-approved on the #299 body.

## Scope

In scope:
- The `max_asset_slots != 1` clause of the gate; episode segmentation;
  the `ModelTrade` / `CurrentModelSignal` contract shapes; the Trades
  sheet trade-log and current-signal rendering; docs incl. a decision-log
  entry superseding the 2026-08 v1-gate narrative.

Out of scope (owner decisions on #299):
- The `trading_frequency == "ME"` half of the gate - weekly models stay
  outside it.
- Activity metrics (`_supports_activity_metrics`, analytics.py:342-346)
  stay gated at `max_asset_slots == 1` - trade_count/turnover semantics
  at N>1 are not this issue.
- The partial-terminal machinery (#291) - per-ticker already
  (`CurrentModelSignal.awaiting`); the widened gate brings N>1 models
  under the existing Trades-tab Next-line behavior as-is. The spec's only
  obligation is a test that the awaiting path is slot-agnostic and a docs
  wording fix (D6).
- The #298 label surfaces (landed).

## Design

### D1. Contracts (contracts.py)

`ModelTrade` (contracts.py:900-930):
- `asset: str` becomes two parallel tuples:
  `assets: tuple[str, ...]` and `weights: tuple[float, ...]` - one entry
  per DISTINCT held ticker.
- `assets` order is the first-appearance slot order of the episode's
  FIRST period (the ranking at entry) restricted to filled slots; the
  episode KEY is order-insensitive but the display order is stable and
  meaningful.
- `weights` is the Analytics-computed per-ticker aggregate:
  `slot_count / total_filled_slots` for that ticker. In the common
  no-duplicate case this is equal weight `1/len(assets)`; a
  duplicate-slot allocation (supported by Allocation's `_build_weights`:
  a ticker in k of n slots gets k/n) aggregates to ONE line per ticker
  (`("SPY","SPY","EFA")` -> assets `("SPY","EFA")`, weights
  `(2/3, 1/3)`), never repeated per-slot lines. The allocation is
  constant within an episode by construction (the key), so weights are
  constant too. Carrying them on the contract keeps Presentation
  computation-free per the hard rule (review #1 endorsed: equal-weight
  numbers are semantic allocation data, not formatting).
- Docstring: episode definition updated to combined-allocation keying
  (per-ticker weight-allocation change or possession flip starts a new
  row; rank reshuffles and weight-preserving duplicate reshapings do
  not).
- Also fix the stale `MetricsResult.trades_report` gate comment
  (contracts.py:1104-1105): populated for monthly TAA runs, the
  `max_asset_slots == 1` clause is gone.

`CurrentModelSignal` (contracts.py:972-990):
- `selected_asset: str | None` becomes
  `selected_assets: tuple[str, ...]` (empty tuple = terminal stance
  exists but no filled selection slot - the old None case) plus
  `selected_weights: tuple[float, ...]` (per-ticker aggregate as in
  ModelTrade, parallel; empty when `selected_assets` is empty).
  Docstring updated (final_asset_1 -> the filled terminal `final_assets`
  slots, aggregated per distinct ticker).

### D2. Gate (analytics.py:369-381)

`_compute_gated_trades_report` drops the `model.max_asset_slots != 1`
clause. The TAA (`taa_config is None`), indicator-data, and
`trading_frequency != "ME"` clauses stay verbatim. The docstring's
"single-asset monthly" wording updates.

### D3. Episode segmentation (analytics.py:384-495)

`_segment_holding_episodes` widens from one asset series to the full
`chosen_assets` frame (all `final_asset_*` columns, reindexed to the live
index as today):
- Per period, the filled slots are the `pd.notna` values in slot order.
- Gap (episode break, no row) when possession is NaN OR no slot is filled
  - generalizing today's `pd.isna(possession) or pd.isna(asset)`.
- Comparison key = `(str(possession), canonical_allocation)` where
  `canonical_allocation = tuple(sorted((ticker,
  Fraction(slot_count, total_filled)) for each distinct ticker))` using
  `fractions.Fraction` for exact rational equality (no float wobble).
  This makes `("SPY","SPY")` and `("SPY",)` the same 100%-SPY key, and
  rank reshuffles the same key, while any per-ticker weight change breaks
  the episode. The key is LOCAL segmentation state only - it is not
  stored on the episode record.
- `_HoldingEpisode` is locked as the three-tuple
  `tuple[str, tuple[tuple[str, float], ...], pd.DatetimeIndex]`:
  `(possession, holdings, dates)` with `holdings` = ((ticker, weight),
  ...) in first-appearance slot order of the episode's first period and
  weight = float(slot_count / total_filled). Dates REMAIN at index 2, so
  the terminal open/partial check `episodes[-1][2][-1]`
  (analytics.py:397) and the open/partial logic (analytics.py:391-408)
  stay verbatim; only `_build_model_trades`' destructuring of element 1
  changes shape.
- `_build_model_trades` fills `assets`/`weights` from `holdings`.
  `_episode_returns` is untouched (model returns are already blended).

`_build_current_model_signal` (analytics.py:498+): reads all filled
terminal `final_assets` slots instead of `final_asset_1`, aggregated per
distinct ticker in first-appearance slot order (same canonicalization as
D3); `selected_assets`/`selected_weights` per D1. The context-table
`is_selected` predicate (analytics.py:567) becomes membership:
`ticker in selected_assets`.

### D4. Trades sheet rendering (excel.py)

A shared formatter in excel.py, e.g.
`_format_holding_cell(assets, weights) -> tuple[str, bool]` returning the
cell text and whether it is multi-line:
- One asset: the bare ticker, exactly today's rendering (no `100.00%`
  prefix) - N=1 workbooks stay cell-identical.
- Multiple: one line per asset, `f"{weight:.2%} {asset}"`, joined with
  `"\n"` (PV precedent from the #298 review).

Consumers:
- `_write_trade_row` (excel.py:2949-2977): the asset cell (col 5) writes
  the formatted text; multi-line cells use a new wrapped style (the
  default style plus `text_wrap`) and the writer sets the row height to
  `15 * line_count` so all lines are visible in real Excel (xlsxwriter
  does not auto-size wrapped rows). Single-line rows keep today's style
  and default height.
- `_write_current_model_signal` (excel.py:3072-3100): the non-awaiting
  Next line for multi-asset selections itemizes as SEPARATE WORKSHEET
  ROWS, not an in-cell wrapped block (review #1: the text lands in
  column A, whose Trades width is 12, so soft wraps would make
  newline-count row-height math under-size and clip): the heading row
  writes `"Next: {stance} -"` (bold), then one row per holding writes
  its `"{weight:.2%} {asset}"` line (bold), and the context tables start
  after them (`row + 2 + line_count` instead of the fixed `row + 3`; the
  existing constant spacing is preserved exactly when line_count == 1).
  Single-asset selections keep today's one-line
  `"Next: {stance} - {asset}"` byte-identically, and the awaiting branch
  is untouched. The `selected or "no eligible asset"` fallback maps to
  the empty-tuple case. No wrap formats or row-height math anywhere in
  this block.
- Trades column widths (excel.py:3107-3111, `ws.set_column(4, 5, 14)`):
  the longest itemized line is `"50.00% "` + ticker, e.g. 12-13 chars for
  5-char tickers - within width 14; reuse `_label_column_width` from #298
  on the asset column's longest LINE only if a test shows clipping,
  otherwise leave widths untouched.

In-cell newline / wrap / row-height behavior is exactly the
real-Excel-verification territory: the maintainer's real-Excel pass is
the final acceptance for this rendering (house convention).

### D5. What does NOT change

- `_supports_activity_metrics` and the trade_count/turnover surfaces.
- The #291 terminal markers on signal sheets and the orchestrator PARTIAL
  DATA warning.
- The Model tab / Possession Signals joined labels (#298) and the hub
  sleeves.
- Weekly models still have no Trades sheet.

### D6. Decision-log supersession

The 2026-08 shard's v1-gate narrative ("populated only ... num_assets == 1")
is narratively superseded, never edited: a new entry in
`docs/decisions/2026-09.md` records the combined-allocation extension and
its rationale, EXPLICITLY stating that it supersedes the August entry's
v1-gate and single-asset holding-key paragraphs, plus a
`docs/DECISIONS.md` index line.

## Implementation

Single tier, data-flow order: D1 contracts -> D3 analytics (segmentation,
signal) -> D2 gate -> D4 excel -> tests -> docs.

## Tests

- `tests/test_contracts.py`:
  - `test_model_trades_contracts_instantiate_with_documented_defaults`
    moves to the tuple fields and asserts the parallel `assets`/`weights`
    and `selected_assets`/`selected_weights` shapes (review #1: this test
    constructs both dataclasses directly and would otherwise fail).
- `tests/analytics/`:
  - Allocation keying: rank reshuffle (same composition, swapped slots)
    does NOT break an episode; a one-asset swap DOES; a slot going
    unfilled (2 assets -> 1) starts a new episode with
    `weights == (1.0,)`.
  - Duplicate-slot canonicalization (review #1): a
    `("SPY","SPY","EFA")` period yields one trade row with assets
    `("SPY","EFA")` and weights `(2/3, 1/3)`; a transition from
    `("SPY","SPY")` to `("SPY",)` does NOT break the episode (both are
    100% SPY).
  - Gap: possession NaN or zero filled slots breaks the episode chain
    (generalizes the existing NaN-gap test).
  - N=1 regression: existing single-asset episode tests updated to the
    tuple shape (`assets == ("SPY",)`, `weights == (1.0,)`) with dates,
    durations, and returns unchanged.
  - Gate: an N=2 ME TAA result now yields a report; weekly still None
    (existing test keeps passing); the #301 T=1/TD=3 gate test flips from
    asserting None to asserting a report exists.
  - Current signal: multi-asset terminal selection fills
    `selected_assets`/`selected_weights` in slot order; empty-selection
    terminal row yields empty tuples; awaiting path unchanged with N>1
    (slot-agnosticism pin); `is_selected` marks every selected ticker.
- `tests/presentation/`:
  - `_format_holding_cell`: bare single, itemized multi, weight rounding
    (`(1/3) -> "33.33%"`).
  - Trade row: multi-asset cell text + wrapped style + row height set;
    single-asset row byte-shape as today.
  - Next block: single (one line, byte-unchanged, context tables still at
    `row + 3`), multi (heading row + one row per holding, context tables
    shifted down accordingly), awaiting (unchanged - INCLUDING an
    awaiting signal that carries multiple selected assets: the dynamic
    multi-row path is confined to the non-awaiting branch, and the
    "unchanged" assertions pin the context-table coordinates, review #2
    caution), empty selection ("no eligible asset").
  - Workbook round-trip at N=2: Trades sheet exists, itemized cell
    content correct.
- Acceptance criteria:
  - Full suite green; all local CI gates.
  - Real `tassall TDM --excel-results` (N=1): every cell value identical
    to a main run on the same cache, Trades tab included.
  - Real `tassall TDM --set num_assets=2 --excel-results`: Trades sheet
    present; multi-asset episodes itemized with weights; Next line
    itemized. (Maintainer verifies wrap/row-height in real Excel.)

## Constraints

- xenon: max-absolute B, CC <= 10 (`_segment_holding_episodes` widening
  must stay within budget; extract helpers if needed).
- ALL dataclasses stay in contracts.py.
- Presentation computes nothing: weights arrive on the contracts.
- No em-dashes; `snake_case`.

## Docs

- `docs/layers/analytics.md`: trades producer behavior - combined-
  allocation episode definition, widened gate (`trading_frequency == "ME"`
  + TAA only), assets/weights contract shape.
- `docs/layers/presentation.md`: Trades tab gate wording ("single-asset"
  drops; among TAA models the remaining out-of-gate case is weekly-only,
  while the non-TAA exclusion stays stated - ASSET and PORTFOLIO still
  receive no Trades report, review #2 caution), itemized asset-cell and
  Next-block rendering, row-height note for the trade-log cell.
- Decision-log entry per D6 (2026-09 shard + index line).

## Files

- `src/tassall/contracts.py` - ModelTrade, CurrentModelSignal
- `src/tassall/analytics/analytics.py` - gate, segmentation, signal
- `src/tassall/presentation/excel.py` - formatter, trade row, Next line
- `tests/analytics/test_analytics.py`, `tests/presentation/test_excel.py`,
  `tests/test_contracts.py`
- `docs/layers/analytics.md`, `docs/layers/presentation.md`,
  `docs/decisions/2026-09.md`, `docs/DECISIONS.md`

## Deferred

- The `trading_frequency == "ME"` gate half (weekly Trades).
- Activity metrics at N>1.
- Any per-slot trade accounting (rejected on the issue: slot identity is
  rank order, not asset identity).
