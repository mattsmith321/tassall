# Hand-off log - #314 per-asset Excel tabs opt-in

## Spec-review request #1 (Claude, 2026-09-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/314-mod-excel-asset-tabs/spec.md (on branch
mod/excel-asset-tabs, its first commit).
Scrutinize especially:
- D3's claim that the benchmark cross-sheet chart series survives suppression
  purely because `hub_sheet_names` is derived from the reduced
  `asset_sheet_names`: trace `_write_hub_charts_if_available` (excel.py:2491)
  and `_hub_chart_series_specs` (excel.py:2288) and confirm nothing else in the
  Model / Offensive / Defensive / Signals / Metrics tabs references an asset
  sheet by name (cross-sheet formulas, CF anchors, defined names) that would
  now dangle. Check MODEL|Section benchmarks (#258) as well as bare tickers.
- D2's seam table: is every place `excel_results` travels covered, including
  the `RunTask` 7-tuple becoming an 8-tuple and every test fixture that builds
  or unpacks it? Is there any path (verify, sweep, `--all`) where the new
  boolean could be dropped silently?
- D1's derivation `excel_results = args.excel_results or
  args.excel_results_with_assets`: confirm `_auto_open_per_model` and the
  50+-run `--excel-summary` auto-enable are genuinely independent of the Excel
  flags so "implies --excel-results" holds for auto-open and batch behavior.
- D4's Read Me split: the test mirror `_EXPECTED_READ_ME_CONTENT`
  (tests/presentation/test_excel.py:150) and the row-position assertions
  (1699-1705) - does the spec's "same cells as today" claim hold for both
  states?
- Test list T1-T10: any missing edge (benchmark == a universe member,
  benchmark == risk-free, empty `asset_metrics`, buy-and-hold ASSET /
  PORTFOLIO strategies where `_show_risk_free_tab` is False)?
- Complexity budget: `render()` is already long; does the spec keep it under
  the xenon gate (max-absolute B, CC <= 10)?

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
