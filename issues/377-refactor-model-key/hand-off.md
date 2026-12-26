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
