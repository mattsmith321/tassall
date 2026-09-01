# Faithful possession-winner highlight on the Possession Signals tab (#184)

**Type:** mod - add per-cell winner highlighting to the Possession Signals tab
**Files:** `src/tassall/contracts.py`, `src/tassall/signals/signals.py`, `src/tassall/presentation/excel.py`, `tests/signals/test_signals.py`, `tests/presentation/test_excel.py`, `docs/layers/presentation.md`, `docs/layers/signals.md`
**Branch:** mod/possession-winner-highlight  (this PR closes #184)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Possession Signals tab shows per-ticker LBP indicator scores and the
resulting stance (offensive/defensive) but does not highlight which ticker(s)
drove the gate decision. #174 removed the old misleading highlight (which
highlighted the Asset Signal winner, a different concept). This change
re-introduces a faithful winner highlight driven by stored upstream data.

The Offensive and Defensive Signals tabs already highlight their selected
assets (#293, CF-based). The Possession tab is the remaining gap.

## Scope

**In scope:**
- New `possession_winners` field on `SignalData` (contracts.py).
- Per-mode winner computation in the Signal layer (_compute_possession_signal
  and its helpers).
- Cell-level winner styling in `_write_possession_data_rows` on the Possession
  Signals tab.
- Tests for all three modes: ABSOLUTE PERF, ABSOLUTE RANK, BREADTH.
- Doc updates: `docs/layers/presentation.md`, `docs/layers/signals.md`.

**Out of scope:**
- Offensive/Defensive Signals tabs (already handled by #293).
- DecisionData contract changes (Decision layer pass-throughs possession
  unchanged; the winner is a Signal-layer concern).
- Model tab or other tabs.
- New styles (reuse existing `cf_winner`).

## Design

### Contract change: `SignalData.possession_winners`

Add a new field to the `SignalData` dataclass in `src/tassall/contracts.py`:

```python
@dataclass
class SignalData:
    by_universe: dict[str, pd.DataFrame]
    trading_frequency: str
    possession_winners: pd.DataFrame | None = None
```

The field is a boolean DataFrame: date index (same as the possession universe
frame) x ticker columns. `True` means "this ticker won or contributed to the
possession decision on this date." `None` for strategies that do not produce
possession signals (buy-and-hold stubs).

The ticker columns are the full `_possession_ticker_order` set for ABSOLUTE
mode (risk-free + asset tickers), and asset tickers only for BREADTH mode.
Risk-free is included in ABSOLUTE so that defensive rows have rf = True and
all asset tickers = False, making the DataFrame self-contained - Presentation
reads one source without needing mode-conditional logic.

Update the `SignalData` docstring to document the new field's shape, column
semantics, and the per-mode differences.

### Signal layer: computing winners

Modify `_compute_possession_signal` in `src/tassall/signals/signals.py` to
return both the stance Series and the winners DataFrame. Currently it returns
a single-column DataFrame (`{"next_possession": result_series}`); the
`SignalLayer.compute` method calls it and stores the result in
`by_universe["possession"]`.

**Approach:** have `_compute_possession_signal` return a tuple
`(pd.DataFrame, pd.DataFrame)` - the existing stance frame and the new winners
frame. `SignalLayer.compute` unpacks this and passes the winners frame to
`SignalData(possession_winners=...)`.

**ABSOLUTE mode** (`_possession_comparison`):

The `beats_rf` boolean DataFrame (date x asset tickers) already exists on
line 209/211 of signals.py - it is the per-ticker comparison result that today
is reduced to a scalar via `any(axis=1)`. Instead of discarding it, return it
alongside the stance.

Build the winners DataFrame from `beats_rf`:
- Columns: the deduplicated `_possession_ticker_order` list (rf_ticker + asset
  tickers, with rf appearing once even if it is also a possession/offensive
  ticker).
- Asset ticker columns: copy from `beats_rf`, except when the ticker is also
  the rf ticker (see rf-role precedence below).
- Risk-free column: True when no asset beat rf (i.e., the row is defensive) AND
  the row is not all-NaN AND the rf score itself is not NaN. False otherwise.
- All-NaN rows (stance = NaN): all winner columns are False.
- Partial-rf rows (rf score is NaN but some asset scores are present): all
  winner columns are False. No comparison was possible, so no winner can be
  faithfully identified. Detect via an `rf_nan_mask` (True when
  `rf_scores.isna().all(axis=1)`), applied after `all_nan_mask`.

**rf-role precedence:** `_possession_ticker_order` deduplicates rf when it
appears in the asset list (e.g., derived possession where offensive tickers
include rf). The winners DataFrame uses the deduplicated column set. When rf
appears as both the risk-free ticker and a possession asset, it always gets
rf-role semantics (True when defensive, False when offensive/NaN/partial-rf).
The `beats_rf` column for that ticker (which would be rf-vs-rf, always False)
is ignored. This avoids duplicate columns and keeps the semantics faithful:
rf's role in the possession gate is "defensive fallback," not "asset that beat
itself."

So for each row:
- Offensive: the beating asset(s) are True, rf is False, non-beating assets
  are False.
- Defensive (rf present): rf is True, all assets are False.
- Defensive (rf NaN, partial data): all False (no faithful winner).
- NaN (all scores missing): all False.

**BREADTH mode** (`_possession_breadth_comparison`):

Build the winners DataFrame from the per-asset `score > 0` check:
- Columns: asset tickers only (no rf column - risk-free is not consulted in
  BREADTH).
- Each asset column: True when that asset's score > 0 (positive momentum)
  AND the row is offensive. When defensive or NaN, all columns are False.

The "contributing" highlight only appears on offensive rows because on defensive
rows no ticker "won" - the count fell below the threshold. This is a design
choice: highlighting the positive-momentum assets on a defensive row would be
confusing (they contributed but the total count was insufficient).

**NaN propagation:** `_possession_comparison` currently detects all-NaN rows
via `all_nan_mask` and overwrites the stance with NaN. The same mask should
set all winner columns to False for those rows. The new `rf_nan_mask` (partial
rf data) also sets all winner columns to False, as described above.

### Presentation layer: cell-level winner styling

Modify `_write_possession_data_rows` to accept the `possession_winners`
DataFrame and apply the `cf_winner` style on winning cells.

**Signature change:** add `winners: pd.DataFrame | None` parameter.

**Cell style selection:** the current style cascade is:

```
_score_cell_style(is_terminal_row, ticker, awaiting, score_style, warn_style)
```

This returns `warn_style` for terminal-row awaiting cells and `score_style`
otherwise. Add winner logic: if `winners` is not None and
`winners.loc[dt, ticker]` is True, use a winner-specific style instead of the
normal score or warn style.

**Winner styles:** create two new combined format entries in `_build_styles`:

- `"winner_percent"`: merges `cf_winner` properties (bg_color, border,
  border_color, bold) with `percent` properties (num_format `"0.00%"`,
  align `"right"`). Used for PERF winner cells.
- `"winner_ratio"`: merges `cf_winner` properties with `ratio` properties
  (num_format `"0.00"`, align `"right"`). Used for RANK winner cells.

This is necessary because xlsxwriter's `write_number` takes a single format
object that must carry both the number format and the visual properties.
Conditional-format composition (as in #293) does not apply here since winner
status is applied at cell write time, not as a CF rule.

**Style cascade (updated):**

```
if winner:      -> winner_percent or winner_ratio (based on is_rank)
elif awaiting:  -> warn_style (unchanged)
else:           -> score_style (unchanged)
```

Winner takes precedence over warn (the winner identity is the most important
signal; the terminal-row partial-data warning is secondary). Winner takes
precedence over score_style (obviously).

**Sign CF composition:** the existing PERF sign CF (`_apply_sign_cf`) is
applied as a conditional format to the full score column range. Since CF
properties layer on top of cell-level formats in Excel, the sign CF's font
color (green/red) will compose on top of the winner cell's gold background.
This matches the #293 composition behavior: gold fill + green/red font.
No adjustment to the sign CF range is needed.

**Plumbing:** `write_possession_signals_sheet` already receives `result` and
`model`. It needs to extract the winners frame from
`result.signal_data.possession_winners`, reindex it to the table's
`full_index` (same as the score and stance data), and pass it to
`_write_possession_data_rows`.

**Ticker column alignment:** the `possession_winners` DataFrame columns are
ordered by `_possession_ticker_order` (rf first for ABSOLUTE, assets only for
BREADTH). The `ticker_cols` variable in `write_possession_signals_sheet` is
also derived from `_possession_ticker_order` and filtered to columns present
in the data table. In BREADTH mode, `ticker_cols` includes rf (it is always
in `_possession_ticker_order`) but `possession_winners` does not have an rf
column. To handle this safely, reindex the winners DataFrame to `ticker_cols`
with `fill_value=False` before passing it to `_write_possession_data_rows`.
This ensures missing columns (rf in BREADTH) map to False rather than
introducing NaN that could be truth-tested as a winner. After reindexing,
the lookup `winners.loc[dt, ticker]` is guaranteed safe for every ticker in
`ticker_cols`.

### Docs

**`docs/layers/presentation.md`:**
- Remove the "Possession Signals still has no per-cell winner highlight"
  deferred note (line 239-241).
- Add a bullet documenting the cell-level winner highlight: gold fill on
  winning ticker cells, driven by `SignalData.possession_winners`, applied at
  cell write time (not CF). Note the per-mode semantics (ABSOLUTE: winning
  asset or rf; BREADTH: contributing positive-momentum assets on offensive
  rows only). Note the composition with sign CF (gold fill + green/red font).

**`docs/layers/signals.md`:**
- Document the new `possession_winners` output in the Signal layer's output
  description. Note the per-mode column shape (ABSOLUTE includes rf; BREADTH
  does not) and the per-row semantics.

## Implementation

Single tier - all changes land together.

1. **contracts.py:** add `possession_winners` field to `SignalData`.
2. **signals.py:** modify `_compute_possession_signal` to return a tuple;
   modify `_possession_comparison` and `_possession_breadth_comparison` to
   return the per-ticker boolean frame alongside the stance; update
   `SignalLayer.compute` to unpack and pass to `SignalData`.
3. **excel.py:** add `winner_percent` and `winner_ratio` styles to
   `_build_styles`; modify `_write_possession_data_rows` signature and cell
   style logic; plumb winners through `write_possession_signals_sheet`.
4. **Tests and docs.**

## Tests

### Signal layer tests (`tests/signals/test_signals.py`)

**ABSOLUTE PERF:**
- One asset beats rf -> winners has that asset True, rf False.
- No asset beats rf -> winners has rf True, all assets False.
- Multiple assets, some beat rf -> only the beating ones True, rf False.
- Asset equals rf (exact tie) -> asset is False (strict inequality), rf True
  (defensive).
- All-NaN row -> all winner columns False.
- Partial-rf row (rf NaN, some assets present) -> all winner columns False.
- Partial-rf row (rf NaN, some assets present) RANK variant -> all False.

**ABSOLUTE RANK:**
- One asset with rank < rf -> that asset True, rf False.
- No asset beats rf (all ranks >= rf) -> rf True, all assets False.
- Asset equals rf rank -> asset is False, rf True (strict inequality).

**ABSOLUTE rf-asset overlap (derived possession where rf is in offensive
tickers):**
- Winners DataFrame has no duplicate columns.
- rf column uses rf-role semantics (True when defensive), not asset-beat-rf
  semantics.

**BREADTH:**
- Count >= threshold (offensive) -> positive-momentum assets True, others False.
- Count < threshold (defensive) -> all False.
- All-NaN row -> all False.
- Asset with score = 0 is not positive (strict > 0).

**Shape:**
- ABSOLUTE winners DataFrame has rf + asset ticker columns.
- BREADTH winners DataFrame has asset ticker columns only (no rf).
- Index matches the stance frame's index.

### Presentation layer tests (`tests/presentation/test_excel.py`)

**Cell-level styling:**
- Winner cell is written with `winner_percent` (PERF) or `winner_ratio` (RANK)
  format.
- Non-winner cell uses normal score style.
- Winner takes precedence over warn style on terminal awaiting row.
- NaN row cells use normal style (no winners).
- When `possession_winners` is None (buy-and-hold stub), no winner styling
  applied.

**Integration:**
- A full `write_possession_signals_sheet` call with a result containing
  `possession_winners` produces cells with the winner format at the correct
  positions.

## Constraints

- `contracts.py` - all dataclasses in one file (CLAUDE.md hard rule).
- Presentation does zero computation (CLAUDE.md hard rule) - the winner
  identity comes from `SignalData`, Presentation only reads and formats it.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. Watch
  `_write_possession_data_rows` - adding winner logic to the existing style
  cascade should stay within budget; extract a helper if needed.
- The `possession_winners` field is `None`-defaulted so existing `SignalData`
  construction sites (buy-and-hold stubs) do not need changes.

## Files

- `src/tassall/contracts.py` - add `possession_winners` field to `SignalData`
- `src/tassall/signals/signals.py` - return winners from
  `_compute_possession_signal`, `_possession_comparison`,
  `_possession_breadth_comparison`; unpack in `SignalLayer.compute`
- `src/tassall/presentation/excel.py` - `winner_percent`/`winner_ratio` styles,
  `_write_possession_data_rows` winner logic, `write_possession_signals_sheet`
  plumbing
- `tests/signals/test_signals.py` - winner DataFrame assertions per mode
- `tests/presentation/test_excel.py` - cell style assertions
- `docs/layers/presentation.md` - document the winner highlight, remove
  deferred note
- `docs/layers/signals.md` - document `possession_winners` output

## Deferred

- BREADTH defensive-row highlighting (e.g., highlighting all below-threshold
  assets to show "why defensive") - not needed now, adds visual noise.
- Winner highlight on the Model tab's monthly table Possession column -
  separate concern, not scoped here.
