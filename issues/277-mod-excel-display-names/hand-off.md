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

## Spec review #1 (Codex, 2026-08-29)

Findings:

1. **Blocking - the Metrics-table uniqueness claim is false for permitted model
   names, and the current table helper does not provide a semantics-preserving
   fallback.** A hydrated model name comes from its INI section name; a section
   named `[Metric]` is valid, and there is no model-name validation that excludes
   it. With visible headers `['Metric', 'Metric', 'Benchmark (...)']`,
   `_add_table()` rewrites the second exact-case duplicate to `Metric_1`, so the
   actual visible/table header is no longer the required model display. With a
   case-only collision such as model name `metric`, `_add_table()` does not
   deduplicate it because its `seen` map is case-sensitive, while xlsxwriter
   3.2.9 requires case-insensitive uniqueness: `Worksheet.add_table()` warns
   `Duplicate header name in add_table(): 'metric'`, returns `-2`, and omits the
   table. A model name equal to its rendered benchmark display (for example,
   `Benchmark (SPY)`) creates the same exact/case-insensitive collision between
   columns B and C. Revise Design item 5 with an explicit owner-approved policy
   for these cases (preserve the display requirement via a deterministic
   disambiguation, reject such names at a defined boundary, or deliberately
   accept a documented fallback) and add exact- plus case-insensitive collision
   tests that assert both the written headers and `tbl_metrics` creation. Empty
   hydrated names/tickers are already rejected by the Model Store path; direct
   dataclass construction is not the production concern here.

2. **Blocking documentation/scope ambiguity - “the only benchmark form” and
   “source prefix retired from user-facing output” are broader than the designed
   change.** The unchanged Parameters tab intentionally renders a differing
   benchmark source as `SOURCE|TICKER`, and other explicitly unchanged role
   labels include `Benchmark Return`. Design item 3 also deliberately keeps the
   benchmark asset tab's bare ticker. Narrow the Goal and Docs wording to
   benchmark *identity/display-name surfaces* (and say that the source-prefixed
   `MetricsResult.model_name` is retired only from those surfaces), or expand the
   design and file/test scope. As written, the close-out decision entry requested
   by the spec would record a convention the workbook does not follow.

3. **The caller/consumer safety claims hold, with one editorial correction.**
   The only production calls to `build_summary_row()` are the two calls in
   `_write_summary_section()` at excel.py:1813/1815. No production code outside
   that path reads `benchmark_metrics.model_name`; the Metrics sheet reads other
   fields from the nested result. Orchestrator does not import
   `build_summary_row`, but the parenthetical “orchestrator imports only
   `format_effective_window`” is literally inaccurate: it also imports
   `ExcelPresenter` and `write_batch_summary`. This does not change the signature
   safety conclusion, but the spec should say that `format_effective_window` is
   the only imported helper relevant to this builder.

4. **The remaining threading, sentinel, and test-impact inventories are sound.**
   `_write_hub_charts_if_available()` already owns `model`; passing it into
   `_write_hub_charts()` / `_hub_chart_series_specs()` need not alter the
   `hub_sheet_names`, `bm_metrics is not None`, or `col_key != bm_ticker` gates,
   and the proposed list construction preserves the #130 series order. Nothing
   reads the hub Performance Summary's `Name` cells or keys behavior on the
   lowercase universe `MetricsResult.model_name` values. The non-comment
   em-dash string inventory is complete: the log string (1148), allocation
   placeholder plus both comparisons (1386, 2998, 3001), chart title (2124), and
   unavailable-data string (2282). Current line references are accurate enough
   to implement. The listed test updates cover the affected existing assertions;
   the missing tests are the collision cases in finding 1.

NO-GO (resolve findings 1 and 2 before implementation)

## Spec-review request #2 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/277-mod-excel-display-names/spec.md (on branch
mod/excel-display-names, revised to draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. Both blocking
  findings were accepted; finding 1's policy was owner-adjudicated as
  graceful deterministic fallback with NO name rejection. What changed in
  draft v2:
  - Design item 5 gained the header-collision policy: `_add_table`'s dedup
    becomes case-insensitive (casefold key, original casing preserved),
    fixing the latent omitted-table bug file-wide; pathological names get a
    deterministic suffixed header; the written header cells and the table
    column names must be computed once and stay identical in collision
    cases. Tests section gained the three collision cases (exact, case-only,
    model-name == benchmark display) asserting written headers AND table
    creation.
  - Goal, Out of scope, and Docs wording narrowed to benchmark
    identity/display-name surfaces (finding 2): role labels, the Parameters
    tab `SOURCE|TICKER` rendering, and the benchmark's bare-ticker asset tab
    are explicitly out, and the close-out decision entry is instructed not
    to overclaim.
  - The orchestrator-imports parenthetical corrected per finding 3.
