# Hand-off log - #244 fix/num-assets-sweep

## Spec-review request #1 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/244-fix-num-assets-sweep/spec.md (on branch
fix/num-assets-sweep, its first commit).
Scrutinize especially:
- The D1 predicate against the real resolution chain: `_model_field_types()`
  is `typing.get_type_hints(Model)` under PEP 563 string annotations; confirm
  `_unwrap_optional` + exact `is int` behaves as claimed for every flat Model
  field (bool `open_run` excluded, `int | None` fields if any, `warmup_days`
  unwrapping without bypassing the Orchestrator derived-field rejection).
- The D3 gate's blast radius: verify the spec's claim that every param with a
  working sweep grammar is dispatched inside `_parse_special_sweep` before the
  gate, and that LBP alias keys and `possession_breadth_threshold` can never
  hit the `_model_field_types()` membership test. Look for any currently
  working `--sweep` invocation the gate would newly reject.
- Interaction with `_normalize_sweep_groups` / `itertools.product`: confirm
  the single-element-list shape the unwrap consumes is invariant for brace,
  range, and stepped globs, and that the multi-glob case still routes to the
  existing exactly-one-value error rather than the new gate.
- The no-decision-log-entry call (Design) - challenge if the sweep-grammar
  contract change warrants an ADR.
- Test list sufficiency, including whether case 8 (`warmup_days`) coverage
  already exists in tests/test_orchestrator.py.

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
