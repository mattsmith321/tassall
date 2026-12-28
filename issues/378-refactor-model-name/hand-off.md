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
