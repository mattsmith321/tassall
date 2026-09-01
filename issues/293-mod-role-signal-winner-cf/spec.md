# Highlight selected asset in Offensive/Defensive Signals tabs (#293)

**Type:** mod - add winner-highlight conditional formatting to role signal tabs
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`, `docs/layers/presentation.md`
**Branch:** mod/role-signal-winner-cf  (this PR closes #293)
**Status:** draft v3 (review #2 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Offensive Signals and Defensive Signals tabs show per-ticker LBP scores
alongside the Asset Signal column(s) that name the selected asset(s) for each
period. Currently there is no visual link between the score columns and the
pick - the user must manually cross-reference. Adding formula-based conditional
formatting that highlights the winning ticker's score cell makes the tab
immediately scannable.

## Scope

**In scope:**
- Winner-highlight CF on ticker score columns in both Offensive Signals and
  Defensive Signals tabs.
- `num_assets=1` (single Asset Signal column) and `num_assets>1` (multiple
  Asset Signal columns) paths.
- Test updates for the new CF rules.
- `docs/layers/presentation.md` update to document the new highlight.

**Out of scope:**
- Possession Signals tab winner highlight (tracked under #184).
- New styles (reuse existing `cf_winner`).
- Any changes to the data builders (`build_role_signals_table`,
  `_role_signal_col_names`, etc.).

## Design

### CF formula construction

Each ticker score column gets a formula-based CF rule that highlights the cell
when the Asset Signal column(s) for that row contain the ticker's name. The
ticker name is embedded as a literal string in the formula, not referenced via
the header row cell. Before interpolation, double any embedded `"` in the ticker
name (`ticker.replace('"', '""')`) so the Excel string literal is well-formed.
This is normal serialization for the chosen literal-formula representation, not
boundary validation.

**`num_assets=1`** (signal columns: `["Asset Signal"]`):

For a ticker column at 0-based index `col_idx` whose header is e.g. `"SPY"`,
with the single Asset Signal column at 0-based index `sig_col_idx`:

```
=$<sig_col_letter><first_data_row>="SPY"
```

Applied to range `<col_letter><first_data_row>:<col_letter><last_row>`.

**`num_assets>1`** (signal columns: `["Asset Signal 1", "Asset Signal 2", ...]`):

The formula wraps multiple checks in OR:

```
=OR($<sig1_letter><first_data_row>="SPY", $<sig2_letter><first_data_row>="SPY")
```

This highlights any ticker that was picked in any slot. The `$` prefix on the
signal column letters locks them so the formula adjusts only by row as Excel
evaluates each cell in the range.

### CF composition behavior

The winner CF and sign CF (green/red font on PERF scores) set non-overlapping
format properties and compose rather than override:

- `cf_green`/`cf_red` set font color only.
- `cf_winner` sets fill (gold), border, and bold only.

When both rules match a cell (a selected ticker with a non-zero score), Excel
applies both: the cell shows gold background with green or red font. This is the
intended behavior - the winner highlight is visible and the score direction is
preserved.

Registration order does not matter for composition since the properties do not
conflict. The winner CF is registered after sign CF for consistency with the
hub-sheet pattern, but neither order would change the visual result.

### Code surface

The change is confined to `_format_role_signal_sheet`, which already handles
column widths and sign CF. Add a loop over `ticker_cols` that registers one
formula-based CF rule per ticker column, after the existing sign CF block.

The function's current signature:

```python
def _format_role_signal_sheet(
    ws: Any,
    ticker_cols: list[str],
    signal_cols: list[str],
    last_row: int,
    has_sign_cf: bool,
    styles: dict[str, Any],
) -> None:
```

No signature change is needed. `signal_cols` already carries the Asset Signal
column names, and the signal column indices are derivable from `ticker_cols`
length (signal columns start at `1 + len(ticker_cols)`, 0-based).

The CF is applied unconditionally (not gated on `has_sign_cf`) - even when LBP
weighting is RANK and sign CF is suppressed, the winner highlight still applies.

### Constants and helpers

- First data row in Excel 1-based terms: `_SIGNALS_DATA_ROW + 1` (= row 3).
- Use `_xl_col()` to convert 0-based column indices to Excel letters.
- Use `styles["cf_winner"]` for the format - already defined with gold
  background, border, and bold.

## Implementation

Single tier, no sequencing needed. The change is:

1. In `_format_role_signal_sheet`, after the existing sign CF block, add a loop
   that iterates `ticker_cols` and registers one formula-based CF rule per
   ticker column using `ws.conditional_format()` with `type: "formula"`.

2. Build the formula string by checking the number of signal columns. Before
   interpolating, escape the ticker name for Excel string literals
   (`ticker.replace('"', '""')`):
   - 1 signal column: `=$<col><row>="<escaped_ticker>"`
   - Multiple signal columns: `=OR($<col1><row>="<escaped_ticker>", $<col2><row>="<escaped_ticker>", ...)`

3. Apply each rule to the range covering that ticker's score column from the
   first data row to the last row.

## Tests

### Existing tests that need updating

`test_per_universe_rank_mode_suppresses_only_its_sign_cf` (line ~3049):
Currently asserts CF group counts of 0 (Offensive, RANK mode) and 1 (Defensive,
PERF mode). With winner CF added, this test must be updated. Important:
openpyxl's `len(worksheet.conditional_formatting)` counts distinct sqref groups,
not individual rules. When a sign CF range and winner CF range share the same
sqref (single ticker), they merge into one group. Instead of asserting group
counts, flatten the rules via `worksheet.conditional_formatting` iteration and
assert on rule types (expression vs cellIs) and formula contents. Verify that:
- RANK-mode tabs have winner rules but no sign (cellIs) rules.
- PERF-mode tabs have both winner and sign rules.

`test_partial_terminal_cells_preserve_tables_and_cf` (line ~3062):
Asserts that CF sqref sets match between complete and partial-data renders. The
winner CF rules should be identical in both cases (partial data only affects cell
styles, not CF rules), so this test should pass without changes - but verify.

### New tests

- **`test_role_signal_winner_cf_applied`**: Render a workbook with at least two
  tickers in one role universe to cover distinct per-column ranges. For each
  role signal tab, verify:
  - Each ticker score column has one formula-based CF rule (expression type).
  - The CF formula references the correct Asset Signal column letter and the
    ticker name as a literal string.
  - The CF range covers only that ticker's column from the first data row to
    the last row.
  - The rule's differential format is the `cf_winner` style (gold fill, border,
    bold).

- **`test_role_signal_winner_cf_multi_asset`**: Render a workbook with
  `num_assets=2` and at least two tickers. Verify:
  - The CF formula uses OR across both Asset Signal columns.
  - Each ticker column has one CF rule with the correct multi-column formula.

- **`test_role_signal_winner_cf_rank_mode`**: Verify that winner CF is applied
  even when the universe uses RANK weighting (sign CF suppressed). This
  confirms the winner CF is not gated on `has_sign_cf`.

- **`test_role_signal_winner_cf_composition`**: Render a PERF-weighted tab and
  verify that both sign CF and winner CF rules are present on the same ticker
  column range, confirming they compose (non-overlapping format properties).

- **`test_role_signal_winner_cf_escapes_ticker_quotes`**: Unit test for the
  formula builder: given a ticker containing `"` (e.g. `'AB"C'`), verify the
  generated formula doubles the quote (`'AB""C'`) so the Excel string literal
  is well-formed.

### Acceptance criteria

- Running `tassall MJS-Sixth-Sense-Best --excel-results` produces a workbook
  where the Offensive Signals and Defensive Signals tabs highlight the score
  cell of the selected asset with gold background on each row.
- On PERF-weighted tabs, selected cells compose gold fill with green/red font
  (score direction preserved).
- Winner highlight is present on RANK-weighted tabs even though sign CF is
  suppressed.
- Full test suite green.

## Constraints

- Cyclomatic complexity: the CF loop is simple iteration, no branching concern.
  Xenon gate: max-absolute B, CC <= 10.
- Presentation layer does zero computation - the CF only references existing
  column values and ticker names.

## Docs

- `docs/layers/presentation.md`: update the signal-tab CF documentation to
  describe the new role-tab winner highlight (gold fill + composing green/red
  font on PERF tabs). Distinguish this from the still-deferred Possession
  Signals winner highlight (#184).

## Files

- `src/tassall/presentation/excel.py` - `_format_role_signal_sheet` modified
- `tests/presentation/test_excel.py` - existing test updated, new tests added
- `docs/layers/presentation.md` - signal-tab CF section updated

## Deferred

- Possession Signals tab winner highlight (#184).
- Per-slot differentiation for `num_assets>1` (e.g. different colors per slot) -
  not needed; a single gold highlight for any picked asset is sufficient.
