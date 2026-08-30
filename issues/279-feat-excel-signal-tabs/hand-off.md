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

## Spec review #1 (Codex, 2026-08-30)

Findings:

1. **BLOCKER - D4's possession-column presence rule does not distinguish TAA
   from buy-and-hold.** The spec says to include the Model `Possession` column
   when `result.allocations.possession` has any non-NaN value, while also saying
   ASSET/PORTFOLIO workbooks have no possession concept and remain unchanged.
   Both buy-and-hold allocation builders deliberately populate that series with
   `"offensive"` on every row (`buy_and_hold.py:144,239`). Implementing the
   stated rule therefore adds the column to both non-TAA strategies, returns a
   possession letter in the Model layout, and contradicts D4/D5's non-TAA
   gating claims. The spec needs an explicit TAA-capability gate in addition to
   the data-presence check, plus regression tests built from the actual ASSET
   and PORTFOLIO stub shapes rather than an artificially empty possession
   series.

2. **BLOCKER - D5/D6 rely on a false production assumption about
   `source_tickers`.** `MarketData._build_price_matrix()` explicitly returns
   `source_tickers=None` when no backfill was detected
   (`market_data.py:515,573-589`); this is normal real Market Data behavior, not
   a stub-only edge, and is pinned by
   `test_source_tickers_none_when_no_backfill`. Consequently the specified
   Model `Ticker` column is absent in valid real TAA runs without a backfill,
   and migrating asset winner CF to that column removes working asset
   highlights from those workbooks. The related statement that current real
   charts universally sit at J is also false: no-backfill runs currently have
   shift 0 and charts at I. Fix the design by defining a hold-era Model asset
   anchor that is available independently of splice provenance (for example,
   a TAA-gated canonical held-ticker column), or explicitly obtain owner
   acceptance for the real production highlight loss and I-to-J chart move.
   Tests must cover production-shaped TAA results both with and without
   backfill provenance; calling the latter a fixture-only case is insufficient.

3. **BLOCKER - the shift-2 width requirements are internally unresolved.** At
   shift 2, shifting the current monthly widths one column further assigns the
   `Compound Return` column F a width of 16 (`excel.py:2257` arithmetic), but
   the fixed Performance Summary width write assigns every column F:O a width
   of 14 (`excel.py:2262`). A worksheet column cannot satisfy both. D4 notes
   the shared-column constraint and explicitly preserves B/C, but does not say
   which rule wins at F. Specify the intended final physical widths (whether F
   stays 14 for Summary uniformity or becomes 16 for the monthly table) and pin
   them in the shift-2 width test.

4. **BLOCKER - the documentation/file scope conflicts with the repository's
   authoritative contract documentation.** The spec restricts
   `contracts.py` changes to the worksheet tuple, but that file still documents
   `IndicatorData`, `DecisionData`, and `BacktestResult.indicator_data` as
   feeding the old `Possession` tab (`contracts.py:553,627,774`). The change
   also makes Presentation consume `DecisionData.universe_assets`, while the
   authoritative Decision layer doc still describes only the old
   `final_possession`/`final_assets` consumer (`docs/layers/decisions.md:27-28`).
   `simulation.py:135` and `docs/layers/simulation.md:208` also retain the old
   tab name. `CLAUDE.md` and `docs/AGENTS.md` identify contract docstrings and
   layer docs as authoritative and require them to stay synchronized. Expand
   the allowed file/doc list to update these factual references; this does not
   alter a contract field or layer behavior.

5. **AMBIGUITY - the buy-and-hold behavior of `Possession Signals` is not
   defined consistently.** D2 says `build_possession_table` is unchanged apart
   from dropping hold columns, which means an ASSET/PORTFOLIO result with its
   non-None `IndicatorData(by_universe={})` still produces a table containing
   decision-stub signal values. D3 says a missing/empty universe frame produces
   the not-available fallback and then refers to all three signal tabs, while
   its explicit fallback tests mention only the two role tabs. State whether
   `Possession Signals` is a table or the not-available message for
   buy-and-hold, and add the corresponding assertion.

