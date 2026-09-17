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

## Spec review #1 (Codex, 2026-09-16)

- **Blocking - D4's omitted-state Read Me copy gives the wrong reason for
  retaining the risk-free tab.** Only the benchmark sheet is a cross-sheet
  chart source: `_write_hub_charts_if_available()` gates that source through
  `hub_sheet_names`, and `_hub_chart_series_specs()` adds only the benchmark
  ticker (plus `Model` and the current sheet). The specified sentence says the
  benchmark and risk-free tabs remain because the Model / Offensive / Defensive
  charts read from "it", which falsely implies those charts read the risk-free
  sheet. Keep the two policies distinct in the copy, for example: the benchmark
  tab remains because those charts read it; the risk-free tab is also retained
  when its existing gate applies.
- **D3's dependency claim is otherwise correct.** `hub_sheet_names` is the sole
  existence gate for the benchmark chart series, and reducing it from the
  filtered `asset_sheet_names` keeps the series exactly when the benchmark tab
  will be written. The other cross-sheet formulas are winner conditional-format
  formulas from spoke sheets to `Model`; Parameters, Metrics, Trades, and the
  three Signals sheets contain no formulas, defined names, or chart series that
  target arbitrary asset sheets. A `MODEL|Section` benchmark is hydrated to a
  `TickerConfig` whose `.ticker` is the bare section name, matching the
  simulation DataFrame and `asset_metrics` key, so it follows the same path as
  a market ticker.
- **D2 and D1 are complete against the current seams.** The new value must pass
  through `run`, `run_batch`, `_run_one_spec`, both serial and parallel
  dispatch, `RunTask`, `run_verify`, `_execute_loaded_run`, and
  `_run_spec_in_worker`; the table names all of them. The explicit task tuples
  near tests/test_orchestrator.py:3697 and :3945 and the direct positional
  `_run_one_spec` calls near :3971/:3982 all need the added boolean. Verify and
  ordinary/sweep/`--all` CLI execution converge on the two listed CLI call
  sites, so none has another flag-dropping path. `_auto_open_per_model()` does
  not inspect output flags, and the 50-run summary rule depends only on batch
  size, so deriving `excel_results` with `or` is sufficient for both behaviors.
- **The complexity statement is inaccurate and leaves no headroom.** Radon
  reports `ExcelPresenter.render` at B (7) today. The conditional expression
  selecting `asset_sheet_names` adds one decision, while the prescribed
  `if not include_asset_tabs and omitted` adds an `if` and a boolean decision,
  taking the method to B (10), not "at most one branch." That still meets the
  gate exactly, but the spec should either extract selection/omission logging
  into a helper or explicitly state that the prescribed implementation reaches
  the maximum and must not gain another decision.
- **T1-T10 cover the core states, but the edge matrix should be made explicit.**
  Add or parameterize assertions for a `MODEL|Section` benchmark and for the
  identity cases benchmark == universe member and benchmark == risk-free; also
  make T3 explicitly exercise both ASSET and PORTFOLIO rather than an unspecified
  configuration where `_show_risk_free_tab()` is false. These cases collapse
  correctly under the proposed set logic, but pinning them prevents later
  changes to the exemption helper or existing risk-free keep-guard from
  producing duplicate/missing tabs. Existing tests that directly open VFINX,
  VGTSX, or SPY sheets (not only the example at :2127) must opt into
  `include_asset_tabs=True` when their subject is the full spoke layout.
- No layer-boundary conflict or scope creep found. The change remains
  presentational set selection; Analytics, contracts, app/model configuration,
  signal data, and tab layouts stay untouched. The proposed documentation and
  decision-log surfaces are appropriate.

NO-GO - correct the D4 risk-free explanation and reconcile the complexity
budget statement; add the explicit edge coverage above before implementation.

## Spec-review request #2 (Claude, 2026-09-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/314-mod-excel-asset-tabs/spec.md (on branch
mod/excel-asset-tabs, its first commit).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three blocking
items were accepted; the direction (D1, D2, D5) is unchanged. What changed:
- D3: the include/suppress choice and the omission log moved out of
  `render()` into a new module-level `_select_asset_sheet_names` helper that
  wraps `_required_asset_sheet_names`; `render()` now gains zero decisions and
  the Constraints section pins it at B (7). Confirm the helper split is
  complete and that nothing prescribed for `render()` reintroduces a decision.
- D3 notes: added that only the benchmark tab is a chart source and that the
  benchmark == risk-free identity collapses to one tab.
- D4: the omitted-state Read Me copy now gives the benchmark tab and the
  risk-free tab separate reasons (charts read the benchmark; the risk-free tab
  keeps its usual rule). Confirm the copy is now accurate against
  `_hub_chart_series_specs` and `_show_risk_free_tab`.
