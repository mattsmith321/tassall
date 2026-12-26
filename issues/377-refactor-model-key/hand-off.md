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
