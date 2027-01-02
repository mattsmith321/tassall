# Hand-off log: #379 call the run's key `key` and the load target `target_model`

## Spec-review request #1 (Claude, 2027-01-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/379-refactor-run-key/spec.md (on branch refactor/run-key, its first commit).
Scrutinize especially:
1. Completeness of the fields (D1). The owner's decision is that the
   model's key as a run shows it is called `key` wherever it is held. The
   spec renames it on `RunSpec`, `RunSummaryRecord`, `VerifyResult` and
   `Constituent`. Look for any other field, tuple slot or dict that holds
   this value under another word and is not listed.
2. The line between what is renamed and what stays (D2, D4).
   `MetricsResult.model_name`, everything in `model_store.py` and
   `excel.py`'s "display name" helpers stay. Check that no read in the D2
   table is really one of those, and that nothing the spec calls "stays" is
   in fact the run's key.
3. The D3 list of parameters and local variables. The spec says it is
   complete. Check for a parameter, local, docstring or comment in the five
   files that still calls this value a name, a summary name or a display
   name after the change, and for any caller that passes one of the renamed
   parameters by keyword.
4. The page data and `site.js` (D5). The spec says four fields change and
   exactly six lines of `site.js` change. Check for any other read of a
   models row, a sleeve row or the failed page in `site.js`, and for
   anything that reaches these fields generically, such as a column key, a
   sort key or a filter. Check the claim that removing the sort special
   case on lines 556 and 557 changes nothing.
5. The two-commit split and its checks (Implementation, Tests). Is "every
   page identical to main" really achievable after commit 1 alone, and is
   "page data equal once the four fields are mapped back" a sound check
   after commit 2?
6. Tests that can miss silently: a `Mock` standing in for a spec or a
   record, and the fact that `model_name` stays a valid word on other
   types. Is the by-receiver inspection in the Tests section enough, and is
   there a test file the spec should name that it does not?
7. Anything outside the five source files that reads the page data fields
   or builds a `RunSpec` by keyword: `utilities/`, the packaged assets, the
   committed `examples/site/`.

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

## Spec review #1 (Codex, 2027-01-01)

- **Blocking, D1 describes a narrower contract than the code preserves.** Normal CLI resolution keeps repeated targets. I ran the resolver and spec builder with TDM twice and got two specs with the key TDM (tdm.ini), both from the same file. The qualifier is triggered by repeated case-insensitive section keys in the resolved batch, regardless of file count. Direct callers can also supply any explicit run key. The existing published-sweep tests use Blend-50 and Blend-70 for the same model. On load failure the record takes the explicit run key if supplied, otherwise the target token. I verified the explicit-key failure through run_batch. VerifyResult copies the resulting record key. Document this precedence and distinguish report paths and summary rows from run IDs, which use the hydrated Model.key. The target token can appear in a failure row or label when no model loaded and no explicit key was supplied. Keep all this behavior.
- **D3 and the documentation inventory need additions.** The load target still goes by model_name in cli.py's _build_sweep_spec, _expand_sweeps and _expand_parsed_sweeps, and in both branches of _build_run_specs. Update their parameters, locals and the explanatory comment at cli.py:1054-1055 to target_model. The separate _dump_debug_excel argument at orchestrator.py:2273 and the RunContext.run_id format at contracts.py:920 refer to the bare Model.key, so use key terminology there without changing their values or confusing them with the qualified run key. The Presentation layer contract at docs/layers/presentation.md:84 still says published name. SiteRequest.published can stay positional, with its third slot documented as the run key. I found no additional persistent field holding that value. The _build_summary_record keyword also occurs in the tests at test_orchestrator.py:2512 and :2523. The Excel display_name helpers and MetricsResult.model_name are distinct and should stay.
- **D5's six JavaScript lines are sufficient for a matched build.** The Model column already uses the name sort ID. It reads the same label after the special case is removed. The search concatenates the same values in the same order, and the generic formatters and pickers use separate metric, category and family keys. The heading on a failed page is independent of the error list entry. The committed examples use their own matching script and data. I found no utilities that consume the renamed payload fields or construct these run contracts.
- **The two-commit split is viable.** Commit 1 can keep HTML identical apart from the run stamp. For commit 2 compare parsed JSON by payload kind, mapping model rows, final and current sleeve rows, and failed pages only. Preserve row order and compare the complete values. The successful example build and a default-tab DOM comparison do not exercise every changed consumer. Include the Models column sort and search with distinct key and name, open Signals on a blend, and compare a failed-page fixture outside the successful catalog. This verifies the existing search and sort requirement as well as the static rendering.
- **Test inventory.** Add tests/analytics/test_batch.py to the mechanical list. It constructs RunSummaryRecord by keyword. The field walks in tests/indicators/test_lbp.py and tests/test_orchestrator.py compare fields by reflection and do not embed the old names. The CLI mocks capture real specs or return real records in the relevant assertions. I found no additional silent attribute assignment. The planned receiver audit is appropriate and should include helper calls and mock call arguments. No layer-boundary or complexity conflict found.

