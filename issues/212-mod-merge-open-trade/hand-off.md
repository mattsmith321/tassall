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
