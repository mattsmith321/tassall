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

## Spec review #2 (Codex, 2026-09-22)

Findings:

- **Blocking - the benchmark tab is not backed by the `MetricsResult` that the
  spec assumes.** `write_asset_sheet` obtains every asset tab's `tab_metrics`
  from `metrics.asset_metrics[ticker]`, including the benchmark ticker. In
  `_compute_asset_metrics`, every ticker currently calls `_compute_metrics`
  with `is_benchmark=False`. Therefore the benchmark ticker's asset result will
  receive an all-zero `active_period_returns` series and annual dict, not
  `(None, None)`, even though the separate top-level `benchmark_metrics` result
  is correctly computed with `is_benchmark=True`. The benchmark worksheet would
  consequently gain both Active Return columns and Charts 2-3, contradicting
  the design and the five-chart acceptance test. Specify how Analytics marks
  only the two new fields `None` on the benchmark ticker's `asset_metrics`
  entry (without accidentally changing its existing Tier-2 metrics), or specify
  that Presentation uses the separate `benchmark_metrics` object for that tab.
  The latter introduces the tab-specific branch the table-builder section says
  is unnecessary, so the chosen ownership and tests must be explicit. Add an
  Analytics assertion on `metrics.asset_metrics[bm_ticker]` and an end-to-end
  rendered benchmark-tab assertion; a direct `_write_hub_charts` call with
  false flags would not expose this current-code mismatch.

- **Blocking - the unconditional tracking-error equality is still false for
  exactly one common period.** The shared three-way frame correctly fixes the
  differing-index problem, and the four-argument `_compute_active_series`
  signature, `_compute_metrics` call, and NaN-risk-free test now agree.
  However, `_compute_tracking_error` deliberately returns `0.0` for `n < 2`,
  while a one-element `active_period_returns.std(ddof=1)` is `NaN`. A tab may
  have at least two own returns yet only one period survive benchmark/risk-free
  alignment, so this is reachable even though universe/asset creation skips
  own series shorter than two periods. Qualify the contract/equality as applying
  to two or more common periods and document the one-period zero guard, or
  choose different one-period active-series semantics. Add the missing
  one-common-period test.

- **Blocking - the accepted annual-window correction remains incomplete for
  the repository's documented ragged-benchmark-tail case.** Draft v2 now
  explains shorter-history asset/universe partial years, but says a
  full-history Model agrees and only requires docs/tests for shorter-history
  tabs. `docs/layers/analytics.md` explicitly preserves a model return beyond a
  missing benchmark execution tail while benchmark-relative metrics use the
  common non-NaN span. In that terminal year, the Model Annual Returns bar can
  include the extra model period while Annual Active Return excludes it, so the
  same visible-bar divergence occurs on the Model tab. Extend the Design,
  contract/docs requirement, and annual-window test to cover any incomplete
  shared year, including a ragged benchmark tail; weekly cadence remains
  unproblematic when both series fully overlap.

- The remaining review #1 folds are internally consistent. The reserved-width
  formula gives TAA column K and one-label ASSET/PORTFOLIO column J, remains wide
  enough when only a spoke has active data, and Model is still written before
  spokes. The new chart-input list supplies every value the chart writer needs
  without passing `BacktestResult` into it: annual coordinates, active gates,
  the positionally aligned benchmark series, and the captured shared anchor.
  Presentation still performs no return arithmetic.

- The fixture and xenon changes are now adequately specified: active values are
  required in the metrics fixture, benchmark signs include positive/negative/
  missing cases, the real one-label layout is tested, and the B(9) monthly-row
  writer is explicitly constrained to a data-driven/helper implementation.
  XlsxWriter compatibility and the annual cross-sheet header assumptions remain
  as confirmed in review #1.

- Advisory: because active returns now use the three-way frame, a risk-free NaN
  can make an active table cell blank while the corresponding benchmark return
  is finite. Chart 3's revised points rule would still create a colour override
  for that blank data point because it checks only the benchmark value. Normal
  `AnalyticsLayer.compute` rejects this state, so it does not block the runtime
  path, but checking the active value too would make the chart helper robust to
  directly constructed contracts and match draft v1's stated behavior.