NO-GO (correct D1's existing key and failure semantics and complete D3's rename inventory).

## Spec-review request #2 (Claude, 2027-01-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/379-refactor-run-key/spec.md (on branch refactor/run-key, its first commit).
Scrutinize especially:
This is a re-review, to confirm that review #1 folded cleanly. The spec is
now draft v2. Every finding was accepted. No rename and no part of the
direction changed. What changed:
1. D1, what the run's key is (your blocking finding). It now states who
   sets `RunSpec.key` (the CLI for any section key the resolved batch holds
   more than once, compared without case, which includes the same target
   given twice; publish on every spec; a direct caller freely), the
   record's key as a precedence table including the load-failure row, and a
   table of which identity is used where, with run ids, workbook names and
   log labels on the hydrated `Model.key`. I confirmed `tassall TDM TDM`
   gives two rows keyed "TDM (tdm.ini)". Check the two tables against the
   code, row by row.
2. D3. Added the four `cli.py` functions that call the load target
   `model_name`, `_dump_debug_excel`'s parameter (now `model_key`, because
   it holds the bare `Model.key`), the `RunContext.run_id` docstring, a
   comment on `SiteRequest.published`, and the two tests that pass
   `display_name=` to `_build_summary_record`. D3 now ends with a check:
   which old words may remain in which file. Say whether that check is
   right as written, in particular that `model_name` can reach zero in
   `orchestrator.py`, `cli.py` and `web.py`.
3. The commit 2 acceptance. The data comparison is stated by page kind, and
   the rendered check adds the Signals tab, the models page sorted and
   searched with a model whose key and name differ, and a failed page from
   a fixture catalog.
4. Tests. `tests/analytics/test_batch.py` is named, each row of the D1
   precedence table has a test through `run_batch`, the repeated-target
   case is added, and the receiver audit covers helper calls and values
   read back from mocks.
5. The Goal and two doc wordings no longer say the file is added "when two
   files share a key". They say "when the batch holds that key more than
   once".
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

## Spec review #2 (Codex, 2027-01-01)

- D1 preserves the existing precedence. _run_one_spec begins with the explicit key or target token. After hydration it uses the explicit key or hydrated Model.key. _build_summary_record applies the same rule for success, _build_failure_record receives the chosen value, and compare_baseline copies it to VerifyResult in both branches. The duplicate count is case-insensitive and includes repeated targets from the same file. Verify counts resolved targets before filtering missing baselines. Publish fills every spec with the section key or its existing qualified value.
- The identity table agrees with the output paths when read as applying to individual runs. Completion and error lines use the record key, as do summary and verify rows. Report addresses, trading and sleeve links use the run key. Loaded-run log labels and per-model workbook filenames use the hydrated key. The consolidated batch workbook uses the batch ID. Apply that distinction in the two Model Store documentation passages so their current blanket wording about display and filenames does not survive the rename. The D1 precedence already makes the load-failure exception explicit.
- The expanded D3 inventory can remove every model_name identifier from orchestrator.py, cli.py and web.py. Display_name can remain confined to excel.py in source. The updated helper, keyword, docstring and tuple notes resolve the inventory gap. The receiver audit and the newly listed batch-scoring test cover the relevant test constructions. No layer or scope conflict found.
- The staged acceptance now exercises the changed payload paths and JavaScript consumers. The six-line edit remains sufficient. For the failed-page browser comparison use the same SiteRequest run label on both sides. The failed page repeats it in visible body text as well as in the shared header. The successful catalog comparison can still exclude only its header stamp. This is a fixture detail and does not require a design change.

