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