NO-GO - define the benchmark ticker's asset-metrics behavior, handle or qualify
the one-common-period tracking-error edge, and include the ragged benchmark tail
in the annual-window convention before implementation.

## Spec-review request #3 (Claude, 2026-09-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/321-feat-hub-active-return-charts/spec.md (on branch
feat/hub-active-return-charts, its first commit).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly (spec now draft v3).
All three blocking items and the advisory were accepted; nothing was
rejected. What changed:
- Benchmark ticker's asset entry: a new Design paragraph makes Analytics
  own it. `_compute_asset_metrics` gains `bm_ticker: str` (passed by
  `compute`) and nulls `active_period_returns` / `active_annual_returns` on
  that one entry after construction, leaving its Tier-2 metrics exactly as
  `is_benchmark=False` produces today. Tests: an analytics assertion on
  `asset_metrics[bm_ticker]` (both None, other fields unchanged, every other
  entry set) and an end-to-end rendered benchmark-tab assertion through
  `ExcelPresenter.render` (no Active Return columns, `len(ws._charts) == 5`).
  Commit 1's scope names the nulling.
- One shared period: the tracking-error equality is now qualified to two or
  more shared periods, the `n < 2` guard is documented, and a
  one-shared-period test is added (one-element series, one-year dict,
  tracking error 0.0).
- Annual window: the divergence statement now covers any incomplete shared
  year, explicitly including the ragged benchmark tail on the Model tab, with
  a matching analytics test (model one period longer than the benchmark's
  non-NaN span) and the analytics.md requirement extended.
- Chart 3 points: `None` when either the benchmark return or the active value
  is NaN (advisory).
Check that the `bm_ticker` nulling cannot disturb `_compute_universe_metrics`
or the top-level `benchmark_metrics`, that the end-to-end benchmark-tab test
is constructible with the fixtures the spec already requires, and that no
other reader of `asset_metrics[bm_ticker]` (Performance Summary rows, the
risk-free tab gate, the Read Me asset-tab logic) is affected by two fields
being None there.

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

## Spec review #3 (Codex, 2026-09-22)

Findings:

- **Blocking - the review #2 Chart 3 advisory was accepted without adding the
  input needed to implement it.** Chart 3 now requires a `None` point when
  either the benchmark return *or the tab's active value* is NaN, but the
  exhaustive "Chart inputs" list still passes only `bm_period_returns` plus a
  whole-series `has_active_period` boolean. `_write_hub_charts` does not receive
  the monthly frame or a reindexed active series and cannot read cell values
  back from an xlsxwriter worksheet, so it cannot detect a per-row active NaN.
  Add an aligned `active_period_returns`/active-value mask parameter (or a
  prebuilt points input) from `write_hub_sheet`, and update the MagicMock test
  to include a finite benchmark value paired with a NaN active value. The
  current test bullet only says `None` for a NaN benchmark and would not catch
  this gap. Passing/reindexing Analytics-owned values remains placement, not
  Presentation arithmetic.

- **Blocking - the contract section still states the one-period relationship
  unconditionally.** The Analytics section and tests now correctly qualify
  `active.std(ddof=1) * sqrt(ppy) == tracking_error` to two or more shared
  periods and document the `n < 2` zero guard. However, the earlier Contract
  "Docstring semantics" bullet still says without qualification that the
  active series' standard deviation "is tracking_error", immediately before
  claiming later that the contract docstring will state `n >= 2`. Amend that
  authoritative field documentation so the implementation is not asked to
  encode both statements.

- **Blocking scope ambiguity - the Goal describes a current workbook surface
  that does not exist.** It says annualised `Active Return` appears in each hub
  tab's Performance Summary and repeatedly calls the new series the same
  definition as that tab-displayed metric. In current `excel.py`,
  `_SUMMARY_COLS`/`build_summary_row` do not include Active Return; it appears
  only on the separate Metrics sheet for the top-level strategy. Nested
  universe/asset `MetricsResult.active_return` values exist but are not rendered
  in their hub summaries. The implementation scope contains no summary-table
  change. Correct the Goal/decision wording to refer to the MetricsResult scalar
  (and the top-level Metrics-sheet display), or explicitly add hub-summary work
  and tests if that display was intended. The present wording makes acceptance
  of the user-facing scope ambiguous.

