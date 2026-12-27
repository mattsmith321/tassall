# Hand-off log: #377 rename Model.name to Model.key

## Spec-review request #1 (Claude, 2026-12-26)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/377-refactor-model-key/spec.md (on branch refactor/model-key, its first commit).
Scrutinize especially:
- D3, uses that reach the field by its name as text. The spec claims there
  are exactly three: `non_overridable_fields` and the explicit checks in
  `_partition_overrides`, the `forbidden` set in `_publish_specs`, and the
  "Unknown Model field" branch of `_coerce_value`. Hunt for any other place
  where the string `name` stands for this field: `getattr`, `asdict`,
  `dataclasses.replace` keywords in `src`, dict or JSON keys built from the
  model, INI hydration, sweep parameter handling, verify baselines, cache or
  memo keys, pickling across workers, log formats, and Excel or site code
  that reads a model attribute by name.
- D2, the inventory. It lists 66 `mypy` errors in 8 files after renaming the
  field at `45c00af`. Check that the list is complete and that no read of
  the field is hidden from `mypy` (an `Any`-typed value, a `cast`, a
  `# type: ignore`, a duck-typed parameter, or a helper typed loosely enough
  to accept a `Model` without checking its attributes).
- D3 item 3, the `name` entry added to the map `_model_field_types()`
  returns. That map is also read at two other places in `cli.py` (the sweep
  paths near lines 770 and 906). Check what a phantom `name: str` entry does
  there, and whether `--sweep name=...` still ends in the D4 refusal and not
  in some other error or, worse, a run.
- D4, the refusals. Check the order of the explicit checks against the
  unknown-field check, for `--set`, `--sweep`, `[publish] set` and a direct
  override dict, and that `key` cannot slip through any of the four.
- D5, leaving every `model_name` alone. Check each of the four fields
  against the description of what it holds, and say if one of them is in
  fact always the bare section key.
- The complexity readings in Constraints, and whether the D3 and D4 changes
  can be made without any function passing 10.
- The claim that no output changes: workbook text, file names, run ids,
  summary rows, site page data and log lines. Look for an output that
  includes a field name (a `repr`, a serialised dataclass, a header built
  from field names).
- The tests section. Tests are not type-checked. Say whether "the suite
  fails loudly on a miss" holds, or whether some test reads the attribute in
  a way that would pass silently.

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

## Spec review #1 (Codex, 2026-12-26)

- **Blocking, sweep refusal (D3/D4).** In presentation/cli.py:770, both the compatibility entry for name and the real key field have type str. The integer check at line 906 returns false for both. An ordinary sweep such as --sweep name=X exits with the numeric-glob grammar error before a RunSpec exists. Some special syntax fails even earlier at line 767. Specify a field check before special grammar dispatch if D4 wording is required. Exercise both fields through the CLI sweep entry point, assert the reason and verify that no batch starts. Coercion tests alone miss this defect.
- **Blocking, diagnostic compatibility.** An unrelated unknown --set parameter prints the real dataclass fields at cli.py:267. D1 changes its valid-fields list from name to key, even though key cannot be overridden. D3's synthetic hint does not preserve that list. Decide whether to preserve the existing diagnostic or accept the list change, and test the chosen behavior. Also account for the old unknown-field diagnostic for key on each input surface when describing observable changes.
- **Other override paths.** Ordinary --set coercion accepts both as strings under D3. The explicit flat-override checks at orchestrator.py:1692-1718 precede unknown-field validation, protecting direct calls and hydrated CLI runs. Publish coerces first and checks forbidden names before target resolution (cli.py:1531-1541). Both names must survive coercion for the publish-specific refusal.
- **Inventory and output.** The source reads and hydration keyword align with the eight-file inventory on inspection. I found no additional identity-dependent dynamic attribute lookup, serialized Model payload, workbook header or site key. The verify lookup uses file/section pairs, worker inputs use run specs, and output labels, memo identities and run IDs consume string values. None of the four D5 fields is always a bare section key. VerifyResult copies the summary name, MetricsResult also receives tickers, and RunSpec can carry an encoded target. I did not independently generate the 66 diagnostics by editing the checkout.
- **Tests and documentation.** I found no defaulted getattr hiding a test read. An executed old read on a real Model fails, including reads through recorded mock call arguments. A green suite alone does not establish that every branch executed. Inspect remaining attribute uses and helper keywords by receiver. Include the stale identity references at analytics/analytics.py:167, orchestrator.py:1949 and tests/test_orchestrator.py:2887 in the docstring pass. The layer docs identified in the spec match current usage. No layer-boundary or scope conflict found.
- **Complexity.** Radon confirms 10 for _coerce_value, 9 for _apply_overrides, 8 for _partition_overrides and 5 for _publish_specs. Updating the map and forbidden set adds no branches. One extra partition check gives 9. _parse_sweep_arg is 4, leaving room for an early refusal.

