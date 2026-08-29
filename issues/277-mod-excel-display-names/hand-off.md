# Hand-off log - #277 mod/excel-display-names

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/277-mod-excel-display-names/spec.md (on branch
mod/excel-display-names, its first commit).
Scrutinize especially:
- The out-of-scope claim that nothing outside excel.py's Performance Summary
  consumes the benchmark `MetricsResult.model_name` ("YF:SPY"), and that
  `build_summary_row` has no callers outside excel.py (orchestrator imports
  only `format_effective_window`). Both were verified by grep on 2026-08-29;
  re-verify against current code.
- Design item 5: changing the visible `tbl_metrics` headers to dynamic
  strings while keeping the internal DataFrame keys stable. Check the
  xlsxwriter named-table column constraints (uniqueness/emptiness) and
  whether a pathological model name (e.g. a model literally named "Metric")
  needs guarding or can be dismissed.
- Design item 2/3 threading: `model` must reach `_hub_chart_series_specs`
  and the title builder without disturbing the benchmark-sheet-existence
  gating (`hub_sheet_names`, `col_key != bm_ticker`) that prevents
  xlsxwriter unknown-worksheet warnings, and without changing the canonical
  series order (#130).
- Design item 4: the Offensive/Defensive summary Name change (lowercase
  internal key -> tab name). Confirm nothing keys on the current lowercase
  cell values.
- Design item 7: the em-dash placeholder at excel.py:1386 is a sentinel
  compared at excel.py:2998/3001 - confirm the spec's all-three-together
  instruction covers every occurrence.
- Line-number references and the test-impact inventory against the current
  file state.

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