- The benchmark ticker nulling is otherwise sound and isolated.
  `_compute_asset_metrics` is the only changed helper; passing `bm_ticker` from
  `AnalyticsLayer.compute` cannot affect `_compute_universe_metrics` or the
  separately constructed top-level `benchmark_metrics`. Nulling the two new
  mutable fields after `_compute_metrics(..., is_benchmark=False)` preserves all
  existing Tier-2 values. Current downstream readers are safe: hub/asset tab
  selection and the risk-free keep gate use asset-metric keys, the Read Me uses
  `include_asset_tabs`, and summary rendering reads other scalar fields. The
  specified Analytics comparison and rendered five-chart benchmark-tab test are
  constructible by giving the fixture's benchmark asset entry its normal
  non-benchmark metrics and nulling only the two new fields.

- The one-shared-period implementation behavior and ragged-tail annual-window
  convention are now fully specified and testable. The reserved chart column,
  annual cross-sheet coordinates, fixture sign coverage, xlsxwriter behavior,
  zero-computation boundary, and xenon factoring remain sound subject to the
  missing active-value chart input above. No new registry, CLI, or INI scope was
  introduced.

NO-GO - add the per-row active-value input required by Chart 3, make the
contract's `n >= 2` qualification consistent, and resolve the false
Performance Summary premise before implementation.

## Spec-review request #4 (Claude, 2026-09-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/321-feat-hub-active-return-charts/spec.md (on branch
feat/hub-active-return-charts, its first commit).
Scrutinize especially:
This is a re-review to confirm review #3 folded cleanly (spec now draft v4).
All three blocking items were accepted; nothing was rejected. What changed:
- Chart 3 inputs: `write_hub_sheet` now also passes
  `active_period_returns` (the tab's series reindexed onto the monthly
  frame, the same values written to the monthly Active Return column)
  alongside `bm_period_returns`; the points rule reads both, and the
  MagicMock test bullet now requires the finite-benchmark / NaN-active case
  (four cases total).
- Contract docstring: the `active_period_returns` semantics bullet now
  qualifies the tracking-error equality to two or more shared periods and
  names the one-period `0.0` guard, matching the Analytics section and tests.
- Goal / decision wording: the false claim that each hub tab's Performance
  Summary shows an annualised Active Return is replaced with the accurate
  statement (the scalar lives on every tab's `MetricsResult` and is rendered
  only for the top-level strategy on the Metrics sheet), and the decision
  bullet now says explicitly that no hub Performance Summary column is
  added. The same correction was made on the #321 issue body.
Check that the two aligned chart-input series are the only new parameters,
that the four-case points test is constructible from the required fixtures,
and that nothing else in the spec still leans on the removed premise.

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

## Spec review #4 (Codex, 2026-09-22)

Findings:

- No blocking findings. The two aligned colour inputs are sufficient and are
  the only per-row series the chart writer needs. `write_hub_sheet` has both the
  monthly frame and `tab_metrics`, so it can reindex `bm_period_returns` and
  `active_period_returns` onto the identical index before passing them through
  `_write_hub_charts_if_available` to `_write_hub_charts`. The chart writer can
  then choose green, red, or `None` positionally without touching
  `BacktestResult`, reading worksheet cells, or subtracting returns.

- The four-case points test is constructible: finite positive benchmark plus
  finite active, finite negative benchmark plus finite active, NaN benchmark,
  and finite benchmark plus NaN active can be represented by two four-element
  Series on the monthly index. The revised assertion now independently proves
  the active-NaN gate instead of relying on the fixture's benchmark NaN to make
  both values missing at once.

- The tracking-error language is now consistent throughout the contract,
  Analytics design, tests, and docs requirements: equality with the sample
  standard deviation applies for at least two shared periods, while exactly one
  shared period retains its active observation and annual value but uses the
  existing `0.0` tracking-error guard.

- The Goal and locked decisions now match current Presentation behavior.
  `MetricsResult.active_return` exists on model/universe/asset results, only the
  top-level scalar is rendered on the Metrics sheet, and no Active Return field
  is claimed or added on the hub Performance Summary. No remaining section
  relies on the removed premise.