NO-GO (resolve sweep refusal precedence and the unknown-field diagnostic contract).

## Spec-review request #2 (Claude, 2026-12-26)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/377-refactor-model-key/spec.md (on branch refactor/model-key, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #1 folded cleanly. The spec is now
draft v2; its Review log lists the five changes. Both blocking findings and
all four notes were accepted. Check in particular:
- Sweeps (blocking item 1). The spec no longer claims the D4 wording for
  `--sweep`. It keeps the sweep parser's existing "not sweepable via the
  numeric glob grammar" error for `name` and for `key`, and adds no check to
  the sweep path. Confirm that this is what the D3 map entry and the real
  `key` field produce at `_parse_sweep_arg`, for a plain value and for a
  brace list, including any value shape that `_parse_special_sweep` would
  catch first. Say if any sweep input could still start a batch.
- The diagnostic contract (blocking item 2). D4 now has a table of every
  observable change by input surface, with a "Today" and an "After" column.
  Each "Today" cell was run against `main` at `45c00af`. Check each "After"
  cell against the design, and say if a surface or a row is missing.
- The decision to accept `key` replacing `name` in the "Valid fields" list
  of the unknown-field error, and not to add the synthetic `name` entry to
  that list.
- The new test items: the two sweep cases through the CLI sweep entry
  point, the "Valid fields" assertion, and the inspection of remaining
  `.name` reads and `name=` keywords in tests by receiver.
- The three stale docstring references added to the Docs list.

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

## Spec review #2 (Codex, 2026-12-26)

- **Blocking: dry-run changes success and exit status.** For a resolved target, `--dry-run --set key=X` currently fails in CLI coercion. D3 lets it reach the successful preview at cli.py:1934, before the Orchestrator validates overrides. Conversely, `--dry-run --sweep key=[1-2]` currently previews two runs and will become a parse error. Explicitly accept both transitions in D4 and the output constraint. Test stdout and exit status for these two cases.
- **Blocking: split the sweep rows by grammar.** I exercised the existing sweep expander with the current type map and with both names mapped to str in memory. Today `key={1,2}` and `key=[1-2]` each produce two RunSpecs, so normal execution can enter run_batch and reject the unknown override there. After D3 both fail before spec creation. Plain X and a single-token-per-element list such as {A,B} give the ordinary errors described in the table. For both fields, before and after, a tuple set such as {1 2,3 4} gets the length-tuple error, EV([1-2]) gets the length-enumeration error, reversed EV gets the reversal error and malformed EV gets its syntax error. Special dispatch precedes the generic guard at cli.py:766-771. No value shape for either field can produce a RunSpec after D3. Keep the parser unchanged, qualify the acceptance wording, and include a numeric range and a special-syntax example in the CLI tests.
- **Other diagnostic rows.** The normal --set, direct-dict and publish refusals match the specified check order. The changed valid-fields list also reaches an unrelated unknown field in [publish] set through the shared _collect_base_overrides call. Extend the unknown-field row to cover that surface. Keeping synthetic name out of the reflected list is consistent. Test exact list elements so unrelated strings cannot satisfy the assertion.
- **Review #1 follow-through.** The receiver-based inspection covers unexecuted test and utility code. All three stale docstring references are correctly located. The ordinary sweep tests should assert that the batch runner was never called. No additional layer, scope or complexity conflict found.

NO-GO (correct the dry-run and sweep contracts and align the acceptance tests).

