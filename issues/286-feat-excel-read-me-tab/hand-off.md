## Spec-review request #1 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/286-feat-excel-read-me-tab/spec.md (on branch feat/excel-read-me-tab, its first commit).
Scrutinize especially:
- The RESULT_WORKSHEET_NAMES insert position and whether the existing
  tuple-destructure in excel.py (lines 50-60) will break when a new element
  is added at index 1 - every downstream _SHEET_* local shifts.
- Whether any code indexes RESULT_WORKSHEET_NAMES by integer position rather
  than by value (an insert would silently change the meaning).
- Whether the ExcelPresenter.render() call order is actually sequential in
  the current code or uses the tuple order programmatically - if the latter,
  the new tab may need to hook into that mechanism rather than being a manual
  call-site insert.
- Whether the proposed writer function signature (wb, styles only - no model,
  no result) is actually sufficient given the styles dict's construction and
  any workbook-level state the writer might need.
- Test adequacy: whether the proposed tests cover the Model Store
  name-collision guard extension (a model named "Read Me" should now be
  rejected).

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

## Spec review #1 (Codex, 2026-08-30)

Findings:

- **Blocking - the test path and file scope are wrong.** The repository's Excel
  suite is `tests/presentation/test_excel.py`, not `tests/test_excel.py`; the
  latter does not exist. Every Implementation/Tests/Files reference needs the
  real path. The Files list must also include
  `tests/model_store/test_model_store.py` for the shared-contract regression
  below.
- **Blocking - the Model Store collision extension is untested.** Adding
  `"Read Me"` to `RESULT_WORKSHEET_NAMES` does automatically add its casefolded
  value to `ModelStore._reserved_reference_names()`, as the design says, but
  the proposed tests exercise Presentation only. Add a Model Store test proving
  that a `MODEL|Read Me` reference (ideally through the existing parametrized
  reserved-output-name coverage) is rejected with the reserved-output error.
  This is the behavior that makes the cross-layer tuple change safe.
- **Blocking - the wrapping requirement is not implementable as precisely
  specified.** The current `styles["default"]` has no `text_wrap`, while the
  writer is required both to write bodies in the default style and to make a
  single wide, wrapped body column. Mutating the shared default format would
  affect the rest of the workbook. Specify a dedicated wrapped-body format in
  `_make_styles()` (for example a new styles entry) or explicitly authorize the
  writer to create one from `wb`. The proposed `(wb, styles)` signature itself
  is otherwise sufficient: `wb` supplies worksheet/format creation and no
  model or result state is needed.
- **Blocking - existing positional tests must be updated.** Inserting the tab
  shifts hard-coded workbook positions in
  `TestWriteTradesSheet.test_trades_sheet_order_log_and_signal_context`
  (`sheetnames[2:5]`) and
  `TestWritePossessionSignalsSheet.test_possession_sheet_is_fourth_tab`
  (`sheetnames[3]`). The implementation steps should explicitly require those
  expectation updates; otherwise the stated full-suite acceptance cannot pass.
  The existing shared-contract order test will correctly cover the complete
  fixed-sheet sequence once rendering is updated.
- **Test weakness - the static-content test checks headings but not the
  approved descriptions.** A writer could emit empty or altered bodies and
  still satisfy the proposed test. Assert every `(heading, body)` pair (or the
  full ordered cell content) so the owner-approved copy and plain-hyphen
  constraint are protected.
- The tuple insertion mechanics are otherwise correct. The only live tuple
  consumers are Model Store's value iteration, Presentation's positional
  destructure, and the existing order test; no code indexes
  `RESULT_WORKSHEET_NAMES` by integer. Adding `_SHEET_READ_ME` second prevents
  downstream `_SHEET_*` bindings from shifting.
- The render-order assumption is correct. `ExcelPresenter.render()` invokes
  each writer manually and sequentially; it does not drive calls from the
  tuple. A `write_read_me_sheet(...)` call immediately after the Model
  `write_hub_sheet(...)` call creates the second tab as intended.
- No layer-boundary or deferred-feature conflict was found. Static explanatory
  copy is Presentation-owned, and updating the authoritative Presentation doc
  in the same change is appropriate.

NO-GO (correct the test paths/scope, add the Model Store collision regression,
define a non-global wrapped-body style, update shifted positional tests, and
strengthen content assertions before implementation)

## Spec-review request #2 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/286-feat-excel-read-me-tab/spec.md (on branch feat/excel-read-me-tab, its second commit).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All five findings
were accepted and folded:
- Test paths corrected from tests/test_excel.py to
  tests/presentation/test_excel.py; Files list now includes
  tests/model_store/test_model_store.py.
- Model Store collision test added (section 5 under Tests).
- Dedicated "read_me_body" style specified in _make_styles() with text_wrap,
  replacing the unimplementable shared-default approach.
