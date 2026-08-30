# Hand-off log - #279 signal-transparency Excel tabs

## Spec-review request #1 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/279-feat-excel-signal-tabs/spec.md (on branch feat/excel-signal-tabs, its first commit).
Scrutinize especially:
- The winner-CF migration arithmetic (spec D5): the claim that today's
  Possession-tab offset (`monthly_hdr_row - _POSSESSION_DATA_ROW`) lands
  date-for-date on the same-date hold row, and that the new
  `own_monthly_hdr_row - model_monthly_hdr_row` offset preserves exactly
  those semantics, including when the Model tab's Performance Summary is
  taller than a spoke's (coverage-gap rows). An off-by-one here silently
  mis-highlights every hub/asset tab.
- The generalized label-column shift (spec D4): every consumer of today's
  `ticker_shift` (header list, data-row writer, sign-CF column indices,
  `_set_hub_column_widths`, chart `dcol` refs) - is any consumer missed, and
  does the #210 shared-column width constraint survive a shift of 2?
- The chart placement change (spec D6): the fixed `_CHART_INSERT_COL = 9`
  claim that today's real workbooks always render charts at column J
  (`_CHART_START_COL = 8` + universal shift 1) - i.e. no placement change on
  real output.
- `RESULT_WORKSHEET_NAMES` blast radius (spec D1): all consumers of the
  tuple and of the retired `_SHEET_POSSESSION` unpack name; the Model Store
  #280 collision-gate test expectations; anything else in src/ or tests/
  hard-coding the "Possession" sheet name or `tbl_possession` table name.
- The D3 pick-frame assumptions: `decision_data.universe_assets` keys and
  `next_asset_1..N` column presence across strategies (XDM, BAA, and the
  buy-and-hold stubs), and whether the not-available fallback path is
  reachable exactly as specced for ASSET/PORTFOLIO workbooks.
- The claim that `_possession_asset_signal_col_letter` has no production
  call sites (spec D7) and that deleting it plus its tests loses nothing.
- The Constraints workaround for the contracts.py hard rule (NamedTuple or
  explicit parameters instead of a dataclass for the Model-tab layout
  record): confirm it does not violate the letter or spirit of the rule.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
