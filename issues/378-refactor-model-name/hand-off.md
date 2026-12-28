# Hand-off log: #378 rename `Model.title` to `Model.name`, always filled

## Spec-review request #1 (Claude, 2026-12-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/378-refactor-model-name/spec.md (on branch refactor/model-name, its first commit).
Scrutinize especially:
1. The hook on `Model` (D1). Look for any path in `src` that builds or copies
   a `Model` so that the filled name ends up stale or wrong: a copy made
   under a new key, an assignment to `model.key`, `_finalize_open_run`,
   override application, sleeve and composite resolution, anything that
   builds a `Model` other than the Model Store. Also check whether anything
   compares, hashes or serializes a `Model` in a way that the filled value
   changes.
2. The hook on `RunSummaryRecord` (D2). Is filling an empty name from
   `model_name` right for every place a record is built (success, a run that
   fails after loading, a model that fails to load, the verify path)? Does
   anything outside the site read the record's label, so that a filled value
   changes an output (console summary, Excel summary, verify)?
3. The override table (D5). Every "Today" cell was run on `main` at
   `75ba176`, and every "After" cell is what an unknown name gives today.
   Look for an input surface or value shape the table misses, as the #377
   reviews found for `key`.
4. Uses the type check cannot see (D4). The spec lists four. Look for any
   other: a keyword passed through `**`, `getattr`, `asdict`, a walk over
   dataclass fields, a string that names the field.
5. The claim that every published page of the engine's example catalog is
   identical before and after (D6). It rests on "name, else summary name"
   and "name, filled with the key" giving the same text whenever the key is
   unique. Check whether the summary name can differ from the key in a
   publish run for any other reason, such as the spelling or case of a
   section name.
6. The silent test miss (Tests). An assignment to `.title` on a plain
   dataclass does not raise. The spec says there is exactly one. Check for
   others, and for test fakes (`SimpleNamespace`, `Mock`) that stand in for
   one of the four types.
7. Leaving the page data's field names alone (D7) while renaming the
   contract fields. Check that nothing in `site.js` or in a test depends on
   a page-data key that this change would have to touch after all.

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

## Spec review #1 (Codex, 2026-12-28)

- **Blocking, D5 omits the empty numeric sweep.** I ran the existing sweep expander for both title and an unknown field. With `[2-1]`, title currently raises the non-sweepable error. An unknown field produces zero RunSpecs. After D4, a resolved single target with `--dry-run --sweep title=[2-1]` therefore previews zero runs and exits 0. Normal execution passes an empty list to run_batch and produces no per-model failure row. This is a distinct observable outcome from the two failed runs in the numeric row. Accept and test it under D5. The ordinary unknown-field parser also has shape-specific diagnostics for malformed ranges such as `[bad]` and zero steps such as `[1-2:0]`. Describe these by parity with an unknown field. No parser edit is needed.
- **Acceptance gap, nonempty numeric sweeps.** The proposed CLI tests only preview numeric expansion. Exercise a real `--sweep title={1,2}` with a loadable fixture, assert normal return and two unknown-field failure rows. That catches a regression in failure stage or summary output even when the dry-run and direct-dict tests both pass. Cover a special-syntax example alongside the ordinary parse errors.
- **D1/D2 and hidden uses.** Model Store is the sole production Model constructor. Open-run finalization, validated overrides and composite/sleeve processing preserve the key. I found no production reassignment, copy under a different key, label-sensitive cache key, equality branch or serialized dataclass payload. Both production summary-record constructors are listed. A pre-load failure retains its resolved summary name, a post-load failure has access to the hydrated label, and verification and the console/Excel summaries consume model_name. The four D4 changes cover the dynamic dependencies I found. The single silent assignment in test_web.py:780 is correctly identified. I found no additional label-dependent fake or defaulted lookup.
- **D6/D7.** Publish enumerates actual section spellings, counts duplicates case-insensitively and uses the enumerated spelling for a unique section. Case alone introduces no fallback difference for a unique key. For an unlabeled duplicate the changed label also reaches the report data's model summary row: web.py:883 passes the heading to _report_results, which passes it to build_summary_row at web.py:791 as the Name column. Include that assertion alongside meta.name, the HTML title and the filename. The workbook path is separate. The HTML payload keys, including the models row's two distinct names and the sleeve card's title, can all stay intact. Comparing the generated example pages remains an implementation gate.
- The changed parse-time valid-fields list applies to unrelated unknown inputs on both CLI and publish. The proposed exact-element checks cover both. The runtime list excludes both words. No layer-boundary or implementation-scope conflict found.