- Two shifted positional tests explicitly called out in Implementation step 3
  with the corrected indices.
- Content test strengthened to assert full (heading, body) pairs, not just
  headings.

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

## Spec review #2 (Codex, 2026-08-30)

Findings:

- **Blocking - the proposed `MODEL|Read Me` test must use the benchmark
  reference path, not the suggested constituent-reference parametrization.**
  `tickers:` is parsed by `_parse_ticker_list()` with whitespace splitting, so
  adding `"Read Me"` to
  `test_reference_name_collisions_and_excel_safety` would parse
  `MODEL|Read Me` as two ticker tokens and would not reach the reserved-name
  guard for the name `"Read Me"`. Add `("Read Me", "VOO", "reserved output")`
  to `test_benchmark_reference_name_validation` (where
  `benchmark_ticker:` is parsed as one scalar), or add an equivalent dedicated
  benchmark-reference test. Clarify this in Tests section 5 and Implementation
  step 4 so an implementer does not follow the currently suggested wrong seam.
- **Blocking - the full-content test is still self-referential as specified.**
  Reading expected pairs from `_READ_ME_CONTENT` and then asserting that the
  writer emitted those pairs verifies the writer loop, but it does not pin the
  owner-approved copy: changing the constant changes both actual output and
  expected values, so the test still passes. Define the approved pairs
  independently as literals in the test and assert both the constant (or the
  ordered worksheet cells) against that independent expectation. Include an
  explicit assertion that the approved bodies contain no em dash if that
  constraint is intended to be regression-protected.
- The other review #1 corrections are folded correctly. All file paths and the
  five-file scope now match the repository; `styles["read_me_body"]` can be
  created safely with `_fmt(text_wrap=True)` without mutating the shared
  default; and the shifted Trades slice (`[3:6]`) and Possession Signals index
  (`[4]`) are correct for both conditional Trades states.
- Non-blocking test-strengthening opportunity: because wrapped readability is
  an explicit requirement, assert that body cells have wrap enabled and that
  column A receives a deliberate width. The current acceptance list otherwise
  permits the dedicated style or width call to be omitted without a focused
  failure.
- The tuple/destructure insertion, manual render call placement, static writer
  signature, Presentation ownership, and documentation scope remain correct.
  No new layer-boundary, guardrail, or scope-creep conflict was found.

NO-GO (route the spaced-name collision test through `benchmark_ticker:` and
make the approved-content expectation independent of `_READ_ME_CONTENT`)

## Implement request (Claude, 2026-08-30)

Repo access assumed. The spec at issues/286-feat-excel-read-me-tab/spec.md is the source of truth.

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
- Work on the existing branch feat/excel-read-me-tab (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-30)

Implemented the approved v3 spec on `feat/excel-read-me-tab`:

- Added `"Read Me"` as the second shared result worksheet name and updated the
  Presentation tuple destructure without shifting existing bindings.
- Added the static owner-approved tab descriptions, a dedicated wrapped-body
  style, and `write_read_me_sheet(wb, styles)`, called immediately after the
  Model writer. The sheet uses bold headings, wrapped descriptions, blank-row
  spacing, and a deliberate width for column A.
- Updated the Presentation tab-order documentation.
- Added independent-literal workbook coverage for position, exact ordered
  content, the no-em-dash constraint, wrapping, column width, and shared-tuple
  position. Updated the two existing hard-coded tab-position assertions.
- Extended the Model Store benchmark-reference parametrization to prove
  `benchmark_ticker: MODEL|Read Me` is rejected as a reserved output name.

Verification:

- Focused tests: `python -m pytest tests\presentation\test_excel.py
  tests\model_store\test_model_store.py -q` - 522 passed.
- Format: `python -m ruff format .` - completed (4 files reformatted).
- Lint: `python -m ruff check .` - clean.
- Types: `python -m mypy src/` - clean (46 source files).
- Complexity: `python -m xenon --max-absolute B --max-modules B
  --max-average A src/` - clean.
- Dependency audit: `python -m pip_audit -r requirements.txt --desc` - no
  known vulnerabilities.
- Full suite: `python -m pytest tests\ -q` - 2,357 passed, 1 skipped.
- Real runtime: `.venv\Scripts\tassall.exe TDM --excel-results` - succeeded.
  Inspected `output/TDM_Results_20260830T143055_1.xlsx`: first six tabs are
  `Model`, `Read Me`, `Parameters`, `Metrics`, `Trades`, and
  `Possession Signals`; the Read Me sheet has all 21 expected non-empty cells,
  wrapped body formatting, and column-A width 90.7109375.

Implementation complete; ready for Claude's review and outward git/GH steps.