- Check the folded collision policy is complete and implementable: no
  remaining path where a legal model name breaks table creation or leaves a
  header-cell/table-name mismatch.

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

## Spec review #2 (Codex, 2026-08-29)

Findings:

1. **Blocking - casefolding the current `seen` lookup is not sufficient to
   guarantee the revised policy's file-wide uniqueness invariant.** The current
   `_add_table()` algorithm does not reserve a generated suffixed name. For
   example, a direct case-insensitive adaptation applied to
   `['Date', 'date', 'date_1']` emits `['Date', 'date_1', 'date_1']`: the second
   header generates `date_1`, but the later original `date_1` is still considered
   unseen, so xlsxwriter again warns and omits the table. This is reachable on
   the Possession table with legal ticker names `date` and `date_1`, whose dynamic
   columns follow its fixed `Date` column; ticker parsing requires only a
   non-empty symbol and does not reserve display-header names. Similar longer
   suffix chains are possible. Specify that dedup owns a casefolded set of every
   *final emitted* name and retries `_N` until the candidate is unused (while
   preserving the original header's casing), then add a suffix-chain regression
   test such as the list above. Alternatively, remove the file-wide correctness
   claim and constrain the change, but that would leave the generic helper's
   known table-omission path intact. The three Metrics-specific collision cases
   do not expose this because their fixed first/third labels cannot equal the
   generated suffix in the same three-column layout.

2. **The review #1 findings otherwise folded cleanly.** The owner-approved
   graceful fallback is explicit, rejects no model names, covers exact-case,
   case-only, and model-versus-benchmark collisions, and requires one safe list
   for both written cells and `tbl_metrics` metadata. Factoring a safe-header
   helper and passing its result to both writes is compatible with the current
   `_write_metrics_left_table()` / `_add_table()` flow. The narrowed identity-
   surface language now accurately excludes role labels, Parameters ticker
   configuration rendering, and the benchmark asset tab. The corrected import
   statement, chart threading/gating, summary-name behavior, em-dash inventory,
   layer boundaries, and remaining tests present no new blockers.

NO-GO (resolve the suffix-chain uniqueness gap in finding 1)

## Spec-review request #3 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/277-mod-excel-display-names/spec.md (on branch
mod/excel-display-names, revised to draft v3).
Scrutinize especially:
- This is a re-review to confirm review #2 folded cleanly. The single
  blocking finding (suffix-chain uniqueness gap) was accepted; what changed
  in draft v3:
  - The Design item 5 dedup bullet now specifies the reserve-and-retry
    algorithm: a casefolded set of every FINAL emitted name; on collision,
    try `<name>_1`, `<name>_2`, ... until a candidate's casefolded form is
    unused, emit and reserve it, original casing preserved. The
    insufficiency of merely casefolding the `seen` counter is recorded with
    the `['Date', 'date', 'date_1']` example.
  - The Tests section gained the suffix-chain regression case pinning that
    generated names are reserved.
- Confirm the algorithm as now specified closes every table-omission path
  for legal names and leaves no header-cell/table-name mismatch, and that
  nothing else regressed since review #2's finding 2 confirmations.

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

## Spec review #3 (Codex, 2026-08-29)

Findings:

1. **No blocking findings.** The reserve-and-retry algorithm now guarantees the
   required case-insensitive uniqueness of final emitted headers. Each accepted
   candidate is immediately reserved by its casefolded form; because the used
   set is finite and `_N` advances monotonically for a collision, an unused
   candidate is always found. This covers exact-case, case-only, generated-name,
   and arbitrarily long suffix-chain collisions without rejecting any legal
   model or ticker name. The new `['Date', 'date', 'date_1']` regression case
   directly pins the gap from review #2.

2. **The header-cell/table-name invariant is complete and implementable.** A
   factored safe-header helper can produce the list once; Metrics can use that
   same list for its explicit header writes and pass it to `_add_table()`, whose
   idempotent uniqueness pass leaves it unchanged. Other callers continue to
   receive valid case-insensitively unique table headers, including the
   Possession table's dynamic ticker columns. No legal header-name collision
   remains that can reach xlsxwriter's duplicate-header rejection path.

