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