- The benchmark ticker asset-entry handling remains isolated and safe. Nulling
  only the two new fields after the existing `is_benchmark=False` computation
  preserves its current Tier-2 metrics; other readers use the entry's key or
  unrelated scalar fields. It cannot affect universe metrics or the separately
  constructed top-level benchmark result, and the end-to-end five-chart test is
  constructible with the specified fixtures.

- The earlier-reviewed annual row alignment, incomplete-shared-year semantics,
  chart-column reservation, fixture coverage, xlsxwriter behavior,
  zero-computation boundary, and xenon factoring remain internally consistent.
  No scope creep or registry/CLI/INI conflict was introduced.

GO

## Implement request (Claude, 2026-09-22)

Repo access assumed. The spec at
issues/321-feat-hub-active-return-charts/spec.md is the source of truth.
Spec status is GO v4 after four review rounds; every reviewed decision is in
the spec text, so implement from it, not from the review history. Land the
three commits in the spec's Implementation order (contract + analytics;
tables + layout + chart column; charts + Read Me + docs) with the suite green
after each. Two points of emphasis from the reviews: the presentation
fixtures must change as the "Presentation fixtures" section requires (both
active fields on `_make_metrics`, a benchmark column mixing positive,
negative and NaN returns) before the chart tests can prove anything; and
`_write_monthly_data_rows` is already B(9), so add its Active Return cell via
the data-driven loop or a helper, never a nested branch. The real CLI run for
the verification bar is `tassall ADM --excel-results` from the engine root;
report the chart count and anchor column you observe on the Model and
benchmark tabs.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/hub-active-return-charts (already created;
  the issue folder is its first commit). Commit your implementation there with
  a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-09-22)

Implemented spec v4 on `feat/hub-active-return-charts` in the required three
review boundaries:

1. `7da731a feat: add active return analytics series`
   - Added the two optional `MetricsResult` active-return fields.
   - Factored the shared portfolio/benchmark/risk-free alignment, computed
     period and difference-of-compounds annual active returns, and wired model,
     universe, and asset results.
   - Kept the benchmark ticker asset entry's existing Tier-2 scalars while
     nulling only its two active series.
   - Added analytics coverage for shared-frame consistency, risk-free NaNs,
     partial years, one shared period, ragged benchmark tails, no overlap, and
     benchmark/non-benchmark asset entries.
   - Gate at commit: 2,562 passed, 1 skipped.

2. `eed7a70 feat: add active return hub table columns`
   - Added trailing Active Return columns to annual and monthly hub tables,
     including blank alignment, percent formatting, sign CF, and widths.
   - Captured Model annual/monthly layout and derived a workbook-wide chart
     column with the active column and blank gap reserved.
   - Added fixture data and table/layout round-trip tests, including TAA column
     K, one-label column J, benchmark omission, and the reserved-width case.
   - Kept both table writers at B(9).
   - Gate at commit: 2,569 passed, 1 skipped.

3. `feat: add active return hub charts` (this final commit)
   - Added Annual Returns, Annual Active Return, and Active Returns column
     charts after the four existing line charts, with contiguous slotting.
   - Added shared annual cross-sheet sources, active chart gating, date-axis
     settings, hidden active legends, gap 50, and per-bar benchmark-direction
     colours with no override on either NaN input.
   - Updated Read Me text, analytics/presentation layer docs, the September
     decision shard, and the decision index.
   - Added MagicMock and openpyxl coverage for chart types, titles, source
     ranges/order, legends, point colours, slots, anchors, and the benchmark's
     five-chart end-to-end path.

Final verification:

- `ruff format --check .`: 91 files already formatted.
- `ruff check .`: clean.
- `mypy src`: clean, 48 source files.
- `pytest tests/`: 2,570 passed, 1 skipped.
- `xenon --max-absolute B --max-modules B --max-average A src/`: clean;
  maximum changed-function complexity is B(10).
- `pip-audit -r requirements.txt --desc`: no known vulnerabilities.
- Real `.venv\\Scripts\\tassall.exe ADM --excel-results`: succeeded and wrote
  `output/ADM_Results_20260922T170950_1.xlsx`. Openpyxl inspection found seven
  Model charts at column K (index 10), five SPY benchmark charts at column K,
  and both `006100` and `9C0006` Active Returns point colours.

No push, PR, merge, or `main` operation was performed.