3. **Nothing else regressed from the prior review.** The identity-surface scope
   remains accurately bounded, the caller/consumer assumptions remain valid,
   chart series order and benchmark-sheet gating are preserved, the summary and
   Trades changes stay presentational, the em-dash sentinel inventory remains
   complete, and the tests and acceptance gates cover the changed behavior.
   There is no layer-boundary, contracts, registry, worksheet-name, or CLI scope
   conflict.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at issues/277-mod-excel-display-names/spec.md is
the source of truth.
Suggested order (single commit is fine): the three display helpers ->
`_add_table` reserve-and-retry dedup -> chart legends -> chart titles ->
summary rows -> Metrics headers (one safe-header list for both the written
cells and the table metadata) -> Trades heading -> em-dash sweep (remember
the excel.py:1386 placeholder and its two sentinel comparisons change
together) -> tests. Keep the helpers trivial so the xenon gate stays clean.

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
- Work on the existing branch mod/excel-display-names (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-29)

Implemented draft v3 on `mod/excel-display-names`:

- Added single-source model, benchmark, and hub-tab display helpers and used
  them for chart legends/titles, Performance Summary identities, Metrics
  headers, and the Trades heading while leaving worksheet names, role labels,
  Parameters ticker rendering, and internal Metrics DataFrame keys unchanged.
- Added reserve-and-retry, case-insensitive table-header deduplication. Final
  emitted names are reserved, so exact, case-only, model/benchmark, and suffix-
  chain collisions remain deterministic and cannot make xlsxwriter omit a
  table. Metrics computes one safe list for both header cells and `tbl_metrics`
  metadata.
- Replaced the scoped user/log em dashes with plain hyphens, including one
  shared allocation placeholder used by both construction and row counting.
- Added focused tests for display helpers, summary identities, chart titles and
  series order, Metrics header/table parity, all collision modes, the generated-
  suffix regression, Trades/unavailable labels, the allocation sentinel, and
  the warning text.

Verification:

- `python -m ruff format .` - clean (`85 files left unchanged` after the final
  pass).
- `python -m ruff check .` - passed.
- `python -m mypy src\` - passed (`46 source files`).
- `python -m pytest tests\ -q` - passed (`2314 passed, 1 skipped`).
- `python -m xenon --max-absolute B --max-modules B --max-average A src\` -
  passed.
- `python -m pip_audit -r requirements.txt --desc` - passed (`No known
  vulnerabilities found`).
- Real runtime: `.venv\Scripts\tassall.exe TDM --excel-results` - passed and
  wrote ignored output `output/TDM_Results_20260829T180506_1.xlsx`. Workbook/XML
  inspection confirmed summary identities `TDM` / `Benchmark (SPY)`,
  Offensive/Defensive names, Metrics headers plus `tbl_metrics`, `TDM Trades`,
  four `TDM - ...` chart titles, four model-first `TDM` / `Benchmark (SPY)`
  series sets, and no em dash in chart titles.

No push, PR, merge, main-branch change, or documentation close-out was
performed.

## Verification and close-out record (Claude, 2026-08-29)

/review-implementation: independent verification passed - full suite 2314
green (then 2318 after review fixes), ruff format/check, mypy, xenon,
pip-audit all clean; real `tassall TDM --excel-results` run inspected via
openpyxl (summary rows TDM / Benchmark (SPY), Offensive/Defensive names,
Metrics headers, TDM Trades, four "TDM - ..." titles, canonical legends
incl. the bare-ticker SPY asset tab, zero em-dash cells). One direct fix:
stale Metrics banner comment (a5c2e82).

Matt-run /code-review: 10 findings, zero blocking. 7 cleanups applied
(c73a4f8): whitespace-trim in _safe_table_columns + falsy/whitespace test
cases, Parameters Name row via _model_display, hoisted chart title prefix,
shared _HEADER_COLLISION_CASES + xlsxwriter test helpers, dead negative
asserts removed, banner-comment em-dash. 3 declined by owner adjudication:
"=" formula dispatch and same-name legend ambiguity (pathological names;
load-time Model Store constraints filed as #280), xlsxwriter-internals test
coupling (loud on upgrade; revisit if it bites).

Close-out docs: docs/layers/presentation.md display-names paragraph +
legend/Metrics wording; DECISIONS entry [2026-08-29] "Excel workbook display
names are single-sourced (#277)" in docs/decisions/2026-08.md + index line.
