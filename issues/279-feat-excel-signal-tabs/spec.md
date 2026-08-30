# Signal-transparency tabs in Excel results (#279)

**Type:** feat - rename the Possession tab to signals-only form, add Offensive/Defensive Signals tabs, migrate the hub/asset CF anchor to a new Model-tab Possession column
**Files:** `src/tassall/contracts.py`, `src/tassall/presentation/excel.py`, `src/tassall/simulation/simulation.py` (comment only), `tests/presentation/test_excel.py`, `tests/model_store/*` (reserved-name cases), `docs/layers/presentation.md`, `docs/layers/decisions.md`, `docs/layers/simulation.md`, `docs/decisions/2026-08.md`, `docs/DECISIONS.md`, `docs/USAGE.md` (if it names the tab)
**Branch:** feat/excel-signal-tabs  (this PR closes #279)
**Status:** GO v4 (approved for implementation; reviews #1-#2 folded, review #3 GO with its non-blocking test-scope wording applied)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The `--excel-results` workbook cannot answer "how did the offensive (or
defensive) assets stack up against each other at a given signal date" - the
existing `Offensive`/`Defensive` tabs are role sleeve *results*, not signal
detail. The `Possession` tab carries two hold-era columns (`Possession` col B,
`Asset` col C) that are not part of the possession determination and clutter
the tab.

This change delivers three signals-only tabs and relocates the hold-era state
to where it has standalone value:

1. `Possession` tab becomes **`Possession Signals`**: drop cols B/C, keep
   Date + determinant scores + the two signal columns.
2. New **`Offensive Signals`** and **`Defensive Signals`** tabs: per-asset
   scores at each signal date plus the resulting pick(s), signals-only
   (legacy SUPERSIX prior art, minus its result columns - mixing signals and
   results in one row was the legacy lesson).
3. The Model tab's Monthly Returns table gains a **`Possession`** column
   (hold-era stance, between `Date` and `Ticker`), which becomes the new
   anchor for the hub/asset winner-CF INDIRECT formulas that today point at
   the dropped Possession cols B/C.

Everything is Presentation-layer only. All data already exists on
`BacktestResult`: scores in `indicator_data.by_universe` (keys `"possession"`
/ `"offensive"` / `"defensive"`, MultiIndex ticker x indicator), picks in
`decision_data.universe_assets` and `decision_data.final_possession`, hold
state in `allocations.possession` / `allocations.chosen_assets`. Zero
computation beyond the reindex/fillna presentational assembly the existing
`build_possession_table` already performs.

## Scope

In scope:
- `RESULT_WORKSHEET_NAMES` in `contracts.py` (rename + two additions), plus
  the stale-consumer docstring/doc sync listed under Docs.
- `excel.py`: Possession tab rename/trim, two new signal-tab writers, Model
  tab Possession column, winner-CF formula migration, chart placement
  decoupling, deletion of the production-dead
  `_possession_asset_signal_col_letter`.
- Tests and docs for all of the above.

Out of scope:
- Any change to signal computation (Indicator/Signal/Decision layers
  untouched; `contracts.py` changes are limited to the
  `RESULT_WORKSHEET_NAMES` tuple plus docstring consumer-reference sync -
  no field or behavior changes).
- The `Offensive`/`Defensive` role sleeve *result* tabs (untouched; the
  ` Signals` suffix keeps names distinct).
- Per-cell winner-score highlighting on score columns (stays deferred, #184).

## Design

All decisions below are owner-approved (issue #279 review 2026-08-30 plus
spec-time confirmation of the shared tab shape).

### D1. Worksheet name contract

`RESULT_WORKSHEET_NAMES` in `src/tassall/contracts.py:693` becomes:

```python
RESULT_WORKSHEET_NAMES = (
    "Model",
    "Parameters",
    "Metrics",
    "Trades",
    "Possession Signals",
    "Offensive Signals",
    "Defensive Signals",
    "Offensive",
    "Defensive",
)
```

The tuple is ordered as the tabs appear; the two new names slot in where
`Possession` sat, signals grouped as a block before the role result tabs.
The unpacking at `excel.py:91-99` gains `_SHEET_POSSESSION_SIGNALS`,
`_SHEET_OFFENSIVE_SIGNALS`, `_SHEET_DEFENSIVE_SIGNALS` (the `_SHEET_POSSESSION`
name is retired). Side effect, accepted: the #280 Model Store collision gate
(`model_store.py:1736`) now rejects catalog model names that casefold to the
renamed and new tab names, and RELEASES the bare `Possession` name (no
longer a worksheet, so no longer reserved - review #2 item 5); no catalog
model is affected either way.

Worksheet creation order in `ExcelPresenter.render()` (`excel.py:435-492`)
follows the tuple: Model | Parameters | Metrics | Trades | Possession Signals
| Offensive Signals | Defensive Signals | Offensive | Defensive | assets.

### D2. `Possession Signals` tab (rename + trim)

Today's Possession tab minus the two hold-era columns:

```
Date | <determinant scores: rf + possession tickers> | Possession Signal | Asset Signal
```

- Sheet name and row-0 heading: `Possession Signals`. Named table:
  `tbl_possession_signals` (was `tbl_possession`).
- Score column set and order unchanged: `_possession_ticker_order(model)`
  (risk-free first, then possession universe tickers, or offensive tickers
  when possession is derived; duplicates suppressed). This is already the
  strict determination set.
- Index unchanged: T0 (last warmup period) + live periods, exactly as
  `build_possession_table` builds `full_index` today (`excel.py:1184-1201`).
  The T0 row shows what fired the first live decision.
- `Asset Signal` stays `final_assets["final_asset_1"]` (slot 1 only, parity
  with today - this tab shows the conclusion; the role tabs show the ranking).
- CF: the orange/blue stance fill that lived on dropped col B moves to the
  `Possession Signal` column (same self-referencing formula pattern and the
  same `cf_off_bg`/`cf_def_bg` styles as `_write_possession_cf` item 1).
  PERF score sign CF unchanged (item 2); RANK scores get none.
- Layout constants: `_POSS_COL_POSSESSION`, `_POSS_COL_ASSET`, and
  `_POSS_CF_POSSESSION_COL` are deleted; score columns now start at index 1.
  Row constants (`_POSSESSION_TITLE_ROW`/`_HDR_ROW`/`_DATA_ROW`) keep their
  values; rename them `_SIGNALS_*` since the same layout is shared by all
  three signal tabs (D3).
- `build_possession_table` drops the `Possession`/`Asset` columns and the
  `allocations` reads that fed them; everything else is unchanged EXCEPT the
  fallback gate: the table is built only when the `"possession"` frame in
  `indicator_data.by_universe` is present and non-empty. Buy-and-hold
  results carry non-None `IndicatorData(by_universe={})` plus stub decision
  frames; today that renders a Possession table of stub `"offensive"`
  signal values with empty score columns. After this change all three
  signal tabs use the same rule: missing/empty universe frame -> the
  not-available fallback line (D3). Owner-accepted behavior change for
  ASSET/PORTFOLIO workbooks: the stub table is replaced by the fallback
  line (review #1 item 5).

### D3. `Offensive Signals` / `Defensive Signals` tabs (new)

One shared shape, written by one writer parameterized on the universe:

```
Date | <universe tickers in model order> | Asset Signal [1..N]
```

- Scores: `result.indicator_data.by_universe["offensive"|"defensive"]`,
  extracted per ticker exactly as `_build_possession_scores` does (generalize
  that helper to take the universe key). Ticker columns are the model's
  `offensive_tickers` / `defensive_tickers` in model order; a configured
  ticker absent from the frame stays as a blank column (possession-tab
  parity).
- Picks: `result.decision_data.universe_assets["offensive"|"defensive"]`
  columns `next_asset_1..N` (unshifted = decided at close of this period,
  matching the Signal-column semantics on Possession Signals). Column
  naming: `Asset Signal` when `model.num_assets == 1`; `Asset Signal 1` ..
  `Asset Signal N` when N > 1. Show all N slots - the ranking output is the
  point of these tabs.
- Index: the same T0 + live index as Possession Signals, so the three signal
  tabs' rows align 1:1. Extract the `full_index` construction from
  `build_possession_table` into a shared helper used by all three builders.
- Row layout identical to Possession Signals (heading row 0, header row 1,
  data from row 2 = T0). Named tables `tbl_offensive_signals` /
  `tbl_defensive_signals`.
- Formatting: same date and score cell styles as Possession Signals
  (`_write_possession_score_cell` machinery). Sign CF on PERF scores only,
  per-universe: generalize `_resolve_possession_lbp_mode` to
  `_resolve_lbp_mode(result, model, universe)` using
  `model.indicator_config(universe, "LBP")` (already per-universe) and the
  universe's `by_universe` frame. No stance column and no stance CF on these
  tabs; no winner-cell highlight (deferred #184).
- `Defensive Signals` is ALWAYS emitted, including single-asset defensive
  universes (stable tab set; the lone asset's score series is still context).
- Fallback: when `indicator_data` is None or the universe's frame is
  missing/empty (buy-and-hold strategies build `by_universe={}`), write the
  same one-line "<tab> data not available." cell the Possession tab writes
  today, and skip the table. All three signal tabs therefore exist in every
  workbook, ASSET/PORTFOLIO included.

### D4. Model tab `Possession` column

`build_monthly_hub_table` gains an optional `possession_series` parameter,
mirroring `ticker_series`; when non-None the column `Possession` is inserted
FIRST (before `Ticker`), giving the Model tab monthly layout:

```
Date (A) | Possession (B) | Ticker (C) | Return | Cumulative Return | Compound Return | Balance | Drawdown
```

- The series is derived only for `COL_KEY_MODEL`: `result.allocations
  .possession` reindexed to the monthly index (the same hold-era series the
  old Possession-tab col B used, which is fully populated from T1 - so no
  blank first row and no CF guard is needed anywhere). Values fillna("") -
  written as strings like the Ticker column.
- The column carries the orange/blue stance fill (`cf_off_bg`/`cf_def_bg`,
  self-referencing formula CF, same pattern as today's Possession-tab col B).
- Possession-column presence rule (review #1 item 1): data presence alone
  is NOT sufficient - both buy-and-hold allocation builders deliberately
  fill `allocations.possession` with `"offensive"` on every row
  (`buy_and_hold.py:144,239`). The gate is TAA capability AND data
  presence: include the column only when `result.indicator_data` is
  non-None with non-empty `by_universe` (the same marker that makes the
  signal tabs real) and the possession series has a non-NaN value on the
  monthly index. ASSET/PORTFOLIO workbooks get no Possession column and
  no possession letter in the Model layout record.
- Model `Ticker` column is UNIVERSAL (review #1 item 2 + review #2 item
  2, owner-approved): derive the Model tab's Ticker series from
  `allocations.chosen_assets["final_asset_1"]` for EVERY strategy,
  independent of both splice provenance and the TAA gate.
  Rationale: `_resolve_ticker_series` currently returns None for every
  tab when `price_data.source_tickers` is None - normal real Market Data
  output whenever no backfill chain is active (`market_data.py:515`), not
  a stub edge - yet the Model branch never actually needs
  `source_tickers` (its series is `chosen_assets`, which buy-and-hold
  also fills); the early return is legacy coupling. And today's non-TAA
  workbooks DO have both a Model Ticker column (with backfill) and
  effective asset-tab winner highlighting (via the buy-and-hold stub
  Possession table this change removes), so a TAA-only gate would
  regress them.
  Resulting Model-tab shift, always: 2 for TAA (Possession + Ticker),
  1 for non-TAA (Ticker only). The Offensive/Defensive and asset-tab
  branches keep the `source_tickers` gate unchanged (the asset tabs'
  Ticker column IS splice provenance), so spoke shift stays 0/1 by
  provenance.
  Owner-accepted output changes (no byte-equality claims anywhere): a
  no-backfill TAA workbook's Model tab gains Possession + Ticker; a
  no-backfill non-TAA workbook's Model tab gains Ticker; with-backfill
  workbooks keep their existing Ticker column content (same series).
- The Offensive/Defensive/asset tabs get NO possession column (accepted
  asymmetry: the Model tab is one column wider than the spokes).
- Column widths (review #1 item 3): extend `_set_hub_column_widths` for
  the extra shift. The physical columns are shared with the never-shifted
  Performance Summary (the #210 note at `excel.py:2249-2254`), and the
  summary's fixed `set_column(5, len(_SUMMARY_COLS) - 1, 14)` write is
  applied last and WINS for physical columns 5 onward - a naive
  "shift the monthly widths one further" would ask col F for 16
  (Compound Return) while the summary write forces 14. Summary uniformity
  wins. Pinned final widths for the shift-2 Model tab: A=20, B=14
  (Possession / summary Start Date), C=14 (Ticker), D=14 (Return), E=18
  (Cumulative Return), F onward=14 (Compound Return, Balance, Drawdown
  under the summary override). The shift-2 width test asserts exactly
  these.
- The generalized shift: today's `ticker_shift` (0/1) becomes the count of
  label columns preceding `Return` (0/1/2). `_write_monthly_data_rows`
  writes Possession then Ticker before the numeric columns; header list and
  sign-CF column indices derive from the same shift, as they do today.

### D5. Winner-CF formula migration

`_compute_winner_formula` re-points from the Possession tab to the Model tab:

- Offensive tab: `=INDIRECT("Model!$<P>"&(ROW()-offset))="offensive"`
- Defensive tab: `=INDIRECT("Model!$<P>"&(ROW()-offset))="defensive"`
- Asset tabs:    `=INDIRECT("Model!$<T>"&(ROW()-offset))="<ticker>"`

where `<P>`/`<T>` are the Model tab's actual Possession/Ticker column
letters and `offset = own_monthly_hdr_row - model_monthly_hdr_row` (0-based
header rows). At a spoke tab's first data row (1-based `own_hdr + 2`) the
INDIRECT resolves to the Model tab's first data row (`model_hdr + 2`) - the
same date, T1 - so the mapping is date-for-date hold-era, exactly today's
semantics (verified: today's `offset = monthly_hdr_row -
_POSSESSION_DATA_ROW` lands hub row T on the Possession tab's same-date row;
the extra T0 row is what the constant absorbs).

Mechanism:
- The Model tab is written first (`render()` line 438). `write_hub_sheet`
  returns a small layout record for the Model tab - `monthly_hdr_row`,
  the label shift, possession column letter or None, ticker column letter
  or None - as a `typing.NamedTuple` local to `excel.py` (NOT a dataclass:
  the contracts.py hard rule; a NamedTuple is the selected permitted
  mechanism, review #2 item 4). It is presentation-internal and does not
  go in `contracts.py`.
- `render()` passes that record into the subsequent `write_hub_sheet` /
  `write_asset_sheet` calls; `_compute_winner_formula` consumes it. In
  current production the monthly header rows are UNIFORM across all hub
  tabs (`_write_summary_section` is fixed-height - one strategy row plus
  an optional benchmark row; coverage gaps only change formatting, review
  #2 item 3 - and the annual-year count is shared), so the offset is 0 in
  practice. The captured record is robustness, not a production need:
  the offset must still come from the captured layout, never re-derived
  from the writing tab's own rows, so a future height divergence cannot
  silently mis-anchor the CF.
- Formula emission is gated on column existence: hub stance formulas only
  when the layout has a possession letter (TAA workbooks); asset-tab
  formulas whenever it has a ticker letter - which with universal D4 is
  every workbook, so asset winner highlighting is preserved for TAA and
  non-TAA alike, backfill or not. This matches today's effective behavior:
  non-TAA asset tabs currently highlight via the buy-and-hold stub
  Possession table's Asset column, the same `chosen_assets` series that
  now anchors on the Model tab.

### D6. Chart placement decoupling

Placement: `_write_hub_charts` currently computes `chart_start_col =
_CHART_START_COL + ticker_shift` (`excel.py:2164`), so the Model tab's
charts would drift right at shift 2. Replace with a fixed insertion
column: `_CHART_INSERT_COL = 9` (column J). All tabs place charts at J
regardless of shift - identically aligned. For workbooks with backfill
provenance (shift 1 everywhere today) this is exactly the current
placement, so those files are unmoved. Correction from review #1 item 2:
no-backfill runs are real production output with shift 0 and charts at I
today; under the fixed rule their charts move I -> J (owner-accepted,
uniform with everything else).

Cross-sheet series columns (review #2 item 1): `_write_hub_charts`
computes ONE `dcol` per chart and applies it to every source sheet in
`add_series`, which is only correct while all tabs share one shift.
Under D4 the Model tab's shift (2 TAA / 1 non-TAA) diverges from the
spoke shift (0/1 by provenance), so each series' column must be resolved
from its SOURCE sheet's layout:

- own-sheet series: the writing tab's own shift (unchanged).
- Model-sourced series (the leading comparison series on every spoke
  chart, `_hub_chart_series_specs`): the captured Model layout record's
  shift.
- benchmark-sourced series (source sheet is the benchmark ticker's asset
  tab): the workbook-uniform spoke shift (provenance-based) - on spoke
  charts this equals the writing tab's own shift; on the Model tab's
  charts it must NOT use the Model shift.

Row bounds: monthly header rows are uniform across hub tabs in current
production (review #2 item 3), and `n_periods` is shared. Model-sourced
series use the captured record's `monthly_hdr_row` for their row bounds
(consistent with the CF robustness stance); benchmark- and own-sourced
series use the writing tab's rows, valid under the uniformity that holds
for spoke tabs (asserted by test). Tests must assert every series' exact
(sheet, column) references for Model shift 2 against spoke shifts 0 and
1, and for the non-TAA Model shift 1 case - one destination shift at a
time is insufficient.

### D7. Deletions

- `_possession_asset_signal_col_letter` (`excel.py:1080`) has no production
  call sites (tests only - verified by grep; re-verify at implementation).
  Delete it and its tests (`tests/presentation/test_excel.py` ~2460, 2484,
  2623, 2640, 2654).
- `_POSS_COL_POSSESSION`, `_POSS_COL_ASSET`, `_POSS_CF_POSSESSION_COL`
  constants (D2).
- The module docstring's layout/CF design block (`excel.py:1-58`) is
  rewritten to describe the new three-tab signal layout and Model-anchored
  CF.

### Decision-log note

The CF design documented in the 2026-07 era entries (Possession-tab-anchored
INDIRECT highlighting) is narratively superseded by the new entry; old
entries are not edited.

## Implementation

Single tier; suggested commit sequencing within the branch (squash-merged at
close, so messages are not load-bearing):

1. `contracts.py` tuple + `excel.py` unpack + tab rename/trim (D1, D2, D7)
   with test updates.
2. Model tab Possession column + shift generalization + chart decoupling
   (D4, D6) with test updates.
3. Winner-CF migration (D5) with test updates.
4. New signal tabs (D3) with new tests.
5. Docs (layer doc, DECISIONS entry + index line).

## Tests

Update existing:
- Possession-tab tests: sheet name, heading, table name, column set (no
  `Possession`/`Asset`), stance CF now on `Possession Signal` column.
- `build_possession_table` unit tests: dropped columns; T0 semantics
  unchanged.
- Monthly-table tests: Model tab gains `Possession` at col B when TAA and
  `Ticker` universally; header list, widths, sign-CF columns follow the
  shift. The non-TAA regression cases MUST be built from the actual ASSET
  and PORTFOLIO stub shapes (possession series filled with `"offensive"`,
  `chosen_assets` filled, `by_universe={}`), not artificially emptied
  series - covering BOTH provenance states (`source_tickers` present and
  None): no Possession column, `Ticker` present at col B (shift 1), Model
  headers asserted, asset-tab winner formulas present and pointing at the
  Ticker letter.
- Model Ticker universality: a production-shaped TAA result with
  `source_tickers=None` (no backfill) still gets both Model label columns
  from `allocations`, asset-tab winner CF present, spokes at shift 0; a
  with-backfill TAA result keeps identical Ticker content. Both shapes
  covered.
- Shift-2 width pins: A=20, B=14, C=14, D=14, E=18, F+=14 asserted
  exactly.
- Winner-formula tests: formulas reference the Model tab's actual
  possession/ticker letters; offset arithmetic; stance-formula emission
  gated on the possession letter (absent for non-TAA), asset formulas
  emitted for every workbook.
- Chart tests: insertion column fixed at 9 for shifts 0/1/2. Per-series
  source-column assertions (review #2 item 1): for each chart, assert the
  exact (sheet, column) of every series - own, Model-sourced, and
  benchmark-sourced - across Model shift 2 with spoke shift 1, Model
  shift 2 with spoke shift 0, and non-TAA Model shift 1 with spoke shifts
  0 and 1. One destination shift at a time is insufficient.
- Header-row uniformity: a workbook-level assertion that all AVAILABLE hub
  tabs with monthly tables have equal monthly header rows in production
  shapes (the chart row-bound premise; in ASSET/PORTFOLIO workbooks the
  Offensive/Defensive result sheets are unavailable one-line sheets with no
  monthly header and are excluded - review #3 item 5), plus a direct unit
  regression of the winner-formula offset math with artificially differing
  captured-vs-own header rows (review #2 item 3 - a production-shaped
  fixture cannot create the divergence, so the robustness path is pinned
  at unit level).
- Model Store reserved-name tests: `"Possession Signals"`,
  `"Offensive Signals"`, `"Defensive Signals"` now rejected as model names;
  `"Possession"` (no longer reserved) accepted.

New:
- `build_universe_signals_table` (or equivalent): score columns match
  `by_universe[universe]` per ticker on the shared T0+live index; pick
  columns from `universe_assets`; `Asset Signal` naming for N=1 vs
  `Asset Signal 1..N` for N>1; configured-but-absent ticker yields a blank
  column; missing universe frame returns None.
- Sheet-level: all three signal tabs written in every workbook (TAA
  multi-asset, TAA single-asset defensive, and the not-available fallback
  for buy-and-hold - including an explicit assertion that a buy-and-hold
  `Possession Signals` tab shows the fallback line, not the old stub
  table); row-1:1 alignment of the three signal tabs (same index).
- Per-universe sign-CF resolution: PERF universe gets sign CF, RANK universe
  does not, mixed per-universe weightings resolve independently.
- (The v1 "coverage-gap rows make the Model summary taller" fixture is
  withdrawn - review #2 item 3 showed no production shape can create that
  divergence. Its intent is covered by the header-row uniformity assertion
  and the unit-level offset regression listed above.)

Acceptance (beyond the suite):
- Full test suite green; CI gate set (ruff, xenon max-absolute B, pytest)
  clean.
- A real `tassall TDM --excel-results` run from the engine root produces a
  workbook with the new tab set; openpyxl inspection confirms tab names/
  order, column shapes, table names, and CF formula strings.
- Matt performs the real-Excel verification pass (formula features are not
  trusted on openpyxl round-trip alone): hub/asset winner highlighting
  matches current output date-for-date, stance fills render, charts sit at
  J on every tab.

## Constraints

- Presentation does zero computation: only reindex/fillna/format of
  `BacktestResult` surfaces, per the existing pattern.
- ALL dataclasses live in `contracts.py` - the hard rule. The D5 layout
  record must therefore NOT be a dataclass in `excel.py`: it is a
  `typing.NamedTuple` (not a dataclass) local to `excel.py`, per D5 - the
  selected mechanism, not an implementer's choice (review #2 item 4). Do
  not add a presentation-internal dataclass to `contracts.py` either (it
  is not a layer contract).
- `RESULT_WORKSHEET_NAMES` is a shared contract with Model Store; change its
  contents only as specced, keep it a tuple of the ordered tab names.
- Registry keys, strategy keys, layer boundaries untouched.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  new writers should share helpers rather than grow one long function.
- No em-dashes in any prose, code, comment, or log string; plain hyphens.
- xlsxwriter formula strings: sheet names containing spaces must be quoted
  in INDIRECT string literals if a signal tab is ever referenced; the D5
  formulas reference `Model` (no space) so no quoting is needed - do not
  add it speculatively.

## Docs

- `docs/layers/presentation.md`: workbook tab table/layout section updated
  for the three signal tabs, the Model-tab Possession column, and the
  Model-anchored CF design.
- Factual consumer references to the old `Possession` tab (review #1 item
  4 - these are documentation-sync updates, not contract or behavior
  changes):
  - `contracts.py` docstrings: `IndicatorData` (~553), `DecisionData`
    (~627), `BacktestResult` (~774) name the old tab and the old consumer
    set; update them, including `DecisionData.universe_assets` gaining
    Presentation as a consumer.
  - `docs/layers/decisions.md` (~27-28): the Presentation-consumer line
    lists only `final_possession`/`final_assets`; add `universe_assets`.
  - `src/tassall/simulation/simulation.py` (~135): comment names the old
    tab; update the wording only.
  - `docs/layers/simulation.md` (~208): same.
- `docs/decisions/2026-08.md`: one entry (signals-only signal tabs; hold
  state relocated to the Model tab; CF anchor migration), plus its index
  line in `docs/DECISIONS.md`. Notes narrative supersession of the
  Possession-tab-anchored CF description.
- Check `docs/USAGE.md` for any tab-name mentions of `Possession` and update
  in the same session if present.

## Files

- `src/tassall/contracts.py` - `RESULT_WORKSHEET_NAMES` plus the
  docstring consumer-reference updates listed under Docs (no field or
  behavior changes).
- `src/tassall/presentation/excel.py` - the bulk of the change.
- `src/tassall/simulation/simulation.py` - one comment wording update.
- `tests/presentation/test_excel.py` - updates + new tests.
- `tests/model_store/` (whichever module holds the #280 reserved-name
  cases) - updated reserved-name expectations.
- `docs/layers/presentation.md`, `docs/layers/decisions.md`,
  `docs/layers/simulation.md`, `docs/decisions/2026-08.md`,
  `docs/DECISIONS.md`, `docs/USAGE.md` (if it names the tab).

## Deferred

- Per-cell winner-score highlighting on score columns (#184).
- Showing all N final slots on `Possession Signals` (keeps slot 1).
- Any widening/narrowing of the possession determinant column set.
- Any change to the role sleeve result tabs.
- Signal computation changes of any kind.
