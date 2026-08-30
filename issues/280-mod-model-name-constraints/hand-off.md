# Hand-off log - #280 constrain model names at Model Store load

## Spec-review request #1 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/280-mod-model-name-constraints/spec.md (on branch
mod/model-name-constraints, its first commit).
Scrutinize especially:
- The placement claim: that every load path (CLI bare-name resolution,
  file:section targets, batch expansion, recursive MODEL|Section constituent
  loads) funnels through `_hydrate`, so the single guard covers them all. Check
  for any path that builds or names a Model without passing through `_hydrate`
  (sweeps/overrides, `raw_verify_values`, anything in the orchestrator or CLI).
- Whether rejecting these names at load can break any legitimate existing
  usage the review sweep missed (engine `configs/*.ini`, lab catalog, test
  fixtures, defaults.ini interactions - e.g. a DEFAULT section or special
  sections like BACKFILLS/RISK_FREE reaching `_hydrate`).
- The deliberate minimalism: the spec rejects only leading `=` and
  leading/trailing whitespace. Confirm nothing else in the #277 identity
  surfaces (xlsxwriter write() dispatch rules) makes another character class an
  equally hard failure that belongs in this same minimal set.
- The constituent-path test (case 5): that the recursive reference load really
  surfaces the constituent's ModelError rather than wrapping or swallowing it.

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

## Spec review #1 (Codex, 2026-08-30)

Findings:

1. **Blocking - `_hydrate` does not cover an effective model name created by
   `--set` or `--sweep`.** `_partition_overrides()` treats every `Model`
   dataclass field except `open_run` and `warmup_days` as overridable, so
   `name` is currently accepted. `_run_one_spec()` hydrates the INI model first
   and then `_apply_overrides()` can `dataclasses.replace(model, name=...)`.
   For example, `--set name==GEM` parses the effective name `=GEM` after a safe
   section has already passed `_hydrate`; the final cross-field validation does
   not validate `Model.name`, and Presentation receives the unsafe replacement.
   This makes Design item 3's explicit sweeps/overrides coverage claim false.
   Revise the design with an owner-approved policy: either make `name` a
   non-overridable identity field, or validate the effective name in the
   post-override path as well as at hydration. The latter expands the stated
   file/test scope to `orchestrator.py` and its override tests. Add both fixed
   `--set` and swept-name coverage (or tests pinning their deliberate
   rejection).

2. **Blocking - leading `=` is not xlsxwriter's complete formula-dispatch set,
   and the chart portion of the stated rationale is inaccurate.** In the
   installed xlsxwriter 3.2.9, `Worksheet._write_token_as_string()` dispatches
   both a leading-`=` string and any string that starts with `{=`, ends with
   `}`, as formulas. Thus the valid ConfigParser section `[{=GEM}]` becomes an
   array formula on exact-name cell surfaces such as Performance Summary,
   Parameters, and Metrics, despite passing the proposed guard. Separately,
   chart names use `_process_names()` and formula-dispatch strings matching
   `^=?[^!]+!\$?[A-Z]+\$?\d+`; a valid section such as `[GEM!A1]` is therefore
   treated as a formula in the series name and in the prefixed chart title
   (the detection regex is not end-anchored). Conversely, arbitrary `=GEM`
   does not match the chart formula grammar and remains literal there, though
   it is still a formula on worksheet `write()` surfaces. These are the same
   wrong-cell/repair-risk class that motivates the change, so the exact
   two-rule constraint is under-scoped. Owner-adjudicate the minimal effective
   rejection set and add direct tests for the worksheet array-formula and
   chart cell-reference forms. Recognized URL prefixes are also auto-dispatched
   by `write()`, but as hyperlinks rather than formulas; they do not present
   the same demonstrated hard-failure class and need not block this minimal
   change.

