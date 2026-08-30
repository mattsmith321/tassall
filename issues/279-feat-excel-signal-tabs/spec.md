# Signal-transparency tabs in Excel results (#279)

**Type:** feat - rename the Possession tab to signals-only form, add Offensive/Defensive Signals tabs, migrate the hub/asset CF anchor to a new Model-tab Possession column
**Files:** `src/tassall/contracts.py`, `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`, `tests/model_store/*` (reserved-name cases), `docs/layers/presentation.md`, `docs/decisions/2026-08.md`, `docs/DECISIONS.md`
**Branch:** feat/excel-signal-tabs  (this PR closes #279)
**Status:** draft v1 (pre-Codex-review)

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
- `RESULT_WORKSHEET_NAMES` in `contracts.py` (rename + two additions).
- `excel.py`: Possession tab rename/trim, two new signal-tab writers, Model
  tab Possession column, winner-CF formula migration, chart placement
  decoupling, deletion of the production-dead
  `_possession_asset_signal_col_letter`.
- Tests and docs for all of the above.

Out of scope:
- Any change to signal computation (Indicator/Signal/Decision layers
  untouched; `contracts.py` changes are limited to the
  `RESULT_WORKSHEET_NAMES` tuple).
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
(`model_store.py:1736`) now also rejects catalog model names that casefold to
the two new tab names - strictly stronger, no catalog model is affected.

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
  `allocations` reads that fed them; everything else is unchanged.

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
- Presence rule: the column is included when the possession series has any
  non-NaN value on the monthly index (TAA strategies). Buy-and-hold /
  PORTFOLIO workbooks have no possession concept: no column, Model tab
  unchanged from today. This mirrors the existing conditional `Ticker`
  column (`has_ticker`).
- The Offensive/Defensive/asset tabs get NO possession column (accepted
  asymmetry: the Model tab is one column wider than the spokes).
- Column widths: extend `_set_hub_column_widths` for the extra shift; the
  physical columns are shared with the never-shifted Performance Summary
  (the #210 note at `excel.py:2249-2254`), so keep col B and C at 14 to
  protect the summary's Start Date column, and shift the monthly-column
  widths one further.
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
  possession column letter or None, ticker column letter or None (introduce
  a tiny frozen dataclass local to `excel.py`, e.g. `_ModelTabLayout`; it is
  presentation-internal, NOT a contract, so it does not go in
  `contracts.py`... see Constraints note below).
- `render()` passes that record into the subsequent `write_hub_sheet` /
  `write_asset_sheet` calls; `_compute_winner_formula` consumes it. Do NOT
  assume spoke tabs share the Model tab's section heights: the Model tab's
  Performance Summary can carry coverage-gap rows the spokes lack, so the
  header rows genuinely differ - the offset must come from the captured
  layout, never from the writing tab's own rows.
- Formula emission is gated on column existence: hub stance formulas only
  when the layout has a possession letter; asset-tab formulas only when it
  has a ticker letter. When absent (non-TAA workbooks; TAA with
  `source_tickers is None` in stub fixtures), `winner_cf_formula` is None
  and the Return column simply keeps its sign CF - matching today's
  effective no-highlight behavior on those workbooks.
- Behavior note (accepted edge): today's asset-tab CF keys on the Possession
  tab's Asset column, which exists for TAA even when `source_tickers` is
  None; after this change that stub-only edge loses the asset highlight.
  Real Market Data always populates `source_tickers`.

### D6. Chart placement decoupling

`_write_hub_charts` currently computes `chart_start_col = _CHART_START_COL +
ticker_shift` (`excel.py:2164`), so the Model tab's charts would drift one
column right at shift 2. Replace with a fixed insertion column equal to
today's effective placement on real workbooks: `_CHART_INSERT_COL = 9`
(column J; today `_CHART_START_COL = 8` plus the universal `ticker_shift =
1`). All tabs place charts at J regardless of shift - identically aligned,
and unmoved vs current real output. The chart *series* references (`dcol`)
keep deriving from the per-tab shift and follow the Possession column
insertion automatically. Edge: a shift-0 workbook (no `source_tickers`)
gets charts at J instead of today's I - accepted for uniformity.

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
- Monthly-table tests: Model tab gains `Possession` at col B when TAA;
  absent for PORTFOLIO/buy-and-hold fixtures; header list, widths, sign-CF
  columns follow the shift.
- Winner-formula tests: formulas reference `Model!$B`/`$C`; offset
  arithmetic; emission gated on layout (None for non-TAA).
- Chart tests: insertion column fixed at 9 for shifts 0/1/2; series `dcol`
  follows shift.
- Model Store reserved-name tests: `"Possession Signals"`,
  `"Offensive Signals"`, `"Defensive Signals"` now rejected as model names;
  `"Possession"` (no longer reserved) accepted.

New:
- `build_universe_signals_table` (or equivalent): score columns match
  `by_universe[universe]` per ticker on the shared T0+live index; pick
  columns from `universe_assets`; `Asset Signal` naming for N=1 vs
  `Asset Signal 1..N` for N>1; configured-but-absent ticker yields a blank
  column; missing universe frame returns None.
- Sheet-level: both role tabs written in every workbook (TAA multi-asset,
  TAA single-asset defensive, and the not-available fallback for
  buy-and-hold); row-1:1 alignment of the three signal tabs (same index).
- Per-universe sign-CF resolution: PERF universe gets sign CF, RANK universe
  does not, mixed per-universe weightings resolve independently.
- Cross-tab offset regression: a fixture where the Model tab's summary has
  coverage-gap rows (taller summary) while a spoke tab does not, asserting
  the INDIRECT row arithmetic still lands date-for-date.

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
  record must therefore NOT be a dataclass in `excel.py`: use a plain
  `NamedTuple` (typing.NamedTuple is not a dataclass) or pass three
  explicit parameters; do not add a presentation-internal dataclass to
  `contracts.py` either (it is not a layer contract). Implementer's choice
  between NamedTuple and explicit parameters.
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
- `docs/decisions/2026-08.md`: one entry (signals-only signal tabs; hold
  state relocated to the Model tab; CF anchor migration), plus its index
  line in `docs/DECISIONS.md`. Notes narrative supersession of the
  Possession-tab-anchored CF description.
- Check `docs/USAGE.md` for any tab-name mentions of `Possession` and update
  in the same session if present.

## Files

- `src/tassall/contracts.py` - `RESULT_WORKSHEET_NAMES` only.
- `src/tassall/presentation/excel.py` - the bulk of the change.
- `tests/presentation/test_excel.py` - updates + new tests.
- `tests/model_store/` (whichever module holds the #280 reserved-name
  cases) - updated reserved-name expectations.
- `docs/layers/presentation.md`, `docs/decisions/2026-08.md`,
  `docs/DECISIONS.md`.

## Deferred

- Per-cell winner-score highlighting on score columns (#184).
- Showing all N final slots on `Possession Signals` (keeps slot 1).
- Any widening/narrowing of the possession determinant column set.
- Any change to the role sleeve result tabs.
- Signal computation changes of any kind.