6. **Verified sound:** the D5 offset algebra has no off-by-one. For own/model
   0-based header rows H/M, the first spoke data cell is Excel row H+2 and
   subtracting H-M resolves to Model row M+2; capturing both headers also
   handles Model-only coverage-gap rows. All current `ticker_shift` consumers
   named by the request were found; the unresolved physical-width collision is
   the exception above. The new worksheet tuple has only the expected
   Presentation, Model Store, and test consumers. XDM/BAA DecisionData carries
   both role keys and unshifted `next_asset_1..N` frames; buy-and-hold carries
   `{}`, so D3's role-tab fallback is reachable. The deleted column-letter
   helper has test call sites only. A local `NamedTuple` is not a dataclass and
   respects the contracts rule.

NO-GO - resolve blockers 1-4 and clarify item 5 before implementation.

## Spec-review request #2 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/279-feat-excel-signal-tabs/spec.md (on branch feat/excel-signal-tabs, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All five items were
accepted (item 2's fix owner-approved); what changed in draft v2:
- Item 1: D4 presence rule is now TAA capability (non-None `indicator_data`
  with non-empty `by_universe`) AND data presence; non-TAA regression tests
  must use the actual ASSET/PORTFOLIO stub shapes (possession filled with
  "offensive", `by_universe={}`).
- Item 2: D4 decouples the Model Ticker column from splice provenance - for
  `COL_KEY_MODEL` only, the series comes from `allocations.chosen_assets`
  under the same TAA gate, independent of `source_tickers`; spoke branches
  keep the `source_tickers` gate. D5's stale "stub-only edge" note replaced
  (asset CF survives no-backfill runs); D6 corrected to state the real
  I -> J chart move for no-backfill workbooks (owner-accepted). Tests cover
  production-shaped TAA results with and without backfill.
- Item 3: summary uniformity wins at the width collision; exact shift-2
  widths pinned (A=20, B=14, C=14, D=14, E=18, F+=14) with a test.
- Item 4: Scope/Files/Docs expanded for the stale consumer references
  (contracts.py docstrings, docs/layers/decisions.md,
  docs/layers/simulation.md, simulation.py comment, USAGE.md check).
- Item 5: one fallback rule for all three signal tabs (missing/empty
  universe frame -> not-available line); buy-and-hold `Possession Signals`
  stub table replaced by the fallback line (owner-accepted behavior
  change), with an explicit test assertion.
Verify the folds are internally consistent (D2/D3/D4/D5/D6 no longer
contradict each other on gating), and that no new gap was introduced.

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

## Spec review #2 (Codex, 2026-08-30)

Findings:

1. **BLOCKER - D6's chart-series claim is false once the Model and spoke
   shifts diverge.** `_write_hub_charts()` computes one `dcol` from the tab
   being written and applies that same column to every `source_sheet` in the
   chart (`excel.py:2157-2192`). Draft v2 deliberately makes the TAA Model tab
   shift 2 while spokes are shift 0 without backfill and shift 1 with
   backfill. Therefore a spoke chart reads its Model comparison series from
   the wrong Model column, and a Model chart reads its benchmark series from
   the wrong benchmark column. For example, a no-backfill spoke's Cumulative
   Return chart uses column C for every source; column C on Model is the new
   `Ticker`, while Model Cumulative Return is E. The statement that chart
   `dcol` references "follow the Possession column insertion automatically"
   is only true for the chart's own sheet, not its cross-sheet series. The
   design must provide source-sheet-specific monthly layouts/shifts (and row
   bounds if different header heights remain a requirement), and tests must
   assert every series' exact source column for Model shift 2 against spoke
   shifts 0 and 1. Testing one destination shift at a time is insufficient.

2. **BLOCKER - the TAA-only Model `Ticker` gate removes existing non-TAA
   behavior and winner highlighting.** Today `_resolve_ticker_series()` uses
   `allocations.chosen_assets["final_asset_1"]` for the Model whenever
   `source_tickers` exists, regardless of strategy (`excel.py:1308-1320`).
   Thus a real ASSET/PORTFOLIO workbook with backfill provenance currently has
   a Model Ticker column; v2 removes it while claiming the Model tab is
   unchanged and even "byte-equal to today." More importantly, today's asset
   winner formula is emitted for every asset tab without a TAA gate and reads
   the old Possession sheet's hold-era Asset column (`excel.py:2227-2243`).
   Buy-and-hold fills `chosen_assets` (`buy_and_hold.py:145,240`), so ASSET and
   at least the first PORTFOLIO slot have effective winner highlights today,
   with or without `source_tickers`. D5's statement that non-TAA has today's
   effective no-highlight behavior is incorrect. Owner direction is needed:
   preserve the current non-TAA highlight via a Model anchor (which may require
   adding a Ticker column to no-backfill non-TAA Model tabs), or explicitly
   accept its removal. Add ASSET and PORTFOLIO tests for both provenance
   states, checking Model headers and asset-tab winner formulas. Also remove
   the byte-equality promise: D6 independently moves every shift-0 chart from
   I to J.

3. **BLOCKER - the coverage-gap height premise and required regression fixture
   do not match current code.** Coverage gaps only select warning formatting
   through `has_trailing`; `_write_summary_section()` always emits one strategy
   row plus the optional benchmark row and returns from that fixed count
   (`excel.py:1829-1879`). It does not add coverage-gap rows, so a
   production-shaped fixture cannot make the Model summary taller than a
   spoke's for the stated reason. Capturing the Model header remains a sound
   robustness design, and the offset algebra remains correct, but the
   acceptance test as written cannot be constructed without an unrelated
   behavior change or artificial mocking. Replace it with a direct
   different-header-layout unit regression, or identify the real current
   condition that produces different header rows. If differing source headers
   are genuinely required, D6 must also use per-source chart row bounds as
   noted in finding 1.

4. **BLOCKER - D5 still gives mutually exclusive layout-record instructions.**
   Its mechanism says to introduce a frozen dataclass in `excel.py`
   (`spec.md:262`), while Constraints explicitly prohibits any dataclass there
   and requires a `NamedTuple` or explicit parameters (`spec.md:382-389`).
   Replace the stale dataclass sentence with the selected permitted mechanism
   so implementation has one instruction.

5. **NON-BLOCKING cleanup:** the original review items otherwise folded
   cleanly. The all-three-tabs fallback is now unambiguous; the possession
   gate excludes the actual buy-and-hold stub shapes; TAA Model ticker
   resolution no longer depends on provenance; shift-2 width precedence and
   expected widths are exact; and the authoritative consumer-documentation
   scope is expanded. The top `**Files:**` metadata still omits the newly
   added simulation and layer-doc files, and D1 calls the reserved-name change
   "strictly stronger" even though it also releases `Possession`, as its own
   test requires. Synchronize those descriptions during the next revision.

NO-GO - resolve blockers 1-4 before implementation.

## Spec-review request #3 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/279-feat-excel-signal-tabs/spec.md (on branch feat/excel-signal-tabs, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. All four blockers
and the non-blocking item were accepted (item 2's resolution owner-approved);
what changed in draft v3:
- Item 1: D6 now specifies per-source-sheet series resolution - own series
  use the writing tab's shift, Model-sourced series use the captured layout
  record's shift AND its header row for row bounds, benchmark-sourced series
  use the workbook-uniform spoke shift with the writing tab's rows; tests
  assert every series' exact (sheet, column) across Model shift 2 vs spoke
  shifts 0/1 and non-TAA Model shift 1.
- Item 2 (owner-approved): the Model Ticker column is now UNIVERSAL - every
  strategy, from `allocations.chosen_assets`, independent of provenance and
  the TAA gate; Possession column stays TAA-gated. Model shift is always 2
  (TAA) or 1 (non-TAA); asset winner formulas are emitted for every
  workbook, preserving today's non-TAA highlighting; byte-equality claims
  removed; ASSET/PORTFOLIO tests cover both provenance states.
- Item 3: the false coverage-gap-height premise is removed - D5 now states
  header rows are uniform in production and the captured record is
  robustness; the impossible fixture is withdrawn in favor of a
  header-row-uniformity workbook assertion plus a unit-level offset
  regression with artificially differing header rows.
- Item 4: the stale frozen-dataclass sentence is gone; the layout record is
  a `typing.NamedTuple` local to excel.py, stated consistently in D5 and
  Constraints.
- Item 5: top Files metadata now lists simulation.py and the layer docs;
  D1 notes the tuple change also releases the bare `Possession` name.
Verify the folds are internally consistent (in particular D4/D5/D6 shift and
gating rules against `_hub_chart_series_specs` and `_write_hub_charts`), and
that no new gap was introduced.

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

## Spec review #3 (Codex, 2026-08-30)

Findings:

1. **Review #2 blockers are folded consistently.** D4 now gives every
   strategy a Model `Ticker` sourced from `allocations.chosen_assets`, while
   only the TAA-capability/data gate adds `Possession`. This produces the
   stated Model shifts (2 for TAA, 1 for non-TAA), preserves the existing
   ASSET/PORTFOLIO asset anchor, and deliberately adds the accepted Ticker
   column to no-backfill workbooks. D5 gates stance formulas on the possession
   letter and emits asset formulas from the universal ticker letter, so its
   behavior matches D4 across all four strategy/provenance combinations.

2. **The revised chart design closes the asymmetric-shift defect.** Current
   `_hub_chart_series_specs()` yields only own-, Model-, and benchmark-sourced
   series, matching D6's three resolution branches. Model series can use the
   captured Model shift/header, own series the writing layout, and benchmark
   series the spoke shift. `PriceData.source_tickers`, when present, is pinned
   to the same columns as `prices`, so the provenance-based spoke shift is
   workbook-uniform as the spec assumes. The expanded tests assert exact
   source sheet/column pairs for the required 2-vs-0, 2-vs-1, and non-TAA
   1-vs-0/1 matrices rather than testing destination shifts in isolation.

3. **Layout and offset instructions are now executable.** The production
   header-uniformity claim matches `_write_summary_section()` and the shared
   derived-frame index/year set. The direct artificial-header unit regression
   is an appropriate way to pin the otherwise dormant offset path. The D5
   layout record is consistently a local `typing.NamedTuple`, satisfying the
   repository's dataclass rule.

4. **Original review scope remains sound.** The all-three-signal-tab fallback,
   exact shift-2 widths, tuple/Model Store behavior, decision-frame
   assumptions, deletion set, and authoritative documentation updates are all
   internally consistent with current code and the repository guardrails.

5. **Non-blocking test wording clarification:** in ASSET/PORTFOLIO workbooks,
   the fixed Offensive/Defensive result sheets are unavailable one-line sheets
   and have no monthly header. Interpret the D5/D6 "all hub tabs" header-row
   uniformity assertion as all *available hub tabs with monthly tables*. This
   does not affect the design or implementation path.

GO - ready to implement as specced, with finding 5 applied to the test scope.

## Implementation result (Codex, 2026-08-30)

Implemented the GO v4 specification on `feat/excel-signal-tabs`.

Changes:

- Replaced the old Possession worksheet contract with the ordered
  `Possession Signals`, `Offensive Signals`, and `Defensive Signals` block.
  Possession Signals is signals-only, and both role tabs share one
  parameterized builder/writer with T0-plus-live alignment, per-universe LBP
  formatting, all configured pick slots, and stable fallback sheets.
- Added Model Monthly Returns hold labels: TAA workbooks render Possession and
  universal Ticker columns; ASSET/PORTFOLIO workbooks render universal Ticker
  only. Model stance formatting, shift-2 widths, and source-independent ticker
  resolution are covered by unit and workbook tests.
- Migrated role/asset winner formulas to captured Model layout columns and
  header offsets. Charts now anchor at column J and resolve each series from
  its source sheet's shift and row layout. The required TAA/non-TAA and
  provenance source-layout matrix is pinned by tests.
- Updated Model Store reserved-name coverage, layer contract consumer text,
  Presentation/Decision/Simulation docs, and the August decision log/index.
  Removed the retired column constants/helper and rewrote the Excel module
  layout documentation.

Verification:

- `python -m ruff format --check .` - 85 files formatted.
- `python -m ruff check .` - passed.
- `python -m mypy src/` - passed, 46 source files.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` - passed.
- `python -m pytest tests/` - 2353 passed, 1 skipped.
- `python -m pip_audit -r requirements.txt --desc` - no known vulnerabilities.
- `.venv\\Scripts\\tassall.exe TDM --excel-results` - passed and wrote
  `output/TDM_Results_20260830T105546_1.xlsx`.
- openpyxl inspection confirmed the required tab order, signal headers/table
  names, aligned row counts, Model `Date | Possession | Ticker` layout,
  Model-anchored role and asset formulas (`$B` / `$C`), uniform monthly header
  row 29, and chart anchors at column J on every inspected hub/asset tab.
- `git diff --check` - passed.

Implementation is complete. Matt's real-Excel visual/formula verification pass
remains the owner acceptance step specified in the issue.

## Implement request (Claude, 2026-08-30)

Repo access assumed. The spec at issues/279-feat-excel-signal-tabs/spec.md is the source of truth.
The spec is GO v4; review #3's finding 5 (header-row uniformity assertion
scoped to available hub tabs with monthly tables) is already folded into the
Tests section. Follow the five-step sequencing in ## Implementation. Two
emphases: (1) the chart cross-sheet series resolution (D6) is the piece with
the least existing scaffolding - resolve each series' column and rows from
its SOURCE sheet per the three branches, and build the per-series test
matrix before wiring charts so regressions surface immediately; (2) keep the
signal-tab builders shared (one shape, parameterized universe) so the xenon
complexity gate stays clean.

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
- Work on the existing branch feat/excel-signal-tabs (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-30)

Implemented the GO v4 specification on `feat/excel-signal-tabs`.

Changes:

- Replaced the old Possession worksheet contract with the ordered
  `Possession Signals`, `Offensive Signals`, and `Defensive Signals` block.
  Possession Signals is signals-only, and both role tabs share one
  parameterized builder/writer with T0-plus-live alignment, per-universe LBP
  formatting, all configured pick slots, and stable fallback sheets.
- Added Model Monthly Returns hold labels: TAA workbooks render Possession and
  universal Ticker columns; ASSET/PORTFOLIO workbooks render universal Ticker
  only. Model stance formatting, shift-2 widths, and source-independent ticker
  resolution are covered by unit and workbook tests.
- Migrated role/asset winner formulas to captured Model layout columns and
  header offsets. Charts now anchor at column J and resolve each series from
  its source sheet's shift and row layout. The required TAA/non-TAA and
  provenance source-layout matrix is pinned by tests.
- Updated Model Store reserved-name coverage, layer contract consumer text,
  Presentation/Decision/Simulation docs, and the August decision log/index.
  Removed the retired column constants/helper and rewrote the Excel module
  layout documentation.

Verification:

- `python -m ruff format --check .` - 85 files formatted.
- `python -m ruff check .` - passed.
- `python -m mypy src/` - passed, 46 source files.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` - passed.
- `python -m pytest tests/` - 2353 passed, 1 skipped.
- `python -m pip_audit -r requirements.txt --desc` - no known vulnerabilities.
- `.venv\\Scripts\\tassall.exe TDM --excel-results` - passed and wrote
  `output/TDM_Results_20260830T105546_1.xlsx`.
- openpyxl inspection confirmed the required tab order, signal headers/table
  names, aligned row counts, Model `Date | Possession | Ticker` layout,
  Model-anchored role and asset formulas (`$B` / `$C`), uniform monthly header
  row 29, and chart anchors at column J on every inspected hub/asset tab.
- `git diff --check` - passed.

Implementation is complete. Matt's real-Excel visual/formula verification pass
remains the owner acceptance step specified in the issue.
