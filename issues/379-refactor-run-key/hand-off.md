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
