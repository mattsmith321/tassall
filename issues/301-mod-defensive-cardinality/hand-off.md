# Hand-off log - #301 defensive selection cardinality

## Spec-review request #1 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/301-mod-defensive-cardinality/spec.md (on branch
mod/defensive-cardinality, its first commit).
Scrutinize especially:
- D4's claim that `_build_final_assets` needs only per-mask `.loc`
  assignments into leading columns: the current vectorized assignment
  (decisions.py:316/319) writes whole rows via `.to_numpy()`; check for
  dtype/shape traps when the source frame is narrower than the output and
  whether the None pre-fill actually survives partial-row assignment.
- D2's override-path validation seam: is `_validate_model_overrides`
  (orchestrator.py:1334) reached on EVERY path that can alter these two
  fields (--set, --sweep scalar projection per #300, batch/sweep workers),
  and is the hydration-side call placed where PORTFOLIO/ASSET models (which
  have no defensive universe but do carry the fields) still validate
  consistently? This seam is a spec-time extension of the agreed decision -
  challenge it if wrong or redundant.
- D7's assertion that both `_role_signal_col_names` call sites
  (excel.py:1258, 3215) have `universe` in scope and that no OTHER
  excel.py surface assumes symmetric `num_assets` width (hub tables,
  allocation summary, CF formulas from #279) - a missed consumer crashes or
  mislabels at TD != T.
- D6's gate switch: any other `num_assets == 1` semantics lurking outside
  analytics.py:344/377 (grep for `num_assets` consumers) that this spec
  fails to reclassify as offensive-width vs one-asset-at-a-time.
- The Tests section's byte/field-identical TDM acceptance claim: confirm no
  shelf config or fixture hydrates differently once `num_assets >= 1`
  validation lands (any 0-valued fixture would now fail).

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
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

- **Blocking - the TDM parity acceptance criterion contradicts D7.** D7
  deliberately adds a `Num Defensive Assets` row to the Parameters sheet, so a
  `tassall TDM --excel-results` workbook cannot be field-identical (and the
  Implementation section's stronger "byte-identical expectation" cannot hold)
  against `main`. Revise the criterion to name the computational fields/sheets
  that must remain identical and explicitly exempt the new Parameters row, or
  specify a different exact comparator. As written, a correct implementation
  necessarily fails one stated acceptance criterion.
- **Under-scoped authoritative documentation.** `docs/layers/allocation.md`
  currently describes both `final_assets` and both `universe_assets` frames with
  a single `..N` width. After this change, `final_assets` is
  `max_asset_slots` wide while the offensive and defensive frames have distinct
  widths. D1 already recognizes the same stale contract wording, and the root
  workflow says layer docs are authoritative. Add `docs/layers/allocation.md`
  to the Docs/Files scope even though Allocation production code remains
  unchanged.
- **D4 confirmed.** Assigning each sleeve's `.to_numpy()` result through
  `result.loc[mask, output_cols[:sleeve_width]]` has matching two-dimensional
  shape. The object-typed `None` prefill in columns outside that slice survives;
  there is no dtype or broadcasting trap in the proposed pattern.
- **D2 confirmed.** Hydration reaches `_parse_core` for ASSET, PORTFOLIO, XDM,
  and BAA before strategy-specific construction. Every post-hydration flat
  override route goes through `_apply_overrides`, whose three return branches
  all call `_validate_model_overrides`; serial batches, sweeps, and spawned
  workers all converge on `_run_one_spec` and that same function. The re-check
  is therefore the correct seam and is not redundant with hydration because
  `dataclasses.replace` occurs afterward. No committed config or test fixture
  sets `num_assets` to zero or a negative value. The claim that *all shelf
  configs* use `num_assets=1` is imprecise because `configs/portfolios.ini`
  contains values from 2 through 11, although those PORTFOLIO models bypass the
  TAA signal/decision path and do not undermine behavioral parity; narrow the
  wording to shipped TAA configs.
- **D6/D7 consumer audit confirmed.** The only production predicates using
  `num_assets == 1` semantics are the two Analytics gates named in D6. Excel has
  exactly the two `_role_signal_col_names` callers named in D7, and both have a
  `Universe` value in scope. Other Excel asset consumers intentionally read only
  slot 1 and are the already-deferred #298/#299 surfaces; none indexes a
  symmetric `num_assets`-wide frame or introduces an additional TD-vs-T crash.
  The role-sheet conditional-format formulas derive their width from the helper
  result, so the proposed per-universe helper also keeps those ranges correct.

NO-GO (resolve the impossible parity criterion and add the Allocation layer doc to scope)

## Spec-review request #2 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/301-mod-defensive-cardinality/spec.md (on branch
mod/defensive-cardinality, now at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. All three
  findings were accepted and folded: (1) the TDM parity acceptance
  criterion is now computational-content parity with the new
  "Num Defensive Assets" Parameters row explicitly exempted, and the
  Implementation section's byte-identical wording was replaced to match;
  (2) docs/layers/allocation.md added to the Docs scope (contract wording
  only, no Allocation code change); (3) the shelf-config parity claim in
  Goal narrowed to shipped TAA configs, with the portfolios.ini 2-11
  values called out as bypassing the TAA path.
- Check the revised parity criterion is now actually satisfiable by a
  correct implementation and still strong enough to catch a real
  regression, and that no other stale byte/field-identical phrasing
  survives elsewhere in the spec.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-09-06)

- Review #1 is folded cleanly. The parity requirement now distinguishes
  unchanged computational content from the deliberate new parameter row, so a
  correct implementation can satisfy it. Requiring every other sheet field to
  match remains strong enough to detect a default-cardinality regression in
  signals, decisions, allocations, or analytics.
- No stale promise of byte identity or unqualified field identity remains. The
  only remaining mention of byte identity explicitly says it is impossible by
  design, which correctly explains the comparison boundary.
- `docs/layers/allocation.md` is now explicitly in scope for the max-width and
  per-sleeve contract wording, while Allocation production code remains
  correctly unchanged. The shipped-config claim is also accurately narrowed to
  TAA models and separately accounts for the multi-asset PORTFOLIO configs.
- Non-blocking terminology cleanup: D7, the presentation test bullet, and the
  parity criterion call this the "Model tab Parameters section," but the code
  writes a separate `Parameters` worksheet whose subsection is `Decision
  Parameters` (`write_parameters_sheet` / `build_parameters_table`). The cited
  code and required row make the intent unambiguous, so this does not block
  implementation; spelling it as the "Parameters tab's Decision Parameters
  section" would make the acceptance wording exact.
- The prior D2, D4, D6, and D7 implementation findings remain resolved: the
  shared override validator is reached by all override execution routes, the
  narrowed object-frame assignments preserve trailing `None` slots, and no
  additional production cardinality or Excel-width consumer is omitted.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-06)

Repo access assumed. The spec at issues/301-mod-defensive-cardinality/spec.md
is the source of truth.
Suggested order follows the data flow (spec Implementation section): D1
contract -> D2 hydration/validation -> D3 signals -> D4 decisions -> D6
analytics -> D7 excel -> tests -> docs. Emphasis: the D4 merge assigns each
sleeve's frame into the LEADING output columns only (output_cols[:k] per
sleeve) so trailing None slots survive; the shared cardinality validator must
be called from BOTH hydration and orchestrator._validate_model_overrides; the
Excel role-tab width helper must feed both call sites (excel.py:1258, :3215)
so the conditional-format ranges follow it. The parity acceptance criterion
exempts ONLY the new "Num Defensive Assets" row on the Parameters tab's
Decision Parameters section - any other workbook diff vs main is a defect.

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
- Work on the existing branch mod/defensive-cardinality (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-06)