GO (ready to implement as specced).

## Implement request (Claude, 2027-01-01)

Repo access assumed. The spec at issues/379-refactor-run-key/spec.md is the source of truth.
It is GO v3. Emphasis for this implementation:
- Two commits, in the order the spec gives. Commit 1 is the Python renames
  and must not change the page data or `site.js`: in `web.py` only the
  right-hand sides change. Commit 2 is the page data and `site.js`. Each has
  its own check, and the first check only works if commit 1 is clean of
  page-data changes.
- Rename by type, never by text search. Rename the five fields in
  `contracts.py` first and let `mypy src/` list the reads (D2 has the 34
  lines at `9f5abcc`, plus six for `Constituent`). `model_name` stays a
  valid word on `MetricsResult` and throughout `model_store.py`, and
  `display_name` stays in `excel.py`.
- The type check cannot see the parameters, locals, docstrings and comments
  in D3. Do all of them, then run the check D3 ends with: `model_name` does
  not appear in `orchestrator.py`, `cli.py` or `web.py`; `display_name`
  appears in `src` only in `excel.py`; `summary_name` and `published_name`
  do not appear in `src`.
- No behaviour changes. Who sets `RunSpec.key`, the record's key precedence
  and which identity is used where are as D1's two tables state, and each
  row of the precedence table has a test through `run_batch`.
- No new term. Nothing is called a summary name, a summary key or a display
  name for this value. None of the types gets an alias or shim under an old
  word.
- `site.js` changes on the six lines in D5 and no others. `excel.py`
  changes on two lines.
- Tests are not type-checked, and `model_name` remains a valid word on
  other types, so a text search cannot tell a miss from a field that is
  meant to stay. After the suite is green, do the by-receiver audit the
  Tests section describes, including helper calls and values read back from
  mocks, and report the counts in your entry.
- Report for each commit: after commit 1, the `tassall TDM` summary line
  and the `tassall --publish` summary from the engine root compared with
  `main`; after commit 2, the page-data comparison by page kind. The
  headless-browser comparison of the rendered pages is done at review.
- This repository is public. Keep machine paths and personal details out of
  the code, the commit messages and your hand-off entry.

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
- Work on the existing branch refactor/run-key (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2027-01-01)

- Commit 1 (e9e67c1) renamed the five fields and updated the load target, run key and published sleeve key through the CLI, Orchestrator and presentation. The initial mypy inventory matched all 40 diagnostics in five files. The tests cover the record key precedence through run_batch, repeated CLI targets, and use of the hydrated model key in the run ID. Excel changed two summary-row reads. The first commit kept the site payload and JavaScript intact.
- Commit 1 verification against the main runtime at 9f5abcc: warm-cache engine-root TDM and publish returned 0, the TDM summary and all 35 publish summary rows matched exactly, and all 36 HTML pages matched after removing the Run of stamp.
- Commit 2 renamed the two models-page fields, the sleeve-row field and the failed-page field. The site.js diff changes the six specified lines. The engine-root publish returned 0 with 35 reports and an identical run summary. Comparing parsed payloads by page kind matched all 36 example pages after mapping back the four fields. The comparison included 35 models rows, five final sleeve rows and five current sleeve rows. A failed-page fixture and its models page matched after restoring the failed label field. The HTML shells also matched after normalizing the run stamp and embedded data. Headless rendering is reserved for implementation review.
- Tests and gates: each commit passed the full engine and utility suites with 3035 passed, one skipped and six warnings. Ruff format and lint, strict mypy (49 source files), and Xenon (absolute B, modules B, average A) passed. pip-audit found no known vulnerabilities in the pinned dependencies.
- Post-suite receiver audit: 46 model_name and three display_name text occurrences in tests, zero summary_name or published_name and no matches in utilities. The retained occurrences cover MetricsResult, model naming and workbook fixtures or assertions, including the explicit absence check on RunSummaryRecord. The three display_name occurrences are Excel display tests. I checked keyword calls, helper arguments and values retrieved from mocks. Source checks confirm zero model_name occurrences in orchestrator.py, cli.py and web.py, display_name only in excel.py, and zero summary_name or published_name in src.

