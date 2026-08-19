# Merge the open trade into the Trade Log table on the Trades tab (#212)

**Type:** mod - fold the single in-flight open trade into the Trade Log table as its last row and remove the separate Open Trade section.
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`, `docs/layers/presentation.md`
**Branch:** mod/merge-open-trade  (this PR closes #212)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

On the `--excel-results` Trades tab, the `Model Trades` area currently stacks two
tables: `Trade Log` (closed episodes) and a separate `Open Trade` section for the
single in-flight partial episode. The separation misleads: the Trade Log appears
to end early (e.g. in 2025) while the current multi-month hold sits below in its
own section, reading as truncated output. Fold the open trade into the Trade Log
as its final row so the log runs continuously to the present, and remove the
separate section. Pure Presentation change: the open trade is already a complete
`ModelTrade`; no contract or Analytics change.

## Scope

**In scope**
- Merge the single `is_open AND is_partial` trade into the Trade Log Excel Table
  (`tbl_trades`) as its last row, rendered with `End Date` = "open".
- Remove the standalone "Open Trade" heading/section.
- Keep the `partial - includes returns through {as_of}` note, rendered as a note
  line directly beneath the merged table.
- Update the Trades-sheet tests and `docs/layers/presentation.md`.

**Out of scope**
- The closed-trade rows and their values; the `Current Model Signal` section; any
  other tab or output.
- Any contract or Analytics change. `ModelTrade` and `ModelTradesReport` are
  unchanged.
- The `Duration` column semantics (stays the in-progress period count).

## Design

### Current behavior (grounding)

`ModelTrade` (contracts.py) carries `number, start_date, end_date, duration,
possession, asset, model_return, benchmark_return, excess_return, is_open,
is_partial, as_of`. Per its docstring: `is_open` marks the final held episode;
`is_partial` means `Model.end_date` precedes the terminal period's month-end (a
month-to-date return backed by `as_of`); **a completed final ME episode is
`is_open=True` but `is_partial=False, as_of=None` and is logged as closed.**

In `excel.py`:
- Row constants: `_TRADES_TITLE_ROW = 0`, `_TRADES_LOG_TITLE_ROW = 2`,
  `_TRADES_LOG_HDR_ROW = 3`. `_TRADES_HEADERS` is the nine columns
  (`# / Start Date / End Date / Duration / Possession / Asset / Model Return /
  Benchmark Return / Excess Return`).
- `_write_trade_row(ws, row, trade, styles, open_end=False)` writes one row; with
  `open_end=True` it writes the string `"open"` into the End Date column instead
  of a date. This is the exact marker to reuse.
- `_write_trade_log` filters `closed_trades = [t for t in trades if not (t.is_open
  and t.is_partial)]`, and **early-returns `_TRADES_LOG_TITLE_ROW` when
  `closed_trades` is empty** (only the partial in-flight episode exists), skipping
  the heading/table. Otherwise it writes the "Trade Log" heading, the header row,
  one row per closed trade, wraps them in the `tbl_trades` Excel Table, and
  sign-CFs `G:I` over the data rows.
- `_write_open_trade` finds the single `is_open AND is_partial` trade, writes an
  "Open Trade" heading, a header row, one data row (`open_end=True`), a single-row
  `G:I` sign-CF, and the note `partial - includes returns through {as_of}`.
- `write_trades_sheet` calls `_write_trade_log` then `_write_open_trade` then
  `_write_current_model_signal`, in vertical sequence.

### Target behavior

Render **all** trades as rows of the single `tbl_trades` Excel Table, in
`report.trades` order. Because `report.trades` places the open episode last, this
is simply: each trade is a normal row, except the single `is_open AND is_partial`
trade renders with `open_end=True` (End Date = "open"). Then render the partial
note beneath the table (only when that partial trade is present). Remove the
separate "Open Trade" section.

Concretely:
1. Collapse `_write_trade_log` + `_write_open_trade` into one table writer (keep a
   clear single function; do not leave a dead `_write_open_trade`). It:
   - Writes the "Trade Log" heading at `_TRADES_LOG_TITLE_ROW` and the header row
     at `_TRADES_LOG_HDR_ROW` whenever `trades` is non-empty. The empty-closed-log
     early-return is **removed**: when the only episode is the open partial one,
     the table still renders it (as the sole row). (If `trades` is empty, which a
     non-None report does not produce, skip the table defensively.)
   - Writes one row per trade in order at `_TRADES_LOG_HDR_ROW + offset`
     (`offset` from 1), passing `open_end=True` for the `is_open AND is_partial`
     trade and `open_end=False` otherwise.
   - Wraps header row through the last data row (now including the open row) in the
     `tbl_trades` Excel Table via `_add_table` with `_TRADES_HEADERS`.
   - Sign-CFs `G:I` over **all** data rows including the open row: range
     `G{_TRADES_LOG_HDR_ROW + 2}:I{last_row + 1}` where `last_row` is the last
     rendered data row (Excel 1-based, unchanged formula shape, extent grows to
     include the open row).
   - If a `is_open AND is_partial` trade is present, writes the note
     `partial - includes returns through {as_of}` one row below the table, then
     returns the next free row after the note; otherwise returns the next free row
     after the table.
2. `write_trades_sheet` calls the merged writer then `_write_current_model_signal`
   at the returned row. `freeze_panes(_TRADES_LOG_HDR_ROW + 1, 0)` and the
   `set_column` widths are unchanged.

### Resolved mechanical questions (decided into the spec)

- **Sign-CF range**: single contiguous `G:I` range over all data rows, extended to
  include the open row. No per-row CF call remains.
- **Table extent**: one `tbl_trades` table spanning the header through the last
  row (closed rows plus the open row). The `End Date` column is mixed-type (dates
  plus one "open" string), which Excel Tables tolerate and which the current Open
  Trade section already does.

No `docs/DECISIONS.md` entry is superseded; this is a display refinement of the
#112 model trades view, not an architectural change.

## Tests

Existing Trades-sheet tests in `tests/presentation/test_excel.py` (fixture
`_make_trades_report`: trade #1 closed BND, trade #2 SPY `is_open`, `is_partial`
toggled by `partial=`):

- `test_open_trade_only_for_partial_final_episode` (~line 1907): rewrite for the
  merged layout.
  - `partial=True`: assert there is **no** "Open Trade" heading anywhere; the open
    episode is the last table row - `A5 == 1` (BND closed) and `A6 == 2` (SPY),
    with SPY's End Date cell rendering the string `"open"`; the note
    `partial - includes returns through 2026-08-14` is still present, beneath the
    table.
  - `partial=False`: unchanged - trade #2 logs as a normal closed row
    (`A5 == 1`, `A6 == 2`), no "Open Trade" heading, no partial note.
- `test_trades_sheet_order_log_and_signal_context` (~line 1878): update the row
  expectations for the new layout - the open row now sits inside the table
  (`A6 == 2`), the Current Model Signal section shifts down accordingly. Keep the
  header-row and signal-context assertions, re-anchored to the new rows.

Add:
- A test asserting the open row's `End Date` cell value is exactly `"open"` and its
  `Duration` cell is the in-progress period count (fixture: 2), confirming the
  signal is preserved in-table.
- A test that the sign-CF (or at least the table extent) covers the open row -
  e.g. the `tbl_trades` table range includes the open row, so the last row is
  inside the Excel Table rather than a loose row.

Acceptance criteria:
- Partial case: single `tbl_trades` table with the open trade as its last row
  (`End Date` = "open", Duration = in-progress count); no "Open Trade" heading; the
  partial-returns note present directly beneath the table; Current Model Signal
  follows.
- Completed/all-closed case: unchanged output (no open row special-casing, no
  note).
- Open-only case (no closed trades): the table renders with the single open row
  (no early-return to a bare title).
- Full suite green; a real `tassall <MODEL> --excel-results` run on a model whose
  terminal episode is partial shows the merged table and no separate Open Trade
  section.

## Constraints

- Pure Presentation: no contract, Analytics, or value change; Presentation still
  performs no computation (it only chooses the "open" End Date marker and note text
  from precomputed fields).
- xenon gate: max-absolute B, cyclomatic complexity <= 10. Collapsing two writers
  into one must not push the merged function over CC 10; extract a helper if
  needed.
- ruff format, ruff check, mypy src/ all clean.

## Docs

- `docs/layers/presentation.md` (lines ~111-122): the Trades tab currently
  documents **three** stacked sections (Trade Log, Open Trade, Current Model
  Signal). Update to **two** sections: Trade Log (now including the in-flight open
  episode as its last row with an open end marker and the partial-returns note
  beneath) and Current Model Signal. Remove the standalone Open Trade bullet.
- No `docs/DECISIONS.md` entry (display refinement, no architectural decision).

## Files

- `src/tassall/presentation/excel.py` - merge `_write_trade_log` and
  `_write_open_trade` into one table writer (open trade as last row, End Date
  "open", partial note beneath, CF/table extent over the open row); remove the
  empty-closed-log early-return; update `write_trades_sheet` to call the merged
  writer.
- `tests/presentation/test_excel.py` - rewrite `test_open_trade_only_for_partial_
  final_episode`, update `test_trades_sheet_order_log_and_signal_context`, add the
  End Date/Duration and table-extent assertions.
- `docs/layers/presentation.md` - three sections -> two.

## Deferred

- None. The two mechanical open questions from the issue (CF range, table extent)
  are resolved above.
