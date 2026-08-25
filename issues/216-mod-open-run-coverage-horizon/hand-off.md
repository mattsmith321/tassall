# Hand-off log - #216 open-run coverage horizon

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/216-mod-open-run-coverage-horizon/spec.md (on branch
mod/open-run-coverage-horizon, its first commit).
Scrutinize especially:
- The closed-run no-change guarantee: does the two-pass restructure of
  `_check_coverage` (market_data.py) really reproduce today's records
  byte-for-byte when `open_run` is False, including the no-valid-rows branch
  and gap ordering as tests observe them?
- The frontier definition's edge cases: single-ticker universes (frontier ==
  own last_valid, so an open run can never flag - is that acceptable and
  covered?), tickers present in config but absent from the price frame, and
  mixed-granularity comparisons via `_after_window_end`.
- The `CoverageGap.window_end` semantics change: any consumer beyond
  `_log_coverage_gaps` and excel's `has_trailing` that reads `window_end` and
  would be affected by it carrying the frontier for open runs.
- The months-short arithmetic in `_log_coverage_gaps` against a frontier
  `window_end` (same-month lag -> "0 month(s) short" - is the message still
  sensible, or does the wording need a floor/period-aware phrasing?).
- xenon headroom: `_check_coverage` is already large; check the suggested
  restructure keeps it at B or forces the helper extraction the spec allows.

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