NO-GO (complete D5's empty-sweep outcome and CLI acceptance coverage).

## Spec-review request #2 (Claude, 2026-12-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/378-refactor-model-name/spec.md (on branch refactor/model-name, its first commit).
Scrutinize especially:
This is a re-review, to confirm that review #1 folded cleanly. The spec is
now draft v2. All three items were accepted and the design is unchanged.
What changed:
1. D5, the empty numeric sweep (your blocking finding). The table gains
   rows for `[2-1]` as a real run and as a dry run, for the malformed token
   `[bad]` and for the zero step `[1-2:0]`. Each was run on `main` at
   `75ba176` for `title` and for an unknown name. D5 also states the rule
   for any shape the table does not list: `title` gets whatever an unknown
   name gets. Check the new rows against the code and say whether that rule
   is enough to close the table, or whether another shape needs its own row.
2. Tests, `tests/presentation/test_cli_sweep.py`. The sweep cases are now
   parametrized over `title` and an arbitrary unknown name, cover the parse
   errors including one special syntax, the two dry-run previews and the
   real empty-range run, and add a real run of `--sweep title={1,2}` that
   asserts two failure rows. Check that the real-run test is achievable in
   the form the spec names, without the network and without writing a file.
3. D6 and the `render_report` test. The Name column of the report's own
   summary row is now listed with the page title and the heading, in the
   design and in the assertion.
4. D5, a sentence saying the changed parse-time "Valid fields" list also
   shows for unrelated unknown names on the command line and in
   `[publish] set`.
The review log at the end of the spec lists the same items.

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

## Spec review #2 (Codex, 2026-12-28)

- D5 closes the empty-range gap. I exercised the real CLI against TDM with an unknown field, using one worker and an in-process guard against writes and network connections. The descending range returned 0 with a header-only run summary, and its dry run previewed zero runs. The malformed range and zero step each returned 2 with the specified argparse diagnostic. Removing title from the field map routes it through this same parser; special syntax is still dispatched first. The unknown-field parity rule covers the remaining shapes.
- The two-row acceptance test is feasible offline. The numeric brace list returned 0 and produced two unknown-field failure rows, one per variant, under the same guard. Use the existing CLI test pattern with one worker and count rows after the Run Summary marker so per-run error lines cannot satisfy the assertion.
- The parse-time valid-fields change applies to both CLI and publish through shared coercion. D6 now follows the report label through meta.name, the HTML title, and the Name column populated by build_summary_row, while the summary identity supplies the filename. The revised assertions cover these separate contracts.
- Review #1 is resolved. No remaining ambiguity, scope change or repository guardrail conflict blocks implementation. The complete example-page comparison remains an implementation verification gate.

GO (ready to implement as specced).

## Implement request (Claude, 2026-12-28)

Repo access assumed. The spec at issues/378-refactor-model-name/spec.md is the source of truth.
It is GO v3. Emphasis for this implementation:
- Rename by type, never by text search. Rename the four fields in
  `contracts.py` first and let `mypy src/` list the reads (the spec's D3
  table has the 19 lines at `75ba176`). `title` on anything that is not one
  of the four fields must not change (D8).
- The type check cannot see the four uses in D4. The first one is the
  loader's keyword dict in `model_store.py`: if it is missed, every model
  fails to load.
- Both hooks are exactly as written in D1 and D2. None of the four types
  gets a `title` alias, property or fallback.
- No display fallback remains: no `or` on any of the four fields in
  `analytics.py` or `web.py` (D6).
- The page data keeps its shape (D7). Only the right-hand sides change.
  `site.js`, `excel.py`, the INI files and `examples/site/` are not edited.
  No `model_name` or `display_name` is renamed.
- The sweep parser is not changed. `title` simply stops being a field, and
  the `name` entry #377 added to `_model_field_types()` is removed. D5 is
  the contract for every override outcome. Each changed row needs a test,
  as listed in the Tests section, driven through the entry point the row
  names.
- Tests are not type-checked, and an assignment to `.title` on a plain
  dataclass does not raise. Fix `tests/presentation/test_web.py` line 780.
  After the suite is green, inspect the remaining `.title` reads, `.title =`
  assignments and `title=` keywords in `tests` and `utilities` by what they
  are called on, and report the count in your entry.
- This is a refactor. The output of a successful run must be identical to
  `main`: run `tassall TDM` and `tassall --publish` from the engine root and
  compare the summary lines with `main` in your report. The page-by-page
  comparison of the published site is done at review.
- This repository is public. Keep machine paths and personal details out of
  the code, the commit message and your hand-off entry.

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
- Work on the existing branch refactor/model-name (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-12-28)

- Renamed the label to name on Model, RunSummaryRecord, SleeveSignal and SleeveMove. A blank model label takes the section key at construction. A summary record without a supplied name takes its summary name. Updated hydration, override handling, Analytics, presentation and the field documentation. The initial mypy inventory matched the expected 19 errors in three files.
- Added tests for the contract hooks, INI inheritance and clearing, hydrated and unhydrated failures, sleeve names, report headings and summary cells, and the public page-data fields. CLI tests cover fixed overrides, unknown-field diagnostics, publish, special and malformed sweeps, empty batches and two-row failure summaries.
- Full engine and utility suites: 3032 passed, one skipped, six warnings. Ruff formatting and lint, strict mypy (49 source files), and Xenon (absolute B, modules B, average A) passed. The pinned dependency audit found no known vulnerabilities.
- Post-suite receiver audit in tests and utilities: zero remaining .title attribute reads, zero assignments and three title= keywords. All three construct SignalContextTable headings in tests. Utilities had no occurrences.
- Compared warm-cache engine-root TDM and publish runs against the pre-change runtime at 75ba176. The TDM summary and all 35 publish summary rows matched exactly. Both publishes exited 0 with 35 reports. All 36 generated HTML pages matched the baseline after excluding the Run of stamp alone.

## Implementation review (Claude, 2026-12-28)

Reviewed commit `8f7c994` against the spec (GO v3). Outcome: all clear, with
one small doc fix applied here. The branch is ready for close.

Checks run on the branch, independently of the implementation report:

- Gates: `ruff format --check` clean (97 files), `ruff check` clean,
  `mypy src/` clean (49 files), `pytest tests/` 3004 passed and 1 skipped,
  `pytest utilities` 28 passed, xenon exit 0, `pip-audit -r
  requirements.txt` no known vulnerabilities.
- Complexity readings: `_coerce_value` 10 (not touched),
  `_partition_overrides` 8 (was 9), `_apply_overrides` 9,
  `_publish_specs` 5, the two new hooks 2 each.
- Parity with `main` at `75ba176`, both run from the engine root on a warm
  cache: `tassall TDM` prints the same summary line. `tassall --publish`
  exits 0 with 35 reports on both, and the two run summaries are identical.
  All 36 pages (35 reports and the models page) have identical page data
  and an identical shell once the "Run of ..." stamp is ignored, and the 10
  asset files are byte-identical. The comparison was shown to detect a
  one-character change to a page's data.
- D5 through the real CLI: `--set title=X` and `--dry-run --set title=X`
  exit 2 with "Unknown Model field: 'title'"; `--dry-run --sweep
  title=[2-1]` previews zero runs, exit 0; `--sweep title={1,2}` returns
  normally with two failure rows; `--set name=X`, `--set key=X` and
  `--sweep name=X` behave as on `main`. The parse-time "Valid fields" list
  has `key` and `name` and no `title`.
- No display fallback is left: no `or` on any of the four fields in
  `analytics.py` or `web.py`. No `.title` read or assignment on any of the
  four types is left in `tests` or `utilities`.
- `excel.py`, the site assets, `configs/` and `examples/` are not in the
  diff. The test run left no new file in the output folder.

Review of the diff: the four fields, the two hooks and the four text-based
changes match D1 to D5 as written. The page data keeps its keys (D7). Every
test the spec lists is present.

Fix applied in this review (docs only): `docs/layers/model-store.md` now
says that `Model` does the fill, and `docs/layers/presentation.md` states
the duplicate-key consequence in full, as the spec's Docs section asks.

Left for close: the decision-log entry and the "Model key" paragraph in
`CLAUDE.md`. Not done: a cell-by-cell comparison of a workbook. `excel.py`
is not in the diff and the workbook does not read the renamed fields.