3. **The remaining placement and compatibility claims hold, with one wording
   qualification.** Every production section hydration found goes through
   `_hydrate`: `load()`/`load_section()`, ordinary and batch CLI execution,
   sweep EV preflight, verify targets that have a baseline, and recursive
   `MODEL|Section` validation. `_load_unvalidated_reference()` disables nested
   reference validation only; it still calls `load_section()`, and its
   constituent `ModelError` is re-raised unchanged by `_hydrate`. The only
   production `Model(...)` construction is inside `_hydrate`; other direct
   constructors are test fixtures. `raw_verify_values()` intentionally reads
   metadata without hydration, so `--verify` can skip a no-baseline bad section
   without validating its name; dry-run and target resolution likewise do not
   load a model. That is consistent with a load-time gate, but docs and
   acceptance wording should not imply validation at resolution or raw-metadata
   scan time.

4. **Existing catalogs and special sections do not create a migration
   blocker.** A section-name sweep over 38 engine and sibling-lab INI files
   found zero leading-`=` or surrounding-whitespace names, and also zero
   `{=...}` or chart-cell-reference-shaped names. ConfigParser excludes
   `[DEFAULT]` from `sections()`, while `defaults.ini`, `backfills.ini`, and
   `riskfree.ini` are excluded from model indexing; the legitimate
   `[BACKFILLS]` and `[RISK_FREE]` registry sections therefore do not reach
   normal model hydration. ASSET sections named for their ticker remain valid
   under the proposed concept.

5. **The whitespace tests need their load route pinned.** `resolve()` strips a
   bare target and strips the section half of `file.ini:SECTION`, so a section
   whose stored name has surrounding whitespace cannot be selected through
   either spelling and will fail resolution before `_hydrate`. File expansion
   and `--all` preserve the parser-returned section name and do reach
   `load_section()`/`_hydrate`. Cases 2-4 should exercise an expanded target (or
   explicitly call `load_section()` with the exact stored name), and at least
   one should pin the claimed batch-expansion path rather than accidentally
   assert a not-found error. The normal pass-through case is otherwise sound.

NO-GO (close the post-hydration name-override bypass and the omitted
xlsxwriter formula-dispatch forms before implementation)

## Spec-review request #2 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/280-mod-model-name-constraints/spec.md (on branch
mod/model-name-constraints, revised at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. Both blockers were
  accepted and owner-adjudicated: (a) `name` becomes a non-overridable
  identity field via `_partition_overrides` (explicit ValueError, the
  open_run/warmup_days pattern) rather than post-override validation; (b) the
  constraint set is restated as the formula-dispatch principle with four
  rules - whitespace, leading `=`, `{=...}` wrap, and the chart
  cell-reference regex mirrored verbatim from xlsxwriter 3.2.9.
- Findings 3-5 were folded as refinements: Design item 3 now states the
  deliberate non-coverage (resolution, dry-run, raw_verify_values) and bans
  wording implying otherwise; the whitespace tests are pinned to
  load_section() with the exact stored name plus one file-expansion case
  (test cases 4-6); the constituent and override paths have dedicated cases
  (7-8).
- Check the folded spec for internal consistency (Design vs Implementation vs
  Tests vs Files) and that the four-rule set plus the override guard now
  close every path review #1 identified, with no new gap introduced.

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

## Spec review #2 (Codex, 2026-08-30)

Findings:

1. **Blocking - the promised swept-`name` path does not reach
   `_partition_overrides`.** `_parse_sweep_arg()` supports string brace sets
   only for fields in `_SCALAR_ENUM_FIELDS`; `name` is not one of them. A
   natural attempt such as `--sweep "name={=GEM,GEM}"` falls through to
   `_parse_numeric_sweep()` and raises `ValueError: invalid literal for int()`
   while parsing `=GEM`, before a `RunSpec`, model load, or
   `_partition_overrides()` exists. Only an unnatural numeric form such as
   `name=[1-2]` gets far enough for the new partition guard, and it produces
   list-valued overrides rather than model-name strings. Therefore Design item
   4, Scope, Implementation item 3, and test case 8 are not internally
   consistent about `--sweep` receiving the explicit identity error from
   `_partition_overrides`. Owner-adjudicate one of two contracts: retain the
   existing parser-level rejection for string `name` sweeps and narrow case 8
   and the wording to partition/direct-`RunSpec` coverage, or add a CLI parser
   change and CLI sweep tests that deliberately emit the identity error (and
   add `src/tassall/presentation/cli.py` plus its tests to the file scope).
   The fixed `--set name==GEM` route does parse `=GEM` and will reach the
   proposed partition guard as designed.

