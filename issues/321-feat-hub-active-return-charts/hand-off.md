# Hand-off log - #321 hub active-return charts

## Spec-review request #1 (Claude, 2026-09-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/321-feat-hub-active-return-charts/spec.md (on branch
feat/hub-active-return-charts, its first commit).
Scrutinize especially:
- The cross-sheet annual references for chart 1. The spec asserts every hub
  tab's Annual Returns table shares one year index and that spoke tabs share
  an annual header row with the current tab (the same assumption the monthly
  cross-sheet series make). Check `build_annual_hub_table` and
  `write_hub_sheet`'s row arithmetic (summary height with/without the
  benchmark row, `annual_start`) for any tab where that breaks, and whether
  `_ModelTabLayout.annual_hdr_row` is sufficient or a spoke layout capture is
  also needed.
- The derived chart column. `chart_col` is computed once on the Model tab
  from its monthly table width and reused on every spoke. Confirm the Model
  tab is always written before spokes (so `model_layout` exists when spokes
  need it), what happens on ASSET / PORTFOLIO models where the Model tab has
  no Possession column, and that a spoke whose own table is wider than the
  Model's cannot occur.
- The annual active-return convention. The spec defines it as the difference
  of two annual compound returns over the *inner-joined* periods, while the
  annual table's Return column compounds the tab's own full series. Confirm
  these agree for every tab type (model, universe, asset with shorter
  history, weekly cadence) or state where they diverge.
- xlsxwriter `points` on a column series with `None` entries and long
  histories (weekly models, 1000+ bars): confirm the API accepts `None` as
  "no override" and that the category date axis options carried over from
  the line charts are valid for a column chart.
- Zero-computation boundary: the only Presentation-side rule is reading the
  benchmark return's sign for bar colour. Check nothing else in the spec
  quietly puts arithmetic in excel.py.
- Xenon headroom in `_write_hub_charts`, `_write_monthly_section`,
  `_write_monthly_data_rows`, `_write_annual_section`, and
  `_set_hub_column_widths` given the additions.
- Test coverage against the `_make_backtest_result` / `_make_metrics`
  fixtures in tests/presentation/test_excel.py: whether the fixtures carry
  enough benchmark data to exercise the inner join and the per-bar colours.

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
