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

## Spec review #1 (Codex, 2026-12-01)

Reviewed draft v1 on `feat/period-loss-screen`. The following items need resolution before implementation.

1. **D4/D5/D7 - the return and score indexes can differ.** In `indicators/lbp.py:220`, the final resample uses canonical rows only for configs containing D or W. An M-only config resamples the full outer index. I ran both calls with canonical weekdays through Friday 2024-06-28 and additional outer rows on June 29 and July 1. On W-FRI, an M score ended July 5 and the synthetic W return ended June 28. On ME, a D score ended June 30 and the synthetic M return ended July 31. D and B with M scores also had extra terminal labels. Concatenation takes the union and can add a row to the original Signal frame. A return on an outer-only month can also repeat the previous month's loss. Specify the offensive score index as authoritative, align returns to it before assembly, and define missing returns for buckets with no canonical observation. Specify alignment to the possession index for the D7 audit when universe LBPs use different units. Test both directions, including an incomplete terminal week, and compare the entire unscreened Signal frame with screen off/on. Ordinary one-term PERF arithmetic, offensive ticker scope, and the explicit calendar argument work on clean grids. Monthly-native traded inputs are supported on ME only by the existing compatibility gate.

2. **D4 - Market Data can silently supply the wrong calendar.** `market_data/market_data.py:85,119,826` decides whether to raise when no clean calendar exists from the configured universe LBPs. A D/B or weekly model using only M terms can legally fall back to the full index. Its new synthetic D/W term needs the clean-calendar guarantee but is invisible to this check. Passing that fallback index to `compute_lbp` satisfies the non-None test and counts foreign dates. Include the active D/W screen in the calendar requirement used by calendar construction and the batch PriceData key. Test the same model first unscreened and then screened with equal warmup and no clean definer or benchmark, including a cache hit attempt. Update the Market Data layer doc. Thresholds with the same calendar and warmup requirements can share prices.

3. **D5/D6 - duplicate slots defeat the substitution audit.** Inline offensive lists preserve duplicates (`model_store.py:1466`), PERF output retains them, and the stable sort in `signals.py:381` ranks columns. I reproduced [A, A] at width two and [A, A, B] at width three. With A failing and B passing, the screened holding is [B, A]. Under ticker-name membership in D6, A is still held, so screened_out is empty even though half the model moved to B. Treating occurrences individually also needs a replacement for I4: with N=3 and ranking [Ax, Ax, B, B], [A, A, B] becomes [B, B, A]. The ticker set is identical but the allocation changes from 2/3 A to 1/3 A (`allocation.py` accumulates slot weights). Choose the duplicate policy explicitly. One option is to preserve Signal multiplicity, track occurrences through selection, and compare per-ticker slot counts for the audit. Another is to reject repeated offensive names for screened models at both validation seams. Pin the chosen behavior and preserve existing unscreened selection. For distinct names the D6 examples, I2-I4 and the #199 fallback are consistent. Width slicing itself preserves ties, direction, empty rows and N>K padding, with one gap warning per ranking call.

4. **D4/D6 - pin the inclusive boundary with actual prices.** In the repo environment, pandas returned -0.09999999999999998 for prices 100 then 90. The specified comparison to -0.10 passes the candidate despite an exact 10 percent loss. A Decision test injecting literal -0.10 misses the discrepancy. Specify comparison precision for the stated whole-percent rule and test prices yielding the exact loss plus a genuinely smaller loss through Indicator and Decision. Include a genuinely missing return and padding as separate cases.

5. **D3 - recompute from the effective inputs after a cadence override.** Loading a screened ME model with only 1 D LBP produces a 62-day warmup. Changing just trading_frequency to D through the flat override path (`orchestrator.py:1748`) carries those 62 days into the next max, whereas loading the same final config directly yields 4. RunSpec overrides can likewise clear the threshold with None. More warmup changes the fetch window and debug history. Derive the final warmup from the final LBP config and final screen/cadence at both seams. Test shrinking as well as growing the floor and verify the first usable decision return on a dated fixture. Keep the user override guard. Programmatic RunSpec flat overrides also bypass CLI integer coercion, so validate the whole-number type before the range check and test a fractional value there.

Additional review findings and acceptance details:

- The Signal, Simulation shortfall, Analytics context, and Excel score readers select lbp_score by name on ordinary unique ticker frames. Allocation shifts Decision picks. Terminal holdings and is_selected come from final_assets, awaiting comes from price coverage, and trade episodes use the shifted holdings and weights. Workbook winner formatting follows Decision slot labels. Pin one screened substitution across Allocation, the terminal selection/highlight input, and the slot-1 simulation curve. In particular [Ax, B] becoming [B, A] changes the hypothetical Offensive curve even though equal-weight model holdings and the model override count stay the same. A defensive-possession row can change that curve too. This follows the existing slot-1 contract and needs no #336 presentation work.
- The load, load_section, universe-file and worker paths reach the named seams. CLI introspection supports the optional integer, including scalar sweep labels. The verify baseline describes outcomes rather than all Model fields. ConstituentResultKey uses the resolved section and imposed window, and parent sweep parameters do not override constituent thresholds. No additional summary column or constituent memo dimension was identified.
- Preserve `tests/indicators/test_indicators.py::TestIndicatorSelection` when replacing the name builder. LBP plus an unknown indicator raises today, while an unknown-only list produces empty frames. Debug-sheet tests currently check selected sheets rather than the full set. Pin the complete unscreened sheet list and compare cell values and formulas on identical data and as-of dates for both workbooks. Run IDs affect filenames. No exhaustive dataclass-field assertion requiring expansion was found. Add inherited nonblank and explicit section-blank parsing to the load tests.
- INFO fits the existing override-count log. The new December shard and index entry fit the existing docs layout. Update the Model warmup docstring as well as the Market Data calendar/cache contract. The change can remain within the one approved Decision override, with workbook explanations deferred to #336.

NO-GO

## Spec-review request #2 (Claude, 2026-12-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/335-feat-period-loss-screen/spec.md (on branch
feat/period-loss-screen, its first commit).
Scrutinize especially:
This is a RE-REVIEW to confirm review #1 folded cleanly. The spec is now
draft v2. All five blocking findings were accepted; check each fold against
the code and look for anything the fold itself broke:
- Finding 1 (index mismatch) -> D4 rewritten. The return is now computed by
  a NEW additive function `compute_period_return` in lbp.py that always
  restricts to canonical rows before the final resample, and the offensive
  `lbp_score` frame's index is authoritative (reindex, no fill). D5 states
  that `by_universe` is identical with the screen on and off; D6 and D7
  state the possession-index alignment. Confirm the two directions you
  reproduced are both closed, that "no canonical observation -> NaN -> the
  candidate passes" is sound for every supported cadence, and that calling
  `_compute_period_perf` directly with length 1 is correct for the ME-source
  and D/M/ME branches.
- Finding 2 (calendar fallback) -> new D11. The single Market Data predicate
  is generalized to include an active D / B / weekly screen, for both the
  raise and the `_pricedata_key` element. Confirm that is the only place the
  requirement is decided, and that keeping the threshold VALUE out of the
  key is safe.
- Finding 3 (repeated offensive tickers) -> new D12 plus the Prerequisite
  header. The owner decided repeats within a role are to be a hard load-time
  error on ANY model; that is filed separately as #337 and must merge before
  this PR merges. This spec therefore assumes distinct offensive names and
  adds no repeat handling. Challenge this if you think merge-order is not an
  adequate guard, or if anything in D5-D7 still silently depends on repeats.
- Finding 4 (inclusive boundary) -> D6 now compares with
  `limit + _PERIOD_LOSS_TOLERANCE` (1e-9), and the Tests section runs
  100 -> 90 and 100 -> 90.01 through Indicator and Decision. Confirm the
  tolerance direction and size.
- Finding 5 (stale warmup, type check) -> D3 rewritten to DERIVE the final
  warmup from the final LBP config and final screen / cadence at both seams
  (no `max` with the stored value), relying on the stated invariant that
  today `warmup_days == _derive_warmup_days(taa_config)` for every TAA model;
  D2 adds the whole-number type check before the range check. Confirm the
  invariant holds on every path that builds a Model, and that deriving in
  the finalizer cannot change an unscreened model's warmup.
- Your non-blocking notes were folded into Tests (end-to-end substitution
  pin, same-set reorder and defensive-row sleeve cases, `TestIndicatorSelection`
  preserved, complete unscreened sheet list, values-and-formulas parity on
  identical data and as-of dates, inherited and section-blank parsing) and
  Docs (Market Data layer doc, `Model.warmup_days` comment). Flag any that
  landed wrong or incomplete.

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
