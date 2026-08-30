# Read Me tab in Excel results workbook (#286)

**Type:** feat - static introductory tab in the per-run Excel results workbook
**Files:** `src/tassall/contracts.py`, `src/tassall/presentation/excel.py`,
  `tests/presentation/test_excel.py`, `tests/model_store/test_model_store.py`
**Branch:** feat/excel-read-me-tab  (this PR closes #286)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Add a "Read Me" tab to the per-run Excel results workbook so recipients who
did not run the backtest (friends/family familiar with Portfolio Visualizer
but not Tassall) get an orientation to the workbook's tabs and what each
contains.

## Scope

**In scope:**
- "Read Me" added to `RESULT_WORKSHEET_NAMES` in `contracts.py` (second
  position, after "Model").
- A `_READ_ME_CONTENT` module-level constant in `excel.py` holding the
  static per-tab descriptions.
- A writer function in `excel.py` that creates the "Read Me" worksheet and
  writes the static content.
- Call site in `ExcelPresenter.render()` to write the tab immediately after
  the Model tab.
- Tests covering the tab's existence, position, and content.
- `docs/layers/presentation.md` tab-order line updated.

**Out of scope:**
- `--excel-dump` workbook (separate debug output).
- Dynamic or model-aware content.
- Per-asset descriptions.
- Any formatting beyond what is needed for readability (bold headers, text
  wrap). No charts, no tables, no conditional formatting.

## Design

### contracts.py

Insert `"Read Me"` as the second element of `RESULT_WORKSHEET_NAMES`:

```python
RESULT_WORKSHEET_NAMES = (
    "Model",
    "Read Me",
    "Parameters",
    ...
)
```

This automatically extends the Model Store name-collision guard (the guard
iterates the tuple; no new code needed there).

### excel.py

**Destructure update.** The tuple-destructure at the top of `excel.py`
(lines 50-60) unpacks `RESULT_WORKSHEET_NAMES` into `_SHEET_*` locals. Add
`_SHEET_READ_ME` in the matching second position.

**Content constant.** A module-level constant `_READ_ME_CONTENT` holds the
static text as a sequence of `(heading, body)` pairs. Each pair is one tab's
entry: the heading is the tab name (bold in the sheet), the body is the
one-line description. The closing entry for per-asset tabs uses a generic
heading like "Asset tabs" with the description noting these vary by model.

Approved copy (from the issue review, owner-accepted 2026-08-30):

| Tab | Description |
|-----|-------------|
| Model | The main results tab. Shows a performance summary comparing the model to its benchmark, annual and monthly returns in a long-format table, and return charts. |
| Parameters | Lists the model's configuration: strategy type, simulation dates, universe compositions, lookback period settings, decision parameters, and reference tickers. |
| Metrics | Side-by-side strategy vs benchmark statistics (CAGR, max drawdown, Sharpe, Sortino, Ulcer Performance Index, and others), plus an asset and universe allocation summary showing how often each asset was held. |
| Trades | A log of every trade the model made: dates, assets moved in and out, returns per holding period, and the current signal at the end of the run. |
| Possession Signals | The lookback indicator scores that determine which universe (offensive or defensive) the model is in at each period. Shows per-ticker scores, the composite possession signal, and the resulting asset signal. |
| Offensive Signals | The lookback indicator scores for each offensive asset at each period. Shows the raw scores that drive asset selection within the offensive universe. |
| Defensive Signals | The lookback indicator scores for each defensive asset at each period. Shows the raw scores that drive asset selection within the defensive universe. |
| Offensive | Performance results for the offensive universe as a whole: summary statistics, annual and monthly returns, and charts - the same layout as the Model tab but scoped to offensive periods. |
| Defensive | Performance results for the defensive universe as a whole: summary statistics, annual and monthly returns, and charts - the same layout as the Model tab but scoped to defensive periods. |
| Asset tabs | The remaining tabs show the same performance view for each individual asset in the model's universes, plus the risk-free asset when applicable. |

The constant must use plain hyphens, never em-dashes.

**Wrapped-body style.** Add a `"read_me_body"` entry to `_make_styles()`
- a copy of `"default"` with `text_wrap: True`. The shared `"default"` format
must not be mutated (it would affect the rest of the workbook). The writer
uses `styles["read_me_body"]` for description cells.

**Writer function.** `write_read_me_sheet(wb, styles)` - takes only the
workbook and styles dict (no model, no result - the content is static). It:

1. Creates the worksheet via `wb.add_worksheet(_SHEET_READ_ME)`.
2. Writes a title row ("Read Me", `styles["heading1"]`).
3. Iterates `_READ_ME_CONTENT`, writing each heading in bold and each body
   in `styles["read_me_body"]` (wrapped), with a blank row between entries
   for readability.
4. Sets column A width wide enough for the body text to be scannable
   (text wrap handles overflow into multiple lines).
5. No tables, no charts, no conditional formatting.

**Call site.** In `ExcelPresenter.render()`, call `write_read_me_sheet`
immediately after the Model tab's `write_hub_sheet` call and before
`write_parameters_sheet`. The render method already writes tabs in the order
they appear in `RESULT_WORKSHEET_NAMES`; the new call slots into position 2.

### Tab order (updated)

```
Model | Read Me | Parameters | Metrics | Trades | Possession Signals |
Offensive Signals | Defensive Signals | Offensive | Defensive |
<asset tabs, sorted>
```

## Implementation

Single tier, all in one commit:

1. `contracts.py`: insert `"Read Me"` into `RESULT_WORKSHEET_NAMES`.
2. `excel.py`: add `_SHEET_READ_ME` to the destructure, add
   `"read_me_body"` to `_make_styles()`, add `_READ_ME_CONTENT`, add
   `write_read_me_sheet`, add the call in `render()`.
3. `tests/presentation/test_excel.py`: add tests (see below) and update
   the two existing positional tests that shift by +1:
   - `TestWriteTradesSheet.test_trades_sheet_order_log_and_signal_context`
     (`sheetnames[2:5]` becomes `sheetnames[3:6]`).
   - `TestWritePossessionSignalsSheet.test_possession_sheet_is_fourth_tab`
     (`sheetnames[3]` becomes `sheetnames[4]`; also rename the test method
     to reflect the new position, e.g. `test_possession_sheet_is_fifth_tab`).
4. `tests/model_store/test_model_store.py`: add Model Store collision test
   (see below).
5. `docs/layers/presentation.md`: update the tab-order line.

## Tests

### Presentation tests (`tests/presentation/test_excel.py`)

1. **Tab existence and position.** Verify the "Read Me" sheet exists and is
   the second tab (index 1) in a rendered workbook.
2. **Full static content.** Define the expected `(heading, body)` pairs as
   independent literals in the test - do NOT read from `_READ_ME_CONTENT`,
   because asserting against the same constant the writer reads makes the
   test self-referential (changing the constant would change both sides).
   Assert the worksheet cells match these independent literals in order.
   Include an explicit assertion that no body cell contains an em-dash
   character to regression-protect the plain-hyphen constraint.
3. **RESULT_WORKSHEET_NAMES consistency.** Verify "Read Me" is in
   `RESULT_WORKSHEET_NAMES` at index 1.
4. **Positional test updates.** The two existing tests whose hard-coded
   indices shift must be updated (see Implementation step 3).
5. **Wrap and width.** Assert that body cells have text wrap enabled and
   that column A receives a deliberate width, so the readability requirement
   cannot silently regress.

### Model Store tests (`tests/model_store/test_model_store.py`)

6. **Collision guard via benchmark_ticker.** Add a test proving that a
   `benchmark_ticker: MODEL|Read Me` reference is rejected with the
   reserved-output-name error. Use the `benchmark_ticker:` field (a scalar),
   NOT `tickers:` (which whitespace-splits and would parse `MODEL|Read Me`
   as two tokens, never reaching the guard). Add
   `("Read Me", "VOO", "reserved output")` to
   `test_benchmark_reference_name_validation` or an equivalent dedicated
   test.

Acceptance: full test suite green, plus a real `tassall TDM --excel-results`
CLI run producing a workbook with the Read Me tab in position 2.

## Constraints

- Xenon: max-absolute B, cyclomatic complexity <= 10.
- The writer function receives no `Model` or `BacktestResult` - the content
  is unconditionally static. This is a design constraint, not an oversight.
- Plain hyphens only in all content strings (no em-dashes).
- `contracts.py` hard rule: all dataclasses live there and nowhere else.
  This change adds a string to an existing tuple, not a new type.

## Docs

- `docs/layers/presentation.md`: update the tab-order line (line ~98) to
  include "Read Me" in position 2.
- No decision-log entry needed - this is a straightforward additive feature
  with no architectural impact.

## Files

- `src/tassall/contracts.py`
- `src/tassall/presentation/excel.py`
- `tests/presentation/test_excel.py`
- `tests/model_store/test_model_store.py`
- `docs/layers/presentation.md`

## Deferred

- Formatting beyond basic readability (fancy styling, logos, hyperlinks
  between tabs).
- Localization.
- Read Me tab in the `--excel-dump` debug workbook.
