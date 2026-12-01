# Hand-off log - #335 one-period-loss eligibility screen

## Spec-review request #1 (Claude, 2026-12-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/335-feat-period-loss-screen/spec.md (on branch
feat/period-loss-screen, its first commit).
Scrutinize especially:
- D4's central claim: that calling `compute_lbp` with a synthetic
  `LbpConfig(lengths=[1], units=[<unit>], weights=[100], weighting="PERF")`
  yields a correct one-period total return in EVERY supported cell of the
  frequency matrix (source ME or D; trading ME, W-MON..W-FRI, D, B), with an
  index identical to the offensive `lbp_score` frame. Check the D/B-trading
  resample path, the weekly-unit calendar requirement, the open-run terminal
  row, and whether `_resolve_ticker_scope` / `_select_scores` do anything in
  PERF mode that makes the result differ from a plain one-period return.
  Also confirm no existing reader of `IndicatorData.by_universe["offensive"]`
  breaks or changes output when a second indicator column per ticker exists.
- D5's single-ranking-pass rule: that ranking once at width
  `max(num_assets, K)` and slicing reproduces today's `next_asset_*` frame
  exactly (including `num_assets > K`, all-NaN rows, RANK weighting, and
  duplicate tickers in `offensive_tickers`), and that gap warnings are not
  duplicated.
- D6's per-row rule and invariants I1-I4, especially for `num_assets > 1`:
  the `screened_out` / `failed_held` definitions, the claim that a
  substitution is exactly "possession offensive AND `screened_out`
  non-empty", and the claim that the screen can never interact with the #199
  empty-offensive fallback. Look for a counterexample.
- D6/D8's "no downstream code change" claim: is there ANY consumer in
  Allocation, Simulation, Analytics or Presentation that compares Decision
  output with Signal output, re-ranks scores to infer the pick, or otherwise
  assumes `universe_assets["offensive"]` equals the Signal layer's pick
  (winner highlights, `SignalScoreRow.is_selected`, the partial-terminal
  `awaiting` logic from #291, Trades episodes, hub Ticker columns)? A missed
  consumer would crash or mislabel on a screened model.
- D2/D3's seam: is `finalize_period_loss_threshold` reached on EVERY path
  that can produce a runnable Model (INI load, `load_section` for `MODEL|`
  constituents, universe-file models, `--set`, `--sweep` scalar projection,
  batch workers)? Does returning a model with a floored `warmup_days` from
  `_validate_model_overrides` conflict with anything that treats
  `warmup_days` as derived-only (`--verify`, the LBP-override recompute at
  orchestrator.py:1791, the non-overridable guard)?
- D1's "no CLI change needed" claim for `--set` and the integer sweep on an
  `int | None` flat field, and whether any exhaustive Model-field
  enumeration (batch summary columns or variant labels, verify baseline,
  memo or cache keys such as `ConstituentResultKey`) must learn the new
  field for sweep variants to be distinguishable and correct.
- The parity acceptance criterion: with the threshold unset, is cell-identical
  output on both workbooks actually achievable given the changes to
  `_build_multiindex_df`, `_build_final_assets` and `_finish_hydration`? Do
  any existing tests pin dataclass field lists or debug sheet names in a way
  the spec's Tests section misses?
- The INFO level chosen for the aggregated substitution log line, and the
  Docs list (including creating the new `docs/decisions/2026-12.md` shard) -
  anything missing or wrong.
- Scope discipline: the spec un-defers exactly one slice of the deferred
  Decision override logic on the owner's instruction. Flag anything that
  drifts into another deferred item or into #336's workbook surfacing.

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
