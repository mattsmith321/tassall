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
