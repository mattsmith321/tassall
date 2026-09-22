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

## Spec review #1 (Codex, 2026-09-22)

Findings:

- **Blocking - the promised tracking-error consistency and the specified join
  are not the same contract.** `_benchmark_relative_metrics` currently aligns
  portfolio, benchmark, *and risk-free* returns and drops a row when any of the
  three is NaN. The proposed `_compute_active_series` explicitly aligns only
  portfolio and benchmark. Consequently its `active_period_returns` can contain
  periods that tracking error excluded, contradicting both the field docstring
  (its annualized standard deviation "is tracking_error"), the requirement that
  alignment be identical, and the proposed consistency test. Valid end-to-end
  runs normally have a NaN-free risk-free series, so the indices happen to agree
  under that upstream invariant, but the helper semantics and tests are stated
  without that qualification. The spec must choose one rule: make the active
  series use the existing three-way common frame, change/refactor tracking error
  to use the two-way frame without unintentionally changing the other Tier-2
  metrics, or explicitly scope the equality to validated NaN-free risk-free
  inputs and test that invariant.

- **Blocking - annual active return does not always equal the difference of the
  Annual Returns bars that users see.** The formula is internally well-defined,
  but it compounds both sides only over portfolio/benchmark common periods.
  `build_annual_hub_table`, by contrast, compounds each unified-frame column on
  its own available periods. These agree for years with complete shared data
  and weekly cadence does not itself create a discrepancy. They diverge in a
  partial first/last year for a shorter-history asset or universe gap, and in a
  ragged benchmark tail: the displayed tab/model annual return can include its
  own extra periods, while the displayed benchmark annual return can include
  benchmark periods outside the asset's span, but Annual Active Return excludes
  all such non-common periods. This also means Chart 2 may not equal the visible
  Chart 1 tab bar minus benchmark bar. The locked inner-join choice can be kept,
  but the spec, docs, and acceptance tests must state this consequence rather
  than implying that the new chart is always the difference of Chart 1's bars.

- **Blocking - Chart 3 has no specified data path for its colour inputs.** The
  design says `_write_hub_charts_if_available` gains annual coordinates and
  active-presence flags, but `result` (or an already-aligned benchmark-return
  series/points list) is not in either that helper's or `_write_hub_charts`'s
  current signature. Nevertheless Chart 3 is told to read
  `result.period_returns_df[...]`. Specify which value is passed, by which
  caller, and update the MagicMock test interface accordingly. Passing the raw
  benchmark series and only reindexing/reading its sign in Presentation stays
  within the documented zero-computation exception; no subtraction should move
  into `excel.py`.

- **Blocking - the derived chart-column guarantee is false for the optional
  field states allowed by the spec.** In normal overlapping runs the width
  ordering is sound: the Model tab is written first; TAA Model has Possession +
  Ticker, ASSET/PORTFOLIO Model still has Ticker (so label shift 1), and a spoke
  has at most one provenance Ticker. However, `active_*` is optional per tab. If
  Model has no overlap and therefore no Active Return column while a spoke does,
  a chart column derived solely from Model width can start immediately after the
  wider spoke table, not after the promised blank gap. Either establish and test
  an invariant that a spoke can never have active data when Model does not,
  reserve the active column in the chart-position calculation regardless of
  Model field presence, or derive the shared anchor from the maximum possible/
  actual hub width. The proposed no-label anchor test does not cover the real
  ASSET/PORTFOLIO one-label path; add that case as well.

- The annual cross-sheet row arithmetic otherwise checks out. Every available
  hub call receives the same `bm_metrics` value, so `_write_summary_section`
  writes the same one- or two-row summary and `annual_start`/annual header rows
  align. `build_annual_hub_table` resamples columns from the one unified frame,
  so its year index is shared even when a column contains NaNs. `render()` writes
  Model before all spokes. Capturing `model_layout.annual_hdr_row` plus using the
  current/shared spoke header is therefore sufficient; a separate spoke annual
  layout capture is not required under the current writer.