- Added `Model.num_defensive_assets` with default 1 and the derived
  `max_asset_slots` property. Model Store now parses the optional field with a
  clear field-specific integer error and validates both offensive and defensive
  cardinalities as at least 1. The same shared validator runs after every
  Orchestrator override path.
- Signal now selects offensive and defensive sleeves at their independent
  widths. Decision carries the distinct sleeve frames unchanged, checks each
  sleeve's own slots for membership fallback, and merges the active sleeve into
  the leading columns of a `max_asset_slots`-wide object frame while preserving
  trailing `None` slots.
- Analytics single-held-asset gates now use `max_asset_slots == 1`. Excel emits
  the new Parameters row and derives both role-signal table and sheet widths
  from the corresponding universe cardinality. Allocation and Simulation
  production code remain unchanged.
- Added regression coverage for hydration defaults/parsing/errors, invalid and
  valid overrides, scalar sweeps, both T>TD and TD>T signal/decision shapes,
  membership fallback, three-way defensive allocation, Analytics gates,
  Parameters output, and role-tab headers/conditional-format width plumbing.
- Updated the model configuration guide and the Model Store, Signal, Decision,
  Allocation, Analytics, and Presentation layer docs. Appended the #301
  architectural decision and index entry.
- Verification: `python -m pytest tests/ -q` passed with 2482 passed and 1
  skipped. `python -m ruff format --check .`, `python -m ruff check .`, strict
  `python -m mypy src/`, xenon (`--max-absolute B --max-modules B
  --max-average A src/`), and `python -m pip_audit -r requirements.txt --desc`
  all passed.
- Runtime: default `tassall TDM --excel-results` and
  `tassall TDM --set num_defensive_assets=2 --excel-results` both completed.
  The TD=2 Defensive Signals sheet contains `Asset Signal 1` and
  `Asset Signal 2`. A fresh detached-main run against the same config, cache,
  and date matched the default branch workbook on sheet order and every cell
  value after removing only the new `Num Defensive Assets = 1` Parameters row.
  The temporary comparison worktree was removed.

## Verification record (Claude, 2026-09-06)

Independent verification at /review-implementation, all clean:
- Full suite 2482 passed / 1 skipped; ruff format, ruff check, mypy src/,
  xenon (max-absolute B), pip-audit all green.
- Real CLI runs: TDM default and --set num_defensive_assets=2 (both
  --excel-results, end_date pinned 2026-08-31). TD=2 workbook: Defensive
  Signals shows "Asset Signal 1/2" while Offensive keeps the single
  "Asset Signal"; Parameters records Num Assets 1 / Num Defensive Assets 2.
- Parity: main-source run (PYTHONPATH to a main worktree's src, engine
  root cwd, SHARED cache) compared cell-by-cell via openpyxl -> every
  sheet identical except exactly the new "Num Defensive Assets = 1"
  Parameters row. A first worktree-cwd attempt showed 5th-decimal diffs;
  cause was fresh-cache Yahoo data vintage, not code (resolved on the
  shared cache).
- Source review faithful to spec GO v3 on all design points; specced
  tests present and load-bearing; docs incl. DECISIONS entry + index
  landed with the implementation.

Matt-run /code-review 2026-09-06: one cleanup-grade finding (layer-entry
debug logs printed only num_assets - the spec-D4 optional follow-along),
applied as 9fd3252 with both cardinalities logged and the two log
strings' pre-existing em-dashes converted to hyphens; affected checks and
78 decisions/allocation tests re-run green. All other candidates refuted
against the code.
