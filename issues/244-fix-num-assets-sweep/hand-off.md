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

## Spec review #1 (Codex, 2026-09-06)

Findings:

- No correctness blocker. Runtime inspection of `typing.get_type_hints(Model)`
  confirms that the only exact-int flat Model fields are `num_assets` and
  `warmup_days`. `_unwrap_optional` returns the expected base hint for the
  current PEP 604 optional fields, there is no optional-int Model field today,
  and exact `is int` correctly excludes `open_run: bool`.
- D3's proposed placement has the claimed supported-grammar blast radius.
  Every supported special grammar that names a Model field (`source`,
  `trade_execution`, and all ticker fields) returns from
  `_parse_special_sweep` before the gate. `possession_mode`, the four weighting
  aliases, all other LBP aliases, `possession_breadth_threshold`, and
  `portfolio_weights` are not Model field names, so the membership test cannot
  reject their ordinary paths. No currently supported working sweep invocation
  is newly rejected.
- The normalization claim is correct. Brace, range, and stepped single-glob
  forms each become one-element lists through `itertools.product(*groups)`.
  Two globs become two-element lists, so the unchanged `len(value) != 1` guard
  retains the existing exactly-one-value diagnostic for scalar int fields.
- The `warmup_days` derived-field rejection is not bypassed: parsing and scalar
  projection preserve the key, while `_partition_overrides` rejects by key
  before applying replacements. Existing
  `test_explicit_warmup_days_override_rejected` covers direct scalar and mixed
  overrides, but it does not cover the required sweep-expansion-to-Orchestrator
  join. Therefore case 8 is absent in its specified form and should be added.
- `test_num_assets_sweep_keeps_legacy_list_shape` currently pins the behavior
  this issue intentionally changes. Implement case 2 by rewriting/replacing
  that test rather than leaving a contradictory regression test in place.
- Non-blocking test-strengthening recommendation: add
  `open_run={0,1}` to the non-int parse-time rejection coverage so the explicit
  bool-is-not-int requirement is protected against a future predicate
  regression. The exact predicate and the float/string cases otherwise make
  the acceptance bar sufficient.
- The documentation scope is appropriate. This is a local correction to the
  presentation CLI's documented sweep contract, not a new cross-layer or
  architectural decision; no decision-log entry is warranted.
- No scope creep, layer-boundary conflict, or ambiguity blocks a clean
  implementation. The Orchestrator and contracts remain unchanged, and the
  proposed scalar override matches the existing `--set` contract.

GO

## Implement request (Claude, 2026-09-06)

Repo access assumed. The spec at issues/244-fix-num-assets-sweep/spec.md is the
source of truth.
Spec is GO v2 with review #1 folded. Emphasis: implement the D1 predicate and
D3 gate exactly as specced (exact `is int` via `_model_field_types()` +
`_unwrap_optional`; gate placed after `_parse_special_sweep`, before
`_parse_numeric_sweep`); rewrite/replace
`test_num_assets_sweep_keeps_legacy_list_shape` rather than deleting coverage;
the `warmup_days` sweep-to-Orchestrator join test (case 9) and the
`open_run={0,1}` rejection test (case 7) are required, not optional.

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
- Work on the existing branch fix/num-assets-sweep (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation #1 (Codex, 2026-09-06)

Implemented the GO v2 spec on `fix/num-assets-sweep`:

- Added the resolved-type `_is_scalar_int_sweep_field` predicate and reused it
  to scalarize both flat int-typed Model fields and existing int-typed TAA
  projections.
- Added the post-special, pre-numeric parse gate for known non-int Model fields,
  with a parameter-specific not-sweepable error directing users to `--set`.
- Replaced the stale list-shape `num_assets` regression with brace/range scalar
  coverage; added cross-product, multi-glob, float/string/bool rejection, and
  `warmup_days` sweep-to-Orchestrator guard coverage. Strengthened the existing
  breadth-threshold regression with exact-int assertions.
- Added the `num_assets` example to CLI help and `docs/USAGE.md`, and documented
  scalar flat-int sweeps plus non-int rejection in the presentation layer doc.
- No decision-log entry was added, per the approved spec.

Verification:

- `python -m ruff format .` - clean (2 scoped Python files reformatted)
- `python -m ruff check .` - passed
- `python -m mypy src/` - passed (47 source files)
- `python -m pytest tests/` - passed (2458 passed, 1 skipped)
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` - passed
- `python -m pip_audit -r requirements.txt --desc` - passed, no known
  vulnerabilities
- `.venv\Scripts\tassall.exe TDM --sweep "num_assets={1,2}"` - passed; both
  scalar-labeled variants completed and appeared in the batch summary
- `.venv\Scripts\tassall.exe TDM --set "num_assets=2"` - passed; all reported
  result fields matched the sweep's `num_assets=2` row except the expected
  sweep-only Variant label

Implementation complete and ready for review. No push, PR, merge, or `main`
operation performed.

## Verification record (Claude, 2026-09-06)

/review-implementation: independently verified - suite 2458 passed / 1
skipped; CI gates all clean (ruff format, ruff check, mypy src/, xenon
max-absolute B, pip-audit); real CLI acceptance runs from engine root:
`tassall TDM --sweep "num_assets={1,2}"` completed both scalar-labeled
variants, `tassall TDM --set "num_assets=2"` control field-identical to the
sweep's num_assets=2 row (Variant label only difference),
`--sweep "start_balance={10000,20000}"` rejected with the new not-sweepable
error. Source faithful to spec GO v2 on every point (D1 predicate, D3 gate
placement, D2 predicate swap, test cases 1-10 incl. the three review-#1
requirements). One trivial fix applied directly: 50cbea0 (USAGE.md wording -
LBP aliases are not flat Model fields).

Matt-run /code-review: ZERO findings survived verification (candidate
concerns all refuted against code: lbp_lengths alias immunity to the gate,
bool exclusion, EV/tuple-set leak, warmup_days parse-then-apply as specced,
apply-path scalar shape identical to --set, both _parse_sweep_args call
sites guarded, parser.error wrapping). Branch ready to merge.
