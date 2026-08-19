# Merge the open trade into the Trade Log table on the Trades tab (#212)

**Type:** mod - fold the single in-flight open trade into the Trade Log table as its last row and remove the separate Open Trade section.
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`, `docs/layers/presentation.md`
**Branch:** mod/merge-open-trade  (this PR closes #212)
**Status:** GO v3 (approved for implementation)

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
   - Returns the next section's start row, **preserving the current one-blank-row
     spacer discipline** (review #1). Let `last_row` be the 0-based last data row
     (`_TRADES_LOG_HDR_ROW + len(trades)`):
     - **No partial trade** (all-closed / completed): no note; return
       `last_row + 2` - identical to today's `_write_trade_log`, so Current Model
       Signal lands at the exact same row as before. This is what keeps the
       all-closed output unchanged.
     - **Partial trade present**: write the note at `last_row + 1`; return
       `last_row + 3` (note row, then one blank spacer at `last_row + 2`, then the
       next section) - mirroring today's `_write_open_trade` (`data_row + 3` after
       a note at `data_row + 1`). The partial layout necessarily moves Current
       Model Signal up relative to today, because the separate section is gone;
       that is the intended change.
     - **Empty `trades`** (defensive; a non-None report does not produce it): skip
       the table and return `_TRADES_LOG_TITLE_ROW`, a no-op.
2. `write_trades_sheet` calls the merged writer then `_write_current_model_signal`
   at the returned row. `freeze_panes(_TRADES_LOG_HDR_ROW + 1, 0)` and the
   `set_column` widths are unchanged.

### Resolved mechanical questions (decided into the spec)

- **Sign-CF range**: single contiguous `G:I` range over all data rows, extended to
  include the open row: `G{_TRADES_LOG_HDR_ROW + 2}:I{last_row + 1}`. For the
  standard partial fixture (two trades) this is `G5:I6`. No per-row CF call
  remains.
- **Table extent**: one `tbl_trades` table spanning the header through the last
  row (closed rows plus the open row). For the standard partial fixture the table
  ref is `A4:I6`.
- **Mixed-type End Date column** (review #4 correction): after the merge the open
  row's `End Date` = "open" string sits inside the `tbl_trades` Excel Table
  alongside date cells. XlsxWriter / Excel Tables do not enforce a homogeneous
  column type, so this is fine. (Note: today's separate Open Trade section writes
  the same "open" string but is *not* an Excel Table, so it does not by itself
  prove in-table behavior - a `tbl_trades` round-trip test plus the "open" cell
  covers it.)

No `docs/DECISIONS.md` entry is superseded; this is a display refinement of the
#112 model trades view, not an architectural change.

## Tests

Existing Trades-sheet tests in `tests/presentation/test_excel.py` (fixture
`_make_trades_report`: trade #1 closed BND, trade #2 SPY `is_open`, `is_partial`
toggled by `partial=`):

- `test_open_trade_only_for_partial_final_episode` (~line 1907): rewrite for the
  merged layout.
  Row coordinates below are Excel 1-based (openpyxl `ws["A5"]` / `ws.cell(row,
  col)`), matching the existing tests. For the two-trade partial fixture:
  header = Excel row 4, data rows = Excel rows 5-6, note = Excel row 7, blank
  spacer = Excel row 8, Current Model Signal heading = Excel row 9.
  - `partial=True`: assert there is **no** "Open Trade" heading anywhere; the open
    episode is the last table row - `A5 == 1` (BND closed) and `A6 == 2` (SPY),
    with SPY's End Date cell (`C6`) rendering the string `"open"` and its Duration
    (`D6`) the in-progress count (fixture: 2); the note
    `partial - includes returns through 2026-08-14` is present directly beneath the
    table at **Excel row 7**; and the Current Model Signal heading is at **Excel
    row 9** (one blank spacer row at row 8).
  - `partial=False`: unchanged - trade #2 logs as a normal closed row
    (`A5 == 1`, `A6 == 2`), no "Open Trade" heading, no partial note, and the
    Current Model Signal heading at **Excel row 8** - the exact same row as before
    this change, since the merged writer still returns `last_row + 2`. Assert that
    concrete row so the returned-row rule is guarded.
- `test_trades_sheet_order_log_and_signal_context` (~line 1878): update the row
  expectations for the new layout - the open row now sits inside the table
  (`A6 == 2`), Current Model Signal re-anchored to its new row. Keep the header-row
  and signal-context assertions, re-anchored.

Add:
- **Open-only case (review #2 - the regression path this change fixes).** Add an
  `_make_trades_report` variant / parameter that yields `trades` = a single
  `is_open AND is_partial` episode with no closed trades. The sole trade must be
  built with **`number=1`** (construct/renumber it, not slice the existing
  fixture's `number=2` trade). Assert: the "Trade Log" heading and header row
  **are** rendered (the removed early-return no longer suppresses them), the sole
  `tbl_trades` data row is `A5 == 1` with `End Date` (`C5`) = "open", the partial
  note is present directly beneath at **Excel row 6**, and the Current Model Signal
  heading is at **Excel row 8** (data row 5, note row 6, spacer row 7). This
  exercises the exact path the old empty-`closed_trades` early-return handled via
  the separate section.
- **Sign-CF and table extent (review #3 - assert both explicitly).** For the
  standard partial fixture, assert the round-tripped conditional-formatting range
  covers both data rows (`G5:I6`), not just the table membership; and separately
  assert `tbl_trades.ref == "A4:I6"`. Extending `G:I` is the named mechanical
  risk, so the CF-range assertion (not merely table extent) is required.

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
- xenon gate: max-absolute B, cyclomatic complexity <= 10. Review #1 confirmed the
  merged writer stays comfortably under CC 10 without extracting a helper; still
  verify with the gate after implementation.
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
