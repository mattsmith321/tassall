# Hand-off log - #291 partial last-row detection and signal marking

## Spec-review request #1 (Claude, 2026-08-31)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/291-fix-partial-freshness-signal/spec.md (on branch
fix/partial-freshness-signal, its first commit).
Scrutinize especially:
- The anchor-row and split semantics against the trading_calendar ownership
  seams (#223/#203/#222/#232): is "latest trading_calendar entry present in
  availability.index" the right comparison row for daily, weekly, and monthly
  models, and can an off-calendar trailing row (FRED holiday row, GC=F) still
  leak in as the anchor or distort the split?
- The composite-path wiring: `_emit_coverage=False` gating on the inner real
  fetch, the `exclude=` synthetic-MODEL set, and the constituent result
  cache - check for both double emission and lost detection (a model routed
  through fetch_composite because of a MODEL benchmark must keep detection on
  its real ranked tickers).
- The valid_from/valid_to config-intended-absence exclusion: the availability
  mask conflates config masking with missing data, and the spec re-derives
  intent from configs - confirm this cannot misclassify either way on the
  anchor row.
- The trailing-gap dedupe (step 6) ordering and the "no True rows" skip
  (step 4) - no ticker should ever carry both a trailing and a partial gap,
  and none should silently escape both.
- `CurrentModelSignal.awaiting` backward compatibility (default-empty field,
  frozen-vs-mutable dataclass reality in contracts.py) and the TAA-only
  presentation surfaces (ASSET/PORTFOLIO get CLI-only, no Excel marking).
- The Excel mechanics: writing `warn_bg` on blank terminal cells inside the
  named tables (tbl_possession_signals etc.) without disturbing existing
  conditional-format ranges, and the new Bad-palette style following the
  palette-block conventions.
- The xenon complexity gate (max-absolute B, CC <= 10) on
  `_detect_partial_last_row` as specced.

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