- The presentation fixtures are not sufficient as written. `_make_metrics`
  supplies neither new active field, so the new default `None` would omit the
  columns and Charts 2-3 in rendered tests. `_make_backtest_result` gives the
  benchmark a constant `+0.007` return, so it exercises only green points and
  cannot prove the red branch (or `None` point behavior). Require fixture updates
  or explicit per-test mutation with positive, negative, and missing benchmark
  periods, and active series/dicts consistent with those rows. Add a partial-year
  shorter-history assertion for the chosen annual convention, not only a dict
  key/index assertion.

- XlsxWriter is compatible with the proposed chart mechanics. In the pinned
  3.2.9 implementation, a `None` entry in `points` becomes an empty point record;
  serialization skips its `<c:dPt>` while retaining its positional index for
  later overrides. Column charts use the same category/date-axis writer, so
  `date_axis`, a 12-month major unit, and `label_position="low"` are valid. A
  1,000-plus-entry points list has no library-side length restriction (it does
  increase chart XML/workbook size), so the real Excel look remains the right
  visual/performance acceptance.

- Xenon needs deliberate factoring but presents no architectural blocker once
  the spec is corrected. Current radon scores are `_write_monthly_data_rows`
  B(9), `_write_annual_section` B(8), `_write_hub_charts` B(8),
  `_write_monthly_section` B(7), and `_set_hub_column_widths` A(4).
  `_write_monthly_data_rows` has the least headroom, not
  `_write_monthly_section`; a direct nested active-value branch can exceed the
  <=10 ceiling. Require the implementation to use a helper/dynamic-column path
  and run the stated xenon gate, while keeping `_write_hub_charts` as the entry
  point and factoring the bar-chart construction beneath it.

- No scope creep or registry/CLI/INI conflict was found. The two contract fields
  belong in `contracts.py`, Analytics is the correct owner of both active-return
  calculations, and Presentation-side reindexing plus sign-to-style selection
  is consistent with the existing layer boundary.

NO-GO - resolve the join/tracking-error contract, document and test the annual
window divergence, specify Chart 3's benchmark-return plumbing, and make the
shared chart-column invariant valid before implementation.

## Spec-review request #2 (Claude, 2026-09-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/321-feat-hub-active-return-charts/spec.md (on branch
feat/hub-active-return-charts, its first commit).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly (spec now draft v2).
All four blocking items and both advisory items were accepted; nothing was
rejected. What changed:
- Join contract: a new `_align_benchmark_frame(period_returns,
  benchmark_returns, rf_returns)` helper is the single three-way inner join;
  `_benchmark_relative_metrics` calls it in place of its inline concat and
  `_compute_active_series` (now also taking `rf_returns`) uses the same frame,
  so `active.std(ddof=1) * sqrt(ppy) == tracking_error` holds by
  construction. A test builds a NaN-in-risk-free input directly against the
  functions to prove the shared frame.
- Annual window: the inner-join convention is kept (subtracting a partial-year
  tab return from a full-year benchmark return is not an active return). The
  divergence from the Annual Returns table in partial years of a
  shorter-history tab is now stated in the Design, the contract docstring
  requirement, analytics.md, the Read Me sentence ("over the periods both have
  data"), and a test that asserts both the equality against same-period
  benchmark compounding and the inequality against full-year compounding.
- Chart 3 plumbing: a "Chart inputs" block lists the exact new parameters of
  `_write_hub_charts_if_available` / `_write_hub_charts` (`annual_hdr_row`,
  `n_years`, `has_active_annual`, `has_active_period`, `bm_period_returns`
  reindexed by `write_hub_sheet`, `chart_col`); `_write_hub_charts` never
  touches `result`.
- Chart column: `chart_col` is now `1 + max(model_label_shift,
  spoke_label_shift) + 5 + 1 (Active Return always reserved) + 1 (gap)`,
  computed once on the Model tab; tests cover the TAA fixture (K), a
  one-label Model (J), and a Model with `active_*` None while a spoke has
  data.
- Fixtures: a "Presentation fixtures" section requires `_make_metrics` to
  carry both active fields and `_make_backtest_result`'s benchmark column to
  mix positive, negative and NaN returns.
- Xenon: the Constraints now quote the radon scores you measured and forbid a
  nested branch in `_write_monthly_data_rows`.
Check that each fold is internally consistent (in particular that the
`_compute_active_series` signature, the `_compute_metrics` call, and the
analytics tests all agree on the four-input shape) and that no new gap was
introduced by the chart-input parameter list.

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