2. **Non-blocking acceptance gap - the pass-through inventory does not pin the
   deliberately narrow compound rules.** Case 9 covers only `[GEM]`. No engine,
   lab, or Model Store test section found contains `!`, and the cited
   `MJS-Sixth-Sense-Best` example contains hyphens, not an embedded `!`.
   Consequently all listed tests would also pass with an over-broad
   implementation that rejects every `!`, or every name starting with `{=`,
   contrary to the owner-approved exact xlsxwriter-dispatch principle. Add
   near-miss pass-through cases such as `[GEM!note]` (or `[GEM!a1]`, preserving
   xlsxwriter's case-sensitive regex) and `[{=GEM} suffix]` (starts with `{=`
   but is not `{=...}`-wrapped). These directly pin the `and` conditions and
   prevent an accidental broader blacklist.

3. **The review #1 formula-dispatch blocker otherwise folded cleanly.** The
   proposed leading-`=`, `{=...}` wrapper, and
   `^=?[^!]+!\$?[A-Z]+\$?\d+` checks exactly match the relevant worksheet and
   chart branches in the pinned xlsxwriter 3.2.9 source. The ordering makes
   whitespace and leading `=` deterministically win for overlapping names,
   the compiled pattern is deliberately case-sensitive and not end-anchored,
   and the four messages accurately describe the surface that dispatches each
   form. URL-shaped names remain a distinct hyperlink behavior and are
   consistently deferred.

4. **The load-path and test-route refinements are sound.** `_hydrate` remains
   the first model-building seam for ordinary/batch loads, EV preflight,
   baselined verification, and recursive constituents; constituent
   `ModelError` is re-raised unchanged. Resolution, dry-run, and
   `raw_verify_values()` are now accurately identified as non-hydrating and
   outside the gate. Exact-name `load_section()` can exercise leading,
   trailing, and whitespace-only sections, while filename expansion preserves
   the parser-returned trailing-space name and reaches that same guard. The
   constituent case reaches `_load_unvalidated_reference()` and then
   `load_section()` as claimed. The Model Store, Orchestrator, documentation,
   and complexity boundaries introduce no further conflict, subject to the
   file-scope decision in finding 1.

NO-GO (resolve the string `--sweep name` contract and its test/file scope
before implementation)

## Spec-review request #3 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/280-mod-model-name-constraints/spec.md (on branch
mod/model-name-constraints, revised at draft v3).
Scrutinize especially:
- This is a re-review to confirm review #2 folded cleanly. Finding 1 was
  owner-adjudicated to the first contract: the pre-existing parser-level
  rejection of string `name` sweeps is retained unchanged (no cli.py change),
  and Scope, Design item 4, and test case 8 are narrowed to the
  `--set`/partition route, with the sweep behavior documented as deliberate
  out-of-scope. Finding 2 was accepted: new pass-through case 10 adds the
  near-miss names ([GEM!note], [GEM!a1], [{=GEM} suffix]) pinning the exact
  dispatch conditions against an over-broad blacklist.
- Check the narrowed override wording is now internally consistent everywhere
  (Goal, Scope, Design, Implementation, Tests, Files) and makes no claim that
  a swept `name` reaches `_partition_overrides`.
- Confirm no other spec text still overstates coverage or acceptance.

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

## Spec review #3 (Codex, 2026-08-30)

Findings:

