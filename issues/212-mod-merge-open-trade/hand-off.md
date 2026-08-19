# Hand-off log - #212 mod: merge open trade into Trade Log

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/212-mod-merge-open-trade/spec.md (on branch
mod/merge-open-trade, its first commit).
Scrutinize especially:
- The `is_open` / `is_partial` handling: confirm the spec targets exactly the
  single `is_open AND is_partial` episode for the "open" End Date marker, and that
  a completed final ME episode (`is_open`, `is_partial=False`, `as_of=None`) still
  logs as a normal closed row with a real end date - unchanged.
- The removed early-return: confirm that dropping `_write_trade_log`'s
  empty-`closed_trades` early-return correctly handles the open-only case (the
  table renders the lone open row) and does not break the all-closed or empty
  cases. Check whether any caller or downstream row math relied on that
  early-return's `_TRADES_LOG_TITLE_ROW` return value.
- Row/extent correctness: the single `tbl_trades` Excel Table now spans the open
  row, and the sign-CF `G:I` range `G{_TRADES_LOG_HDR_ROW + 2}:I{last_row + 1}`
  extends to include it. Verify the 0-based row constants vs Excel 1-based formula
  offsets are right and that `freeze_panes` / `set_column` need no change.
- Mixed-type End Date column: confirm a dates-plus-one-"open"-string column inside
  an Excel Table is fine (the current Open Trade section already does this) and
  raises no Table typing or filter issue.
- The partial note: confirm placing `partial - includes returns through {as_of}`
  one row beneath the merged table (only when the partial trade is present) is
  correct, and that the returned next-row keeps Current Model Signal correctly
  positioned in all three cases (partial / all-closed / open-only).
- xenon: collapsing two writers into one risks CC > 10; check the spec's
  extract-a-helper guidance is sufficient.
- Test coverage: whether the specified test rewrites (partial, completed,
  open-only) and the new End Date/Duration and table-extent assertions are the
  right guards, and that no existing test still encodes the old two-section layout.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-08-19)

1. **Blocking - the returned-row rule conflicts with the all-closed acceptance
   criterion.** The current `_write_trade_log` returns `last_row + 2`, leaving
   one blank row before Current Model Signal. The target design instead says
   that, without a partial trade, the merged writer returns "the next free row
   after the table," which is `last_row + 1` and moves Current Model Signal up
   one row. That is not "unchanged output." The partial rule likewise places
   the note directly below the table and returns the immediately following row,
   while the current stacked layout leaves a blank row before Current Model
   Signal. Specify the exact returned 0-based row (and whether a spacer row is
   retained) for partial, all-closed, open-only, and empty-trades cases, then
   make the re-anchored test assert the exact Current Model Signal row in each
   applicable case.
2. **Blocking - the open-only acceptance criterion has no concrete test.** The
   proposed rewrites exercise a closed row plus a partial row and a two-row
   completed report; neither exercises the removed early-return when
   `trades == [open_partial_trade]`. Add an explicit open-only fixture/case that
   verifies the `Trade Log` heading/header, sole `tbl_trades` row with `End Date
   == "open"`, note placement, and Current Model Signal placement. This is the
   regression path the change is specifically meant to fix.
3. **Test gap - table extent does not prove sign-CF extent.** The suggested
   `tbl_trades` range assertion proves only that the open row belongs to the
   table; it cannot catch leaving conditional formatting at the old closed-row
   range. Since extending `G:I` is an explicit mechanical risk, assert the
   round-tripped conditional-formatting range covers both data rows (for the
   standard partial fixture, `G5:I6`) as well as asserting
   `tbl_trades.ref == "A4:I6"`.
4. **Non-blocking grounding correction.** The existing Open Trade section does
   write a string marker alongside date-formatted trade data, but it is not an
   Excel Table, so it does not itself establish mixed-type behavior *inside* a
   table. XlsxWriter/Excel Tables do not enforce a homogeneous column type, and
   a round-trip test of `tbl_trades` plus the `"open"` cell is sufficient to
   cover this; no design change is needed.