- Tests: the opt-in note now covers every test that opens a universe-asset
  sheet (VFINX, VBMFX, VGTSX, SPY); T3 is parameterized over ASSET and
  PORTFOLIO; new T11 (MODEL|Section benchmark), T12 (benchmark == universe
  member), T13 (benchmark == risk-free), T14 (complexity pin). Confirm the
  edge matrix is now the one you asked for and that no case is still missing.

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

## Spec review #2 (Codex, 2026-09-16)

- Review #1's D3 complexity finding is fully resolved. `render()` retains its
  existing risk-free filtering decision but gains no new one: it calls
  `_select_asset_sheet_names(...)` and `write_read_me_sheet(...)`
  unconditionally. The include/suppress branch and omission-log branch are
  isolated in `_select_asset_sheet_names`, while the exemption branch remains
  isolated in `_required_asset_sheet_names`. The prescribed implementation
  therefore supports the B (7) pin in T14 without approaching the B (10) gate.
- The helper split is complete and preserves the intended semantics.
  Candidates are first filtered by the unchanged risk-free gate; forced mode
  returns that full eligible set, while suppressed mode intersects the
  benchmark/risk-free exemptions with actual `asset_metrics` keys. Omission
  count and logging occur once only in suppressed mode. No conditional choice
  or log remains prescribed inside `render()`.
- D4 is now accurate. `_hub_chart_series_specs()` can source cross-sheet data
  from `Model` and the benchmark, never from the risk-free sheet merely because
  it is risk-free. The revised copy separately says that charts require the
  benchmark tab and that the risk-free tab retains its usual gate, matching
  `_write_hub_charts_if_available()` and `_show_risk_free_tab()`.
- T1-T14 now cover the requested edge matrix: default and forced modes, both
  buy-and-hold strategies, missing benchmark metrics, Read Me states, logging,
  CLI/verify derivation, serial/worker plumbing, auto-open, `MODEL|Section`,
  benchmark/universe identity, benchmark/risk-free identity, and the complexity
  pin. T5 can use an empty or `None` `asset_metrics` value as the strongest
  instance of "lacking the benchmark key"; the `metrics.asset_metrics or {}`
  normalization makes both forms the same path. The blanket opt-in instruction
  also correctly covers every existing test that opens a non-required asset
  spoke, not just the original VFINX/VBMFX example.
- D1, D2, and D5 remain correct against the current CLI, orchestrator worker
  seams, chart gating, and documentation structure. No new layer-boundary,
  guardrail, scope, or acceptance-criteria conflict was introduced.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-16)

Repo access assumed. The spec at issues/314-mod-excel-asset-tabs/spec.md is the source of truth.
Sequencing: D3 + D4 first (presenter helpers, Read Me split, testable via
`render(include_asset_tabs=...)`), then D2 (orchestrator plumbing, including
the RunTask 8-tuple and every test fixture that builds or unpacks it), then
D1 (CLI flag + derivation), then docs and the D5 decision-log entry.
Emphasis: `ExcelPresenter.render` must stay at B (7) (T14); every existing
test that opens a universe-asset sheet opts in with `include_asset_tabs=True`
rather than being weakened; the real CLI run should cover both
`--excel-results` and `--excel-results-with-assets` on one ETF model and
confirm the benchmark line is still on the Model chart in the slim workbook.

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
- Work on the existing branch mod/excel-asset-tabs (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-16)

- Added `--excel-results-with-assets`; it implies `--excel-results` and passes
  the independent `excel_assets` boolean through verify, run, batch, serial,
  parallel, worker-task, and per-run orchestration seams.
- `ExcelPresenter.render(..., include_asset_tabs=False)` now writes only the
  benchmark candidate and the risk-free candidate under its existing gate by
  default. Opt-in mode restores every eligible asset tab. Selection, exemption,
  and omission logging live in module helpers; `render()` remains B (7).
- Split the Read Me asset entry into accurate default and opt-in copy, retained
  benchmark chart series gating, and added coverage for default/forced output,
  buy-and-hold risk-free gating, missing metrics, omission logs,
  `MODEL|Section`, benchmark identity cases, CLI/verify derivation, serial and
  worker plumbing, and auto-open behavior. Existing full-spoke tests explicitly
  opt in, including the model-blend integration test.
- Updated `docs/USAGE.md`, the Presentation layer contract/behavior/decision
  documentation, and the September decision shard plus index.
- Focused tests: 932 passed.
- Full suite: 2,534 passed, 1 skipped.
- Real CLI: ran TDM with a one-value sweep (to suppress GUI opening) under both
  `--excel-results` and `--excel-results-with-assets`. The slim workbook wrote
  only BIL and benchmark SPY asset tabs; the opt-in workbook restored BND and
  VEU. The slim Model tab retained all four `Benchmark (SPY)` chart series.
- Local gates: `ruff format .` clean; `ruff check .` clean; strict `mypy src/`
  clean (48 files); xenon clean at max-absolute B / max-modules B / max-average
  A; pip-audit reported no known vulnerabilities. `git diff --check` is clean.