1. **No blocking findings.** The review #2 sweep-contract blocker is resolved
   consistently across Goal, Scope, Design, Implementation, and Tests. A fixed
   `--set name==GEM` is parsed as the string `=GEM`, reaches
   `_partition_overrides()`, and will receive the specified identity
   `ValueError`. A string-valued `--sweep name={...}` is now explicitly and
   repeatedly identified as retaining its pre-existing parser-level rejection;
   the spec no longer claims that path reaches `_partition_overrides()` or
   requires a CLI sweep test or `cli.py` change. The partition guard still
   provides defense in depth for any programmatic override dict containing
   `name`.

2. **The exact constraint boundary and acceptance coverage are complete.** The
   whitespace, leading-`=`, `{=...}` wrapper, and chart-cell-reference checks
   still mirror the relevant pinned xlsxwriter 3.2.9 dispatch branches. Cases
   1-7 exercise each failure and the recursive constituent route; cases 9-10
   now prove both ordinary loading and the important near misses
   (`GEM!note`, lowercase `GEM!a1`, and a `{=` prefix without a closing wrapper).
   This prevents implementation from broadening the owner-approved rules to an
   arbitrary `!` or `{=` blacklist.

3. **The placement, non-coverage, docs, and guardrails remain sound.** All
   production model construction still enters through `_hydrate`, while
   resolution, dry-run, and raw verify metadata scans are accurately excluded.
   Exact `load_section()` and filename expansion cover whitespace names through
   reachable paths, and recursive constituent errors remain unwrapped. The
   Model Store owns the load-time rule; the Orchestrator change is confined to
   its existing override partition; no contract, layer, complexity, catalog,
   or special-section conflict remains.

4. **Non-blocking editorial cleanup:** the Files inventory says
   `tests/model_store/test_model_store.py` covers cases `1-7, 9`, omitting the
   newly added case 10, although the Tests section unambiguously places all
   model-name load cases in that file. It also describes the Orchestrator test
   location as covering "partition / sweep overrides" after the sweep case was
   removed. Update that inventory to `1-7, 9-10` and "partition overrides"
   during implementation or close-out; neither typo makes the implementation
   ambiguous.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-30)

Repo access assumed. The spec at issues/280-mod-model-name-constraints/spec.md
is the source of truth.
Single commit, no tiers. Emphasis: mirror the xlsxwriter dispatch conditions
exactly as specced (Design item 1) - the near-miss pass-through cases (test
case 10) exist to reject any broader blacklist. Review #3's editorial finding
(Files inventory) is already folded at GO v4; nothing else from the review
rounds remains open.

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
- Work on the existing branch mod/model-name-constraints (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-30)

Implemented GO v4 on `mod/model-name-constraints`:

- Added the Model Store load-time name gate as the first `_hydrate()` action.
  It rejects surrounding whitespace, leading `=`, exact `{=...}` wrappers,
  and the case-sensitive, non-end-anchored chart cell-reference pattern that
  mirrors xlsxwriter 3.2.9.
- Made `Model.name` a non-overridable identity field in the Orchestrator's
  existing override partition, with the specified `ValueError` directing
  authors to rename the INI section.
- Added focused coverage for all four rejection rules, exact whitespace load
  paths including filename expansion, recursive constituent propagation, the
  override guard, ordinary names, and the three formula-dispatch near misses.
- Documented the load-time rules and resolution/raw-metadata non-coverage in
  the authoritative Model Store layer doc and model-authoring reference.

Verification:

- `python -m ruff format .` - passed (`4 files reformatted, 81 unchanged`).
- `python -m ruff check .` - passed.
- `python -m mypy src\` - passed (`46 source files`).
- Focused Model Store + Orchestrator tests - passed (`543 passed`).
- `python -m pytest tests\ -q` - passed (`2330 passed, 1 skipped`).
- `python -m xenon --max-absolute B --max-modules B --max-average A src\` -
  passed.
- `python -m pip_audit -r requirements.txt --desc` - passed (`No known
  vulnerabilities found`).
- Real runtime: `.venv\Scripts\tassall.exe TDM` - passed and produced the
  expected one-model Run Summary through 2026-08-30.
- `git diff --check` - passed.

No push, PR, merge, or main-branch change was performed.
