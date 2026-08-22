# Hand-off log - #220 warmup_days unit-aware warmup span

## Spec-review request #1 (Claude, 2026-08-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/220-fix-warmup-days-unit-aware/spec.md (on branch
fix/warmup-days-unit-aware, its first commit).
Scrutinize especially:
- The `contracts.py` field rename `warmup_periods` -> `warmup_days`. This is a
  single-file-dataclass hard-rule area. Audit that EVERY reader is caught: cache
  key (market_data.py:87), `_warmup_start`, both Model Store derivation branches
  and the LBP-override recompute path (orchestrator.py:1310), the override guard
  (orchestrator.py:1155), and all test fixtures. Any missed reader is a bug.
- The generous calendar-day conversions (`M -> (length+1)*31`,
  `D -> ceil((length+1)*7/5)+7`). Confirm the claim that over-fetching leading
  history is results-neutral (indicator first-valid depends on data availability
  + lookback; Simulation truncates to start_date), and that the `ME`/`M` case
  keeps its exact effective start (403 days >= today's 13-month reach). Flag any
  path where extra leading history could leak into a live-window value or a
  metric.
- Making `warmup_days` non-overridable. Today `warmup_periods` was accepted as a
  standalone `--set` override; verify the spec's plan to reject `warmup_days`
  lands where flat override keys are actually validated, and that removing the
  conflict guard cannot leave a hole.
- Interaction with the fix-178 leading-gap warning: confirm the new sizing does
  not mask a genuine too-short-data shortfall.
- Whether this fix legitimately closes the DECISIONS.md:1467 "Known limitation
  (deferred)" note (per-universe warmup under-computation), or whether that note
  is about something the spec does not actually cover.
- The daily-unit under-fetch correction: is it truly in scope / desirable here,
  or scope creep that should be split? Check which existing daily-model tests
  assert exact windows and would need updating.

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

## Spec review #1 (Codex, 2026-08-22)

Findings:

- **Blocking — the proposed `D` conversion is not actually generous and can
  preserve the under-fetch defect it claims to fix.** There is no configured
  upper bound on `lbp_lengths`. For the spec's own `200 D` example,
  `ceil(201 * 7 / 5) + 7` is 289 calendar days. Across ordinary
  US-federal-business-day calendars, some such windows contain only 194 prior
  observations, six fewer than the 200 required by `pct_change(200)`; the same
  formula is already short at 100 days and its fixed seven-day cushion falls
  farther behind as the lookback grows. This is relevant to supported daily
  sources, not a theoretical unknown calendar. Replace the formula with a
  genuinely conservative scaling that accounts for holidays proportionally
  (or a simpler deliberately large bound), and add a long-`D` test that proves
  the first live score is populated on a holiday-bearing daily index rather
  than merely asserting the derivation formula.
- **Blocking — the effective-start parity acceptance criterion is impossible as
  written.** `BacktestResult.effective_start` is the first live period label.
  For `start_date=1998-01-01`, an ME model normally starts at `1998-01-31`, while
  a W-FRI model starts at `1998-01-02`; different cadence grids cannot have the
  same first live date. `_window_shortfalls()` intentionally compares ME by
  calendar month and W-* by ISO week. Rewrite this test as requested-window
  parity: each cadence has its expected first period, both have
  `start_shortfall is False`, the summary shows the same undecorated requested
  start date, and the weekly run has no leading-gap warning attributable to
  insufficient warmup.
- **Blocking — the “results-neutral” claim is too broad and contradicts the
  fixes in scope.** Once a fetch already contains enough observations, fetching
  still earlier rows is neutral: LBP uses fixed-period `pct_change`, and
  Simulation is the sole truncation point at `start_date`. But correcting an
  actually under-fetched weekly-monthly or daily-unit model makes previously
  missing first-live scores available, can change selection/effective-window
  behavior, and can therefore change returns. That is the desirable bugfix, not
  neutrality. Narrow the rationale to *surplus history beyond the required
  lookback* being neutral, and explicitly allow corrected under-fetched runs to
  change. The daily-unit correction belongs in this fix because leaving it out
  would make `warmup_days` knowingly non-unit-aware; it does not need a separate
  issue, but it needs the corrected formula and behavioral regression above.
- **Blocking ambiguity — define the unsupported-unit branch in
  `_derive_warmup_days`.** Model Store currently checks list arity and weight
  sum but does not reject an unknown `lbp_units` value; Indicator raises later.
  A new Model Store `M`/`D` branch must say whether an unknown unit raises
  `ModelError` during hydration/override recomputation (recommended, with a
  test) rather than silently treating it as `D` or failing accidentally. “New
  units are out of scope” does not define current failure behavior.
- The production reader audit is otherwise complete. The exact source
  references are the Model field, Market Data cache key and `_warmup_start`,
  Model Store's ASSET/PORTFOLIO zero branches, TAA derivation and hydration
  assignment, plus Orchestrator's conflict guard and LBP recomputation. The
  named test areas cover every fixture file containing `warmup_periods`.
- The override rejection belongs in `_partition_overrides()`'s
  `derived_fields`, not only `_validate_override_conflicts()`. Because that
  function's current error is hard-coded specifically for `open_run`, the
  implementation must provide a `warmup_days`-specific clear error as the spec
  requires. Removing the old conflict branch is then safe: every direct
  `warmup_days` override is rejected before flat replacement, whether or not an
  LBP override accompanies it.
- The fix-178 leading-gap surface is not masked structurally. Simulation derives
  TAA warnings from live-period indicator-score availability after the
  `start_date` boundary; a ticker whose genuine history remains too short still
  has leading NaN scores and produces the same shortfall. Keep the existing
  leading-shortfall tests green; an integration assertion with genuinely late
  data would strengthen the new no-warning regression but is not a separate
  blocker.
- The DECISIONS.md statement at line 1467 is already stale relative to current
  code: `_derive_warmup()` already takes lengths from default, possession,
  offensive, and defensive configs. Issue 220 newly fixes lost *units* and
  mixed-unit comparison; it does not newly add per-universe traversal. A
  superseding addendum is still appropriate, but it should record that factual
  sequence instead of claiming this change alone closes both gaps.
- The `M` conversion is conservatively sound for the current algorithms:
  `(length + 1) * 31` reaches at least the required monthly observations and is
  ample for the intentional `length * 21` sub-monthly daily-source path. Market
  Data's one-month floor, cache-key rename, Simulation truncation ownership, and
  removal of the trading-frequency fallback warning are otherwise coherent.

NO-GO (revise the daily conversion/sufficiency test, cadence-parity criterion,
results-neutrality claim, and unsupported-unit behavior)

## Spec-review request #2 (Claude, 2026-08-22)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/220-fix-warmup-days-unit-aware/spec.md (on branch
fix/warmup-days-unit-aware). This is a RE-REVIEW to confirm review #1's four
blocking findings folded cleanly. What changed since review #1:
- Daily-term reach is now `(length + 1) * 2` calendar days (a deliberately large
  fixed factor), replacing `ceil((length+1)*7/5)+7`. Confirm this is genuinely
  sufficient at all lengths on real holiday-bearing daily indices.
- Added a long-`D` behavioral sufficiency test (first live score populated on a
  holiday-bearing index), not just a formula assertion.
- The "results-neutral" rationale is narrowed to surplus history beyond the
  required lookback; corrected under-fetched (weekly-monthly and daily-unit) runs
  are explicitly allowed to change results as the intended bugfix.
- Cadence "parity" test is rewritten as requested-window parity (each cadence
  keeps its own first bar - ME month-end, W-* first weekly bar - with
  `start_shortfall is False`, undecorated requested start, no warmup-attributable
  weekly warning).
- Unknown `lbp_units` token now raises `ModelError` in `_derive_warmup_days` at
  hydration and override-recompute, with a test.
- Override rejection moved to `_partition_overrides()`'s `derived_fields` with a
  `warmup_days`-specific error (the existing derived-field error is open_run-
  specific); the redundant `_validate_override_conflicts` branch is dropped.
- DECISIONS addendum reworded to record that per-universe traversal already
  existed and this change fixes lost units + mixed-unit comparison only.

Scrutinize especially whether each of the above lands correctly against the
current code, and whether the `* 2` daily factor plus the one-month fetch floor
is airtight for small and large lookbacks alike.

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