## Spec-review request #3 (Claude, 2026-12-26)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/377-refactor-model-key/spec.md (on branch refactor/model-key, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #2 folded cleanly. The spec is now
draft v3; its Review log lists the four changes. Both blocking findings and
both notes were accepted, and the design is unchanged: D4 and the tests were
corrected. Check in particular:
- The `--dry-run` table in D4 (blocking item 1). Both transitions are stated
  and accepted. Each "Today" cell was run against `main` at `45c00af`.
  Confirm the "After" cells, and say if any other `--dry-run` outcome
  changes.
- The sweep table in D4, now split by the shape of the value (blocking item
  2). Confirm each row for `name` and for `key`, that numeric shapes of
  `key` are the only ones that produce run specs today, and that the
  statement "after this change no value shape produces a run spec" holds
  with the sweep parser left unchanged.
- The unknown-field row, which now covers `[publish] set`, and the test that
  asserts on the elements of the "Valid fields" list.
- The test list as a whole against D4: every changed row should have a test,
  and the sweep tests should assert that the batch runner was never called.
- Whether anything in D4 now contradicts D3 or the Constraints section.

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

## Spec review #3 (Codex, 2026-12-26)

- D4 gives the correct dry-run outcomes for a single resolved target. Fixed key now passes coercion and reaches the preview before override application. A formerly valid numeric key sweep fails before preview. These are the two success/failure transitions for the individual inputs under review. The sweep transition includes numeric brace lists and stepped ranges. Inputs already rejected can still show the revised diagnostics listed in D4.
- The sweep table agrees with dispatch order. For either spelling, tuple sets and EV forms retain their specific errors. Plain X, single-token brace lists and ranges reach the known-string guard after D3. Today only key can reach numeric expansion, and only successfully parsed integer globs can produce specs. This includes combinations of globs: cli.py:825 extracts tokens from the value. After D3 neither spelling can produce a RunSpec. The existing sweep parser suffices.
- The unknown-field row correctly covers both fixed CLI and publish overrides. The proposed assertions check exact list elements on both paths. Tests cover the changed rows through coercion, runtime guards, publish handling and real CLI dispatch. For the brace-list cases, parameterize both {A,B} and {1,2} to exercise the two distinct baseline behaviors explicitly. Every sweep case requires the batch runner to remain uncalled. Capture argparse errors on stderr and preview output on stdout.
- Editorial qualification in Constraints: D4 also changes normal (non-preview) failure timing. For example, a numeric key sweep previously printed failed batch summary rows and returned from main normally; after D3 argparse exits 2 before a summary exists. Conversely a fixed key now reaches runtime failure reporting. Read the output exception as covering the full D4 rows, including exit status and presence of a failure summary. D4 already specifies which stage handles each input, so this requires no design decision. Successful backtest output retains its existing acceptance criteria.
- The requested docstring and receiver audits remain in scope. No unresolved implementation ambiguity, layer-boundary conflict or guardrail issue found.

GO (ready to implement as specced).

## Implement request (Claude, 2026-12-26)

Repo access assumed. The spec at issues/377-refactor-model-key/spec.md is the source of truth.
It is GO v4. Emphasis for this implementation:
- Rename by type, never by text search. Rename the field in `contracts.py`
  first and let `mypy src/` list the reads (the spec's D2 table has the 66
  lines at `45c00af`). `.name` on anything that is not a `Model` must not
  change, and no `model_name` field or parameter is renamed (D5).
- `Model` gets no alias, property or fallback called `name`. `Model.title`,
  the loader line that fills it and the INI files are not touched.
- The sweep parser is not changed. The only edit on that path is the one
  entry added to the map `_model_field_types()` returns (D3 item 3).
  `_coerce_value` is at complexity 10 and must not gain a branch.
- D4 is the contract for every override error. Each changed row needs a
  test, as listed in the Tests section, driven through the entry point the
  row names.
- Tests are not type-checked. After the suite is green, inspect the
  remaining `.name` reads and `name=` keywords in `tests` and `utilities` by
  what they are called on, and report the count in your entry.
- This is a refactor. The output of a successful run must be identical to
  `main`: run `tassall TDM` and `tassall --publish` from the engine root and
  compare the summary lines with `main` in your report.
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
- Work on the existing branch refactor/model-key (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-12-26)

