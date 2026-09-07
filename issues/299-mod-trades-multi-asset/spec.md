# Extend the Model Trades surface to multi-asset TAA (#299)

**Type:** mod - widen the Trades gate past `max_asset_slots == 1` with
combined-allocation episode keying and PV-style itemized trade cells
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Prerequisite:** #301 (landed, PR #302) and #298 (landed, PR #304)
**Branch:** mod/trades-multi-asset  (this PR closes #299)
**Status:** draft v1 (pre-Codex-review)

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
  with the same `(possession, set of held assets)` - order-insensitive.
  Any composition change starts a new row (a one-asset swap at N=2 closes
  the whole episode, matching PV); a pure rank reshuffle (SPY+EFA ->
  EFA+SPY) is NOT a trade, because with equal weighting nothing was bought
  or sold. Episode returns stay the model's blended compounded returns.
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
  `assets: tuple[str, ...]` and `weights: tuple[float, ...]`.
- `assets` order is the slot order of the episode's FIRST period (the
  ranking at entry) restricted to filled slots; the episode KEY is
  order-insensitive but the display order is stable and meaningful.
- `weights` is Analytics-computed equal weight over the episode's assets
  (`1/len(assets)` each). Composition is constant within an episode by
  construction (the key), so weights are constant too. Carrying them on
  the contract keeps Presentation computation-free per the hard rule -
  **Codex: challenge if you judge deriving 1/n in the formatter to be
  mere formatting rather than computation; the owner rule reads
  "anything that needs calculating belongs in Analytics", so the spec
  puts the numbers on the contract.**
- Docstring: episode definition updated to combined-allocation keying
  (composition change or possession flip starts a new row; rank
  reshuffles do not).

`CurrentModelSignal` (contracts.py:972-990):
- `selected_asset: str | None` becomes
  `selected_assets: tuple[str, ...]` (empty tuple = terminal stance
  exists but no filled selection slot - the old None case) plus
  `selected_weights: tuple[float, ...]` (equal weight, parallel; empty
  when `selected_assets` is empty). Docstring updated (final_asset_1 ->
  the filled terminal `final_assets` slots).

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
- Key = `(str(possession), tuple(sorted(filled)))`. Sorted tuple, not
  frozenset, for deterministic equality and hashing.
- The episode record carries the first period's slot-order filled assets
  for display (alongside the key and dates); `_HoldingEpisode` shape
  changes accordingly.
- `_build_model_trades` fills `assets` from that display order and
  `weights` as `1/len(assets)` each. `_episode_returns` is untouched
  (model returns are already blended).
- The open/partial terminal logic (analytics.py:391-408) is
  key-shape-independent and stays verbatim.

`_build_current_model_signal` (analytics.py:498+): reads all filled
terminal `final_assets` slots in slot order instead of `final_asset_1`;
`selected_assets`/`selected_weights` per D1. The context-table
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
  Next line becomes, for multi-asset selections,
  `"Next: {stance} -"` followed by the itemized lines in the same cell
  (bold + wrap + row height as above); single-asset and awaiting branches
  render byte-identically to today. The `selected or "no eligible asset"`
  fallback maps to the empty-tuple case.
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
its rationale, plus a `docs/DECISIONS.md` index line.

## Implementation

Single tier, data-flow order: D1 contracts -> D3 analytics (segmentation,
signal) -> D2 gate -> D4 excel -> tests -> docs.

## Tests

- `tests/analytics/`:
  - Set keying: rank reshuffle (same composition, swapped slots) does NOT
    break an episode; a one-asset swap DOES; a slot going unfilled (2
    assets -> 1) starts a new episode with `weights == (1.0,)`.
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
  - Next line: single (unchanged), multi (itemized), awaiting (unchanged),
    empty selection ("no eligible asset").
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
  drops; "outside the gate" narrows to weekly-only), itemized asset-cell
  and Next-line rendering, row-height note.
- Decision-log entry per D6 (2026-09 shard + index line).

## Files

- `src/tassall/contracts.py` - ModelTrade, CurrentModelSignal
- `src/tassall/analytics/analytics.py` - gate, segmentation, signal
- `src/tassall/presentation/excel.py` - formatter, trade row, Next line
- `tests/analytics/test_analytics.py`, `tests/presentation/test_excel.py`
- `docs/layers/analytics.md`, `docs/layers/presentation.md`,
  `docs/decisions/2026-09.md`, `docs/DECISIONS.md`

## Deferred

- The `trading_frequency == "ME"` gate half (weekly Trades).
- Activity metrics at N>1.
- Any per-slot trade accounting (rejected on the issue: slot identity is
  rank order, not asset identity).
