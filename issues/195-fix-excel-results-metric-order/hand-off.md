# Hand-off log - #195 fix: --excel-results Performance Summary metric order

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-18)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/195-fix-excel-results-metric-order/spec.md (on branch
fix/excel-results-metric-order, its first commit).
Scrutinize especially:
- That the fix location is right: confirm `_SUMMARY_COLS` (not the
  `build_summary_row` dict) is what actually drives the rendered column order in
  the `--excel-results` Performance Summary, and that the `build_summary_row`
  values are looked up by name downstream (so its key order is truly cosmetic).
- That the canonical target order in the spec faithfully mirrors `_SUMMARY_HEADER`
  in src/tassall/orchestrator.py after dropping the batch-only `Data Source`
  column - i.e. CAGR, Max Drawdown, Sortino, UPI, Std Dev, Best Year, Worst Year,
  Sharpe, Market Correlation, Ulcer Index.
- That the three classification frozensets (`_SUMMARY_PCT_COLS`,
  `_SUMMARY_CURR_COLS`, `_SUMMARY_RATIO_COLS`) are genuinely order-independent and
  still cover every metric column after the reorder - no metric left unformatted.
- That nothing else in excel.py depends on the current `_SUMMARY_COLS` ordering
  by index/position (table ranges, `_add_table`, conditional formatting, copy-
  paste column slices) in a way the reorder would silently break.
- Whether the added order-pinning test is the right regression guard and no
  existing test encodes the OLD order in a way that should be updated too.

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