- Renamed the Model identity field to key, keeping its position and string value. The initial mypy run identified the expected 66 diagnostics across eight files. Updated hydration, typed consumers, fixtures and documentation. The INI name annotation still supplies Model.title.
- Implemented the identity and annotation override refusals. Added coverage for fixed overrides, publish preflight, unknown-field list elements, ordinary and special sweep syntax, and both dry-run transitions. The sweep grammar is unchanged.
- After the suite passed, inspected the remaining Python attribute reads and call keywords by receiver. Tests contain 33 .name reads and 44 name= arguments. Utilities contain two reads and zero such arguments. None targets a Model. Also checked 14 pandas name assignments in tests.
- Full engine and utility suites: 3005 passed, one skipped, six warnings. Ruff format and lint passed. Strict mypy passed for 49 source files. Xenon passed at absolute B, modules B and average A. pip-audit reported no known vulnerabilities in requirements.txt.
- Compared successful engine-root CLI runs before and after using the warm cache. The baseline branch differed from main only in issue artifacts. The TDM summary matched exactly. Publish exited 0 with 35 reports in each run, and all 35 summary rows matched exactly.

## Implementation review (Claude, 2026-12-26)

Reviewed `main...HEAD` (implementation commit `9e9adb8`) against spec GO v4.

**Verdict: ready to merge. No fixes were needed.**

**Verified independently.**

- Gates: `ruff format --check`, `ruff check`, `mypy src/`, `xenon` and
  `pip-audit -r requirements.txt` are clean. `pytest tests/` is 2977 passed
  and 1 skipped; `pytest utilities` is 28 passed.
- Complexity: `_coerce_value` 10 (unchanged), `_partition_overrides` 9,
  `_apply_overrides` 9, `_publish_specs` 5.
- No output change. `main`'s `src` was exported to a scratch folder and run
  from the same run root with the same warm cache. `tassall TDM` prints the
  same summary line. `tassall --publish` exits 0 with 35 reports on both;
  all 35 summary rows are identical; all 36 pages carry identical data and
  an identical page shell apart from the run-time stamp; the ten asset
  files are byte-identical.
- D4, through the real command line on the branch: `--set key=X` and
  `--set name=X` each run and are refused with the specified wording;
  `--dry-run --set key=X` previews one run and exits 0; `--sweep key=[1-2]`
  (with and without `--dry-run`), `--sweep key={1,2}` and `--sweep name=X`
  exit 2 with the "not sweepable" error; a tuple-set value keeps its own
  error; the unknown-field list contains `key` and not `name`.

**Review of the diff.**

- The 66 typed reads and the one constructor keyword are renamed and nothing
  else on those lines changed. `model_name` fields and parameters,
  `Model.title`, the loader's `name:` line, the INI files and the sweep
  parser are untouched.
- The three text-based uses match D3: the `non_overridable_fields` set, the
  `forbidden` set for `[publish] set`, and the `name` entry in the map
  `_model_field_types()` returns, with its comment pointing at #378.
- Tests: every changed D4 row has a test at the entry point the row names,
  and the sweep and publish tests assert the batch runner was not called.
  I repeated the receiver inspection: the remaining `.name` reads in
  `tests` and `utilities` are on paths, pandas objects, dataclass fields,
  fonts and `os`; none is on a `Model`.
- The one new test that uses the real catalog
  (`test_cli_refuses_fixed_identity_and_label`) passes with the network
  blocked and writes no file: the refusal fires before any fetch.
- Docs: the spec's list landed, including the three stale docstrings.

**Not checked.** A cell-by-cell workbook comparison with `main`. The only
workbook change is `_model_display` returning `model.key`, which holds the
same value, and the workbook tests pass.

**Found during verification, not part of this change.** A publish from the
engine root builds 35 reports, not the 37 in `examples/site/`. On `main`
both sections of `configs/universe-demo.ini` carry `status: excluded`, so
the Universe-Demo pair is no longer published, while `examples/README.md`,
`docs/USAGE.md` and the sample site still describe and include it. That
came in with #373 and needs its own decision.