5. The `is_open and is_partial` predicate is otherwise correctly scoped. A
   completed terminal ME episode (`is_open=True`, `is_partial=False`,
   `as_of=None`) will take the ordinary date-writing path. The proposed table
   and CF row arithmetic is correct when `last_row` is the 0-based final data
   row: the first Excel data row is `_TRADES_LOG_HDR_ROW + 2`, and the last is
   `last_row + 1`. Freeze panes and column widths do not depend on the removed
   section. The merge remains Presentation-only and can comfortably stay under
   the xenon B/CC 10 gate without a helper.

NO-GO (resolve items 1-3 before implementation).

## Spec-review request #2 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/212-mod-merge-open-trade/spec.md (on branch
mod/merge-open-trade). This is a RE-REVIEW to confirm review #1's items folded
cleanly; the spec is now draft v2. All five items were accepted. What changed:
- Item 1 (returned-row rule): the Design now pins exact next-section return rows
  preserving the current spacer discipline. No-partial case returns `last_row + 2`
  (identical to today, so the all-closed Current Model Signal row is unchanged);
  partial case writes the note at `last_row + 1` and returns `last_row + 3` (note,
  spacer, next), mirroring today's `_write_open_trade`; empty-trades returns
  `_TRADES_LOG_TITLE_ROW`. The Tests now assert the exact Current Model Signal row
  in the partial and all-closed cases.
- Item 2 (open-only test): the Tests add an `_make_trades_report` variant yielding
  a single `is_open AND is_partial` episode, asserting the Trade Log heading/header
  render, the sole `tbl_trades` row with End Date "open", the note placement, and
  Current Model Signal placement - the removed-early-return regression path.
- Item 3 (CF vs table extent): the Tests now require asserting the round-tripped
  conditional-formatting range `G5:I6` explicitly AND `tbl_trades.ref == "A4:I6"`
  for the standard partial fixture, not just table membership.
- Item 4 (mixed-type wording): the Design's mixed-type note is corrected - it no
  longer claims the current section proves in-table behavior; a `tbl_trades`
  round-trip test plus the "open" cell covers it.
- Item 5 (xenon): the Constraint now states no helper is needed (per your
  confirmation), verify with the gate post-implementation.

Scrutinize especially:
- That the pinned return rows are internally consistent and reproduce today's
  all-closed layout exactly (no off-by-one in `last_row + 2` vs the current
  `_write_trade_log` return), and that the partial-case note row (`last_row + 1`)
  and return (`last_row + 3`) leave exactly one spacer before Current Model Signal.
- That the concrete test anchors (partial: note row 7, signal row 8 (0-based);
  table `A4:I6`; CF `G5:I6`) match the row constants `_TRADES_LOG_TITLE_ROW = 2`,
  `_TRADES_LOG_HDR_ROW = 3` and the two-trade fixture.
- That the open-only variant is realistic against how Analytics builds
  `report.trades` (a lone `is_open AND is_partial` episode with no closed trades).

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-08-19)

1. No blocking findings. The revised return-row rules match the current spacer
   discipline. With the standard two-trade fixture, `last_row` is 5 (0-based):
   `tbl_trades` is `A4:I6`, sign-CF is `G5:I6`, the partial note is written at
   row index 6 / Excel row 7, row index 7 / Excel row 8 is blank, and Current
   Model Signal starts at row index 8 / Excel row 9. With no partial trade, the
   return remains `last_row + 2` = row index 7 / Excel row 8, exactly matching
   today's all-closed layout.
2. The open-only path is realistic: Analytics can segment the entire live
   window into one holding episode and mark that sole final episode open and
   partial. For that case, `last_row` is 4: the data row is Excel row 5, the
   note is Excel row 6, Excel row 7 is the spacer, and Current Model Signal is
   Excel row 8. The fixture variant should construct or renumber that sole
   trade as `number=1`, rather than merely slicing the existing fixture's trade
   #2; the required `A5 == 1` assertion already guards this detail.
3. The revised tests now cover both independent extents: `tbl_trades.ref ==
   "A4:I6"` proves table membership and a `G5:I6` conditional-formatting
   assertion proves the open row receives sign formatting. The End Date and
   Duration assertions also provide the requested mixed-type table round trip.