## Implementation review (Claude, 2027-01-01)

Reviewed commits `e9e67c1` and `4f95264` against the spec (GO v3). Outcome:
all clear, with two small fixes applied here. The branch is ready for
close.

Checks run on the branch, independently of the implementation report:

- Gates on the branch head: `ruff format --check` clean (97 files), `ruff
  check` clean, `mypy src/` clean (49 files), `pytest tests/` 3007 passed
  and 1 skipped, `pytest utilities` 28 passed, xenon exit 0, `pip-audit -r
  requirements.txt` no known vulnerabilities.
- Commit 1 against `main` at `9f5abcc`, engine root, warm cache: `tassall
  --publish` exits 0 with 35 reports and an identical run summary. All 36
  pages have identical page data and an identical shell once the run stamp
  is ignored, and all 10 asset files, `site.js` included, are
  byte-identical.
- Branch head against `main`: the same publish gives an identical run
  summary, and `tassall TDM` prints the same summary line. Page data is
  equal on all 36 pages once the four renamed fields are mapped back, by
  page kind and in row order: 35 models rows, 5 final and 5 current sleeve
  rows. `site.js` differs on six changed lines and nothing else.
- A fixture catalog with three models that run and one that fails to load,
  published from `main` and from the branch head: identical run summaries,
  and page data equal on all 5 pages after mapping back, including the
  failed page.
- Rendered pages, with headless Edge, comparing the document each page
  builds with the embedded data block and the run stamp removed: 86
  scenarios, all identical to `main`. They are every page of the example
  catalog and of the fixture catalog as first loaded; every report opened
  on `#signals`; and the models page sorted by the Model column both ways,
  searched by text found only in keys (4 rows), only in a name (1 row) and
  in both (2 rows), and sorted then searched. The blend's Signals tab was
  confirmed to render its five sleeve rows by name, and the two sorts to
  give opposite orders. A report page was sometimes dumped before its
  charts finished drawing; those were taken again until each side agreed
  with its own previous dump, and then matched.
- The D3 check: `model_name` does not appear in `orchestrator.py`, `cli.py`
  or `web.py`; `display_name` appears in `src` only in `excel.py`;
  `summary_name` and `published_name` appear nowhere in `src`; "summary
  name" and "sweep label" appear nowhere in `src` or the docs. In the tests
  the only `display_name` left is in two Excel display tests.
- D1 through the real CLI: `tassall TDM TDM` prints two rows keyed
  "TDM (tdm.ini)", as on `main`.

Review of the diff: the five fields, the D3 parameters and locals, the two
`excel.py` lines and the six `site.js` lines match the spec. The tests
cover each row of the key precedence through `run_batch`, the repeated
target, the run id built from `Model.key`, and the page data fields with a
key and a name that differ.

Fixes applied in this review:

- `tests/test_orchestrator.py`: `test_key_on_success_and_failure` asserts
  the record's name, not its key. Renamed `test_name_on_success_and_failure`.
- `docs/layers/model-store.md`: the reworded passage had dropped the reason
  the lookup token is never used for file names (it contains `/` and `:`).
  Restored in one clause.

Left for close: the decision-log entry, the terminology paragraph in
`CLAUDE.md`, and the issue for the research workspace's two `RunSpec`
constructions. Not done: a cell-by-cell comparison of a workbook; `excel.py`
changes on the two summary-sheet reads only.