4. The `is_open and is_partial` predicate still targets exactly the in-flight
   partial episode. A completed final ME episode follows the ordinary date path
   despite `is_open=True`. Empty trades retain the existing defensive return of
   `_TRADES_LOG_TITLE_ROW`; freeze panes and widths remain independent of the
   removed section. The work stays within Presentation and the proposed control
   flow remains comfortably below the xenon CC 10 ceiling.
5. Minor wording note only: the spec's "note row 7" is Excel's 1-based row,
   while its "signal row 8 (0-based)" is a Python row index. The pinned formulas
   and the exact coordinates above make the intended layout unambiguous, so this
   does not block implementation.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-19)

Repo access assumed. The spec at issues/212-mod-merge-open-trade/spec.md is the
source of truth. It is GO (v3, approved for implementation) after two review
rounds.

The change, all in src/tassall/presentation/excel.py plus tests and one doc:
- Merge `_write_trade_log` and `_write_open_trade` into one Trade Log table writer
  that renders every trade in `report.trades` order as a `tbl_trades` row, with the
  single `is_open AND is_partial` episode rendered via the existing
  `open_end=True` path (End Date = "open"); remove the standalone "Open Trade"
  section and the empty-`closed_trades` early-return so the open-only case still
  renders the table.
- Follow the spec's pinned return-row rule exactly (Design): no-partial returns
  `last_row + 2` (all-closed layout unchanged); partial writes the note at
  `last_row + 1` and returns `last_row + 3`; empty returns `_TRADES_LOG_TITLE_ROW`.
- Extend the single sign-CF `G:I` range and the `tbl_trades` extent over the open
  row (partial fixture: CF `G5:I6`, table `A4:I6`).
- Update `docs/layers/presentation.md` (Trades tab: three sections -> two).
- Tests per the spec's Tests section: rewrite `test_open_trade_only_for_partial_
  final_episode`, update `test_trades_sheet_order_log_and_signal_context`, add the
  open-only case (sole trade built with number=1), and add the explicit CF-range
  (`G5:I6`) and `tbl_trades.ref == "A4:I6"` assertions. Row coordinates in the spec
  are Excel 1-based.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch mod/merge-open-trade (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-19)

Implemented the approved v3 spec on `mod/merge-open-trade`:

- Merged the partial open episode into the single `tbl_trades` writer in report
  order, using the existing `open_end=True` rendering for exactly
  `is_open and is_partial`; removed the standalone Open Trade writer/section.
- Preserved the pinned empty, all-closed, and partial next-section row rules,
  and extended the table and contiguous `G:I` sign-CF range through the open
  row.
- Reworked the Trades-sheet tests for the merged layout and exact row anchors;
  added direct End Date/Duration, table-ref, CF-range, and realistic open-only
  coverage with the sole episode numbered 1.
- Updated `docs/layers/presentation.md` to describe the two-section Trades tab.

Verification:

- Focused Trades-sheet tests: `7 passed, 167 deselected`.
- Full suite: `2062 passed, 1 skipped`.
- `ruff format --check .`: 87 files already formatted.
- `ruff check .`: clean.
- `mypy src/`: clean (50 source files).
- `xenon --max-absolute B --max-modules B --max-average A src/`: clean;
  `_write_trade_log` is B (8), within the required ceiling.
- `pip-audit -r requirements.txt --desc`: no known vulnerabilities.
- Real partial-terminal CLI run:
  `.venv\Scripts\tassall.exe configs/test/tdm-test.ini --set source=YF
  --set start_date=2024-01-01 --set end_date=2025-12-15 --excel-results`.
  The generated Trades sheet round-tripped with `tbl_trades` = `A4:I12`, CF =
  `G5:I12`, final End Date `C12` = `"open"`, note at `A13`, no Open Trade
  heading, and Current Model Signal at `A15` after the spacer.

No push, PR, merge, or `main` operation was performed. Pre-existing unrelated
worktree changes were left unstaged and unchanged.
