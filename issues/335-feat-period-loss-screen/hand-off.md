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

## Spec review #2 (Codex, 2026-12-01)

Reviewed draft v2 on `feat/period-loss-screen`. I exercised the proposed D4 operations in memory against the existing period-performance function and traced the load, override and cache paths.

1. **D4 can pass a 20% loser on supported monthly models.** The ME-source branch of `_compute_period_perf` takes pct_change on adjacent input rows. Monthly-native CSVs retain their supplied dates (`market_data/sources/csv_source.py`). A and B reporting on the 15th and month-end respectively both infer ME, but their joined calendar has two rows per month. With A at 100 in January and 80 in February, its filled February month-end price is still 80. D4 returned 0% for February. There is also a D-source case: with true month-end canonical observations of 100, 110, 88, 95 from January through April 2024 and daily reference rows, the D/M/ME BME path returned January missing, February +10%, March +10%, April missing. March 31 was a Sunday. The March close-to-close loss was 20%. The model-wide source resolver selects D for mixed frequencies and ME trading permits monthly traded inputs. For the new return, specify the close from the actual last canonical observation in each calendar month and compute the change between consecutive period closes. Keep legacy LBP scores intact. Limit the 1 M PERF equality assertion to a fixture where the two definitions coincide. Add both price fixtures with an independently calculated expected loss.

2. **D4 can also reapply an old loss after an empty weekly or monthly bucket.** Using canonical closes on January 5, 12, 22 and 26 of 100, 80, 95 and 100, the empty week ending January 19 correctly produced NaN. For January 26 the weekly helper produced NaN at the anchor because the preceding week had no close, but an earlier row in the current week still carried the January 12 loss. The final `resample(...).last()` skipped the missing anchor and returned -20%. I reproduced the monthly analogue as well. Preserve missing endpoints when taking the final observation or compute from one close per bucket without filling across empty buckets. Test both the empty bucket and the first bucket after it. D6 already specifies that a missing return passes.

3. **D3 conflicts with an existing regression test and a reachable override path.** `test_taa_scalar_only_preserves_warmup` in `tests/test_orchestrator.py:1735` explicitly expects a hand-built model's 37 days to survive a breadth-only override. D3 would derive 403. Even starting with a consistent model, a standalone programmatic `taa_config` replacement is permitted by `_partition_overrides` and bypasses the projected-LBP warmup recomputation. I reproduced a 12 M to 1 D direct replacement retaining 403 days today while the final config derives 4. Hydration and projected LBP overrides satisfy the stated invariant, but those two writers do not cover every change to its inputs. Specify the compatibility choice now. The narrow fix is to retain the existing unscreened-to-unscreened override behavior, derive when the final screen is active, and rederive from the final LBP inputs when clearing an active screen. The override seam knows the original model. Test a direct config replacement, a cadence change and clearing the threshold. The new type check and the existing derived-field override guard are compatible.

4. **D12 needs a behavioral prerequisite from #337.** I read the open issue. It explicitly leaves post-override validation and same-name/different-source identity undecided. A valid loaded model can acquire repeated offensive names from a ticker-list override, and ranking uses the resolved ticker name without source qualification. Merging a hydration-only check would still allow the first review's unaudited weight change. Require #337 to enforce distinct resolved offensive names on hydration and on final ticker-list overrides, including programmatic RunSpec, and verify that behavior on the integrated revision. Repeat handling can stay entirely in #337. With that guarantee, the single ranking pass, set-based audit and fallback invariants work as specified.

Other folds checked:

- Reindexing to the offensive score grid without fill closes both original terminal-index failures. On the June 28 fixture with outer June 29 and July 1 rows, W-FRI, D and B with M scores retain the extra score date and give it a missing return. On ME with D scores both revised computations already end June 30, so test (b) should assert the absence of July 31 without requiring an extra pre-alignment return row. The D6/D7 possession-index rules preserve the offensive sleeve's own grid. Scope D5's screen-on/off equality to identical input prices and history: D3 can intentionally fetch a longer history and change signal dates on a real run.
- D11 uses the same predicate at calendar construction and in the ordinary and composite price cache key. The threshold value can safely be omitted. Clarify the ME cache-key test: the calendar bit stays unchanged, but the full key must differ whenever D3 grows warmup, since warmup is already a key component. Check reuse across thresholds on a model that can fetch successfully, separately from the no-clean-calendar error fixture.
- D6's positive 1e-9 allowance catches 100 to 90 and leaves 100 to 90.01 eligible. It amounts to 0.0000001 percentage points. Apply that same comparator to the real-workbook acceptance check. The explicit integer/bool distinction, inherited and section-blank parsing, indicator-selection regressions, parity comparison, and slot-1 reference-sleeve cases are covered in v2. The end-to-end test should also assert the terminal replacement's `SignalScoreRow.is_selected`, the input to the workbook highlight. The Market Data doc and warmup wording are included. These corrections fit the existing layer boundaries and keep #336 separate.

NO-GO

## Spec-review request #3 (Claude, 2026-12-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/335-feat-period-loss-screen/spec.md (on branch
feat/period-loss-screen, its first commit).
Scrutinize especially:
This is a RE-REVIEW to confirm review #2 folded cleanly. The spec is now
draft v3. All four blocking findings were accepted. Check each fold against
the code and look for anything the fold itself broke:
- Findings 1 and 2 (wrong or re-applied returns) -> D4 is rewritten around
  its own definition and no longer reuses any LBP code. A period is a
  trading_frequency bucket with at least one canonical row; a period close
  is the ticker's last non-NaN price on a canonical row in it; the return is
  close[p] / close[p-1] - 1 over consecutive periods with no fill. It lives
  in a NEW module src/tassall/indicators/period_return.py; lbp.py is
  untouched again. The spec carries a six-line reference implementation,
  which was run against your three fixtures before this request: mixed-date
  monthly-native gives -20% for February; the Sunday month-end case gives
  +10%, -20%, 95/88 - 1; the calendar-empty week gives -20%, no label for
  the empty week, then +25%.
  ONE POINT DIFFERS FROM YOUR SUGGESTION AND NEEDS YOUR VERDICT: after a
  bucket with NO canonical row, the next period's return is measured from
  the previous real period's close (+25% in your fixture), not NaN. The
  reason is daily trading, where every weekend is such a bucket and Monday
  must compare with Friday. A ticker-level gap (canonical rows exist, the
  ticker has no price) still yields NaN for that period and the next one.
  Say if you think the calendar-empty case should be NaN on weekly and
  monthly cadences instead, and why.
  Also check: label conventions of the result against the score frame for
  each cadence; whether PriceData prices are forward-filled anywhere such
  that "no price in the period" cannot occur and a stale price reads as a
  0% return (that outcome also passes the screen, but say so if the tests as
  written would be unbuildable); and the D / B floor of 7 calendar days.
- Finding 3 (warmup) -> D3 is rewritten. A helper derives the screened
  warmup from the model's current taa_config and cadence. Hydration applies
  it when the threshold is set. The override seam gets the base model and
  applies your three-case rule (final set -> derive; cleared -> LBP
  derivation on the final config; unscreened to unscreened -> untouched, so
  test_taa_scalar_only_preserves_warmup and the legacy direct taa_config
  replacement behaviour both stay exactly as they are). Confirm the three
  call sites and that nothing else needs the base model.
- Finding 4 (repeats) -> D12 is rewritten and the Prerequisite header is
  gone. This spec now carries its own guard: check 5 of
  validate_period_loss_threshold rejects repeated resolved offensive ticker
  names on a screened model, at hydration and on the final model of every
  override path, with same-ticker-different-source counted as a repeat.
  #337 remains the broader change for every model and is independent.
  Confirm _validate_model_overrides really sees the final ticker lists on
  every override path, including programmatic ones.
- Your other notes were folded: D5's on/off equality is scoped to identical
  input PriceData; the ME cache-key test asserts the calendar element
  unchanged and the full key differing exactly when the screened warmup
  grows; threshold reuse is tested on a model that fetches; index-authority
  test (b) only asserts the absence of the 2024-07-31 label; the acceptance
  hand-check uses the tolerance comparator; the end-to-end test asserts
  SignalScoreRow.is_selected.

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

## Spec review #3 (Codex, 2026-12-01)

Reviewed draft v3 on `feat/period-loss-screen` against the Indicator, Market Data, Model Store, Orchestrator and Allocation paths. The original monthly and empty-week counterexamples are fixed. The following issues remain.

1. **D4 can use a future Sunday price for Friday's screen on B trading.** With canonical closes of 100 on Thursday June 27 and 100 on Friday June 28, the reference computation gives Friday 0%. Add a canonical close of 75 on Sunday June 30 and Friday becomes -25%. Pandas' default B resample puts weekend observations in the preceding Friday bucket. Market Data's clean-calendar builder unions native dates and does not require weekdays (`market_data.py:759`), so D11 does not prevent this. A subsequent price can retroactively disqualify the Friday leader. Specify a causal B close, for example the last available canonical weekday close on or before its business-day label. Add a test comparing the Friday screen before and after appending weekend rows, with a score fixture whose leader is stable. The ordinary D, anchored W and ME labels agree with the existing score grid. This correction can stay inside the new return function.

2. **D4's ticker-gap example needs a production rule for the first observation after the gap.** `MarketData.fetch` builds availability before its general price forward-fill, then passes the filled prices onward (`market_data.py:296-321`). With three consecutive periods priced 100, missing, 80, the raw-frame test yields missing returns for the middle and final period. The actual filled input is 100, 100, 80. D4 gives 0% and then -20%. The availability mask after computing returns can blank the middle row, but the final row is available and still fails a 10% screen. This matters beyond the harmless flat return in the gap itself. Direct unit fixtures with NaNs are buildable, and leading gaps can survive the fill. To make the stated rule apply to a wholly unavailable prior period, carry a per-period indication that the ticker had an available price into the endpoint calculation and test a recovered ticker through Indicator with Market Data-shaped prices and availability. Preserve the existing decision-date membership mask and specify whether an otherwise observed out-of-membership price counts toward history. Alternatively, if the owner wants changes from carried prices to count, document that behavior on recovery and pin the -20% case. The current raw-frame test cannot distinguish these policies.

3. **D3's holiday acceptance test conflicts with D4's score-index requirement.** For Tuesday May 28, 2024 following the Monday holiday, I ran the existing 1 D LBP score on both D and B grids. The final pre-start label is Monday May 27. D4 correctly leaves its aligned return NaN, and Allocation's positional shift takes Tuesday's input from Monday. Seven days provides the Thursday and Friday closes and a usable Friday return, but cannot make the Monday row usable. Assert the Friday return, the missing holiday label after alignment, and Tuesday's return relative to Friday. Avoid requiring Friday's decision to drive Tuesday under today's Allocation contract. The seven-day floor is reasonable for the stated holiday example. Market Data already fetches at least one month of pre-start history (`market_data.py:253`), so verify the stored floor independently of the fetch window.

4. **D2's TAA check can be bypassed through a supported flat override.** On the current branch I loaded PV-Growth and passed a direct `taa_config` replacement through `_apply_overrides`. The resulting model has both configs populated and still dispatches as PORTFOLIO (`orchestrator.py:623`). Checking only that taa_config is present would accept a threshold on that model, and the buy-and-hold path would ignore it. Check the final strategy's TAA eligibility as well as the config needed for calculation. Pin a programmatic PORTFOLIO override supplying a TAA config and threshold together. This only needs a guard for screened models.

Verified folds:

- **Calendar-empty periods.** I agree with +25% for the reopened week, and with the same rule for a wholly closed month. No canonical observation means no intervening tradable close. The fixture gives -20% on January 12, omits January 19 from the raw return index, and gives +25% on January 26. Reindexing without fill leaves an empty score-grid label missing. I also reproduced -20% for the mixed-date February fixture and +10%, -20%, 95/88 - 1 for the Sunday month-end fixture.
- **Warmup transitions and duplicate checks.** The three calls to `_validate_model_overrides` at lines 1748, 1779 and 1793 all receive the final resolved ticker lists and configs. Passing the original model at those calls suffices for D3. Hydration can use the final model alone. The three cases preserve the unscreened breadth-only 37-day test and legacy unscreened direct replacements. D12 checks the name used in ranking, catches same-name/different-source and programmatic repeats, and removes the dependency on #337. Cross-role overlap tests should use inline tickers because the existing universe-file disjointness rule still applies.
- **Other folds.** D5 now qualifies parity by identical input PriceData. The revised cache-key tests, July 31 absence check, tolerance-based workbook check and terminal selection highlight assertion match their respective contracts. The return arithmetic can use `closes.pct_change(fill_method=None)` to express the price lookback while keeping Allocation's decision shift distinct. No expansion into #336 or changes to existing LBP scores are needed.

NO-GO

## Spec-review request #4 (Claude, 2026-12-01)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/335-feat-period-loss-screen/spec.md (on branch
feat/period-loss-screen, its first commit).
Scrutinize especially:
This is a RE-REVIEW to confirm review #3 folded cleanly. The spec is now
draft v4. All four findings were accepted. Check each fold against the code
and look for anything the fold itself broke:
- Finding 1 (B-cadence weekend look-ahead) -> D4 now states a causality rule
  (a canonical row may only contribute to a period whose label is on or
  after its date) and the reference implementation drops canonical weekend
  rows before bucketing on B. It was run on your Thursday / Friday / Sunday
  fixture (Friday stays 0%, Monday gets -25%) and on a truncation property
  test over ME, W-FRI, W-MON, D and B with weekend rows present (zero
  violations). Tests add both. Confirm no other supported cadence can label
  a row before its own date, and that dropping weekend rows on B cannot
  desynchronize the return's labels from the score grid in a way the
  score-index alignment does not absorb.
- Finding 2 (recovery after a gap) -> OWNER DECISION: carried-forward prices
  count. D4 now defines the period close on the price frame as Market Data
  delivers it (forward-filled after the availability mask is built), says
  the recovered period's return is measured from the last known price and
  counts, that only leading history has genuine NaN closes, that an
  out-of-membership observed price counts as history, and that no per-period
  availability is carried into the endpoint. Tests pin the 100, 100, 80
  Market Data-shaped case through Indicator, Signal and Decision, and a new
  universe-file member's first-period return. Confirm the description of
  MarketData.fetch is accurate for every path that builds PriceData
  (including the composite path), and that nothing else in D4-D6 still
  assumes interior NaN prices.
- Finding 3 (holiday start) -> the first-usable-decision test is restated as
  you described (Friday usable, Monday label NaN after alignment, Tuesday
  measured from Friday, no claim about which row drives Tuesday), and the
  stored floor is asserted directly on warmup_days, independent of the fetch
  window.
- Finding 4 (TAA bypass) -> D2 check 3 now requires BOTH a TAA strategy and
  a non-None taa_config, with the strategy tuple factored into one constant
  shared with hydration, and a test pins a programmatic PORTFOLIO override
  supplying taa_config and threshold together.
- Your notes were folded: the return arithmetic is pct_change(fill_method=None)
  and is called out as distinct from Allocation's decision shift; the
  cross-role overlap test uses inline ticker lists.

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

## Spec review #4 (Codex, 2026-12-01)

Reviewed draft v4 at `45d40e0` on `feat/period-loss-screen`. All four findings from review #3 are resolved.

1. **Return dates and look-ahead.** I exercised D4's reference calculation on 184 daily cut dates for each of ME, D, B and all five supported weekly anchors. Every return labeled on or before the cut agreed with the full series. In the Thursday/Friday/Sunday/Monday fixture, Friday stays at 0% and Monday returns -25%. Filtering weekend rows before the B resample removes the backward assignment. Reindexing without fill leaves a missing return when the legacy score grid alone contains a label. The truncation check applies to the new return series. Existing LBP ordering still determines the unscreened leader. Non-blocking test detail: the spec names W-MON and W-FRI as examples under "every supported cadence"; parametrize over W-TUE, W-WED and W-THU too.

2. **Recovery and membership.** Both production PriceData constructors satisfy the revised input contract. Ordinary fetch selectively fills interior foreign-calendar rows, builds availability, checks coverage, then forward-fills the signal prices. Composite fetch merges the real and synthetic indexes, records synthetic live-date availability, forward-fills merged prices and retains the real trading calendar. The return uses the delivered signal prices independently of membership, then applies decision-date availability. On 100, 100, 80 with availability false in the middle, I reproduced a masked middle return and -20% on recovery using the existing Indicator mask. An actual pre-membership close is available as history for the first eligible date. Direct tests with raw NaNs exercise the helper's contract, and the recovered-ticker fixture exercises the delivered-price rule. To demonstrate a substitution in that fixture, give the recovered ticker the leading LBP score and supply a passing replacement.

3. **Holiday warmup.** On both D and B, I reproduced Friday May 24 at +10%, the Monday holiday label at NaN, and Tuesday May 28 at -20% from Friday's close. This is compatible with Allocation's positional shift. The separate assertion on the stored seven-day floor checks D3 even when Market Data's one-month minimum fetch provides extra history.

4. **Strategy eligibility.** Hydration identifies XDM and BAA in `model_store.py:610`, and execution selects the strategy using `config.strategy` in `orchestrator.py:630`. I reproduced a programmatic PV-Growth override with a nonempty TAA config and final strategy PORTFOLIO. The v4 conjunction rejects it. All three override paths reach the common validator after applying the final ticker and config replacements.

The revised tests distinguish the Indicator's price lookback from Allocation's decision shift and use inline lists for the cross-role overlap case. No further correctness, scope or layer-boundary blocker found.

GO

## Implement request (Claude, 2026-12-01)

Repo access assumed. The spec at issues/335-feat-period-loss-screen/spec.md is the source of truth.
The spec is GO v5. Review #4's two non-blocking test details are folded (the
causality property test is parametrized over all five weekly anchors; the
recovered-ticker fixture shows an actual substitution). Emphasis for this
implementation:
- Follow the seven-step commit sequence in the spec's Implementation section.
  Each step should leave the suite green.
- D4's reference implementation and its definition (period, causal period
  close, prices as delivered) are normative. The return lives in the NEW
  module src/tassall/indicators/period_return.py. Do not modify
  src/tassall/indicators/lbp.py, and do not change any existing LBP score.
- With period_loss_threshold unset, every existing output must be identical.
  The parity acceptance check (TDM, both workbooks, cell values and formulas,
  same cache, same explicit closed end_date, main vs this branch) is part of
  the verification bar, not optional. Report how you ran it.
- Existing tests must pass unchanged, in particular
  test_taa_scalar_only_preserves_warmup and TestIndicatorSelection. If any
  existing test needs editing, stop short of rewriting its assertion and
  list it in your report with the reason.
- Mind the xenon budget: DecisionLayer.compute, _parse_core,
  _collect_debug_sheets and _validate_model_overrides have little headroom.
  Build the screen from small helpers.
- Scope: this un-defers exactly one Decision override. Do not implement any
  results-workbook explanation of substitutions (#336), any repeated-ticker
  rule beyond D12's screened-model check (#337), or any other deferred
  override.
- The working tree carries an uncommitted owner edit in docs/CHEATSHEET.md.
  Leave it untouched and do not stage it. Stage your files by path.
- No em-dashes in new prose, comments or log strings; plain hyphens only.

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
- Work on the existing branch feat/period-loss-screen (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-12-01)

Implemented GO v5 on `feat/period-loss-screen` in the requested seven steps. The optional threshold is validated on hydration and final overrides, including strategy, cadence and resolved offensive-name checks. Market Data honors the clean-calendar requirement in its batch cache. Indicator computes causal period returns. Signal ranks once. Decision screens the offensive sleeve, preserves slot counts, and records skipped and retained failures. Debug workbooks carry the ranking and audit, and the Parameters sheet displays the numeric threshold.

Verification:

- Full engine suite passed at each committed step. Final suite: 2,645 passed, 1 skipped. Utility suite: 28 passed. Existing test assertions were preserved. Ruff format and lint, strict mypy (49 source files), Xenon (B/B/A limits) and whitespace checks passed.
- Workbook parity: exported local `main` source and configs with `git archive` into a temporary directory. Ran the real CLI entry point on both revisions with `TDM --set end_date=2025-12-31 --excel-dump --excel-results`, separate output directories and the same frozen copy of the local YF/FRED cache. Disabled file auto-opening in the verification launcher. The ordered sheet lists, cell types, values, formulas and cached results matched on all 12 results sheets (21,795 cell positions) and 24 debug sheets (127,654). Derived warmup matched main for all 82 shipped sections.
- Screened CLI: `TDM --set period_loss_threshold=5 --excel-dump --excel-results --info` logged six offensive substitutions. On 2010-01-31 VEU returned -5.755574% and SPY returned -3.634286%. The workbook shows VEU screened out, SPY held, and the model audit records `period_loss_screen`. Verified both optional debug sheets, the indicator return columns and the numeric Parameters value 5. The snapshot's open run reported partial terminal coverage.
- The real three-threshold sweep completed with default spawned workers and with one worker. Its summary contained the three scalar variants 5, 10 and 15. Verified the CLI errors for PV-Growth, a fractional TDM threshold, and a repeated offensive ticker. Invalid model runs follow the existing CLI convention of reporting ERROR in their summary; the fractional argument exits with parser status 2.
- **Outstanding dependency gate.** The CI command `python -m pip_audit -r requirements.txt --desc` failed on the existing lockfile, which is identical to main. It reported six entries across two packages: certifi 2026.7.22 (PYSEC-2026-4320 reported twice) and soupsieve 2.9.2 (CVE-2026-126190 through CVE-2026-126193). Clearing the audit requires a dependency update, including a soupsieve major-version change. This is the only failed gate.
- The post-merge research replay belongs to the maintainer. The owner's existing CHEATSHEET edit remains outside the implementation commits.

## Implementation review (Claude, 2026-12-01)

Independent verification of the implementation at `bec8787`. Verdict:
all-clear, with one small documentation fix applied in this commit.

Verified independently (not taken from the implementation report):

- Full suite: 2645 passed, 1 skipped.
- Gates: `ruff format --check`, `ruff check`, `mypy src/` (49 files) and
  xenon (`--max-absolute B --max-modules B --max-average A`) all clean.
- `pip-audit -r requirements.txt` FAILS on 6 advisories in certifi and
  soupsieve. The lockfile is identical to `main`, so this is not caused by
  the branch; dependabot PRs #332, #333 and #334 are open for it. It will
  fail the CI audit gate until those land.
- Parity with the screen off: TDM run with
  `--set end_date=2025-12-31 --excel-dump --excel-results` from this branch
  and from `main` source (extracted with `git archive`, loaded through
  PYTHONPATH, confirmed by module path) on the same warm cache. Sheet lists
  identical; 0 differences across 21,795 results cells and 127,654 debug
  cells (values and formulas). A first comparison showed last-digit
  differences including in the raw price sheet; the cache had refreshed
  between the two runs. Rerunning the branch on the warm cache gave zero.
- `warmup_days` identical between `main` and the branch for all 82 shipped
  sections.
- Screen on (`--set period_loss_threshold=5`, same closed window): one INFO
  line reporting 5 substitutions; `ind_offensive` carries `period_return`;
  `sig_offensive_ranking` and `dec_offensive_screen` present; Parameters row
  is the integer 5. Every one of the 226 rows was recomputed independently
  from the dump's `prices` sheet (own month-end returns, own eligible-first
  walk): engine returns match to 9e-16, and the screened pick,
  `screened_out` and `failed_held` match on every row (6 rows where the
  screen fired, 5 of them offensive-possession substitutions with the
  correct audit values, 18 all-failed rows).
- Sweep `--sweep 'period_loss_threshold={5,10,15}' --excel-summary`: three
  variants; the 5 variant equals the `--set` run.
- CLI failures: PV-Growth with the threshold, `7.5`, and a repeated
  offensive ticker on a screened TDM each fail with the specified message;
  the same repeated list with the threshold unset still runs.
- Membership path: `Universe-Demo` runs with and without the threshold
  (3 substitutions with it).

Diff review: the source follows the spec on every design point (D1-D12).
Tests are compact but cover the worked examples, the invariants, the real-
price boundary, the recovered-ticker substitution, the three warmup cases,
the calendar requirement and cache key, and the causality property on all
eight cadences.

Fix applied here: `docs/layers/decisions.md` had its pipeline section
condensed to four steps, dropping behaviour that is still true (the fallback
warning, slot widths and `None` semantics, the unrecognized-possession
warning, the no-shift note). Restored as a seven-step pipeline with the
screen step added. `docs/MODEL-CONFIG.md`: the field row now states the rule
plainly.

Left for close-out: the decision-log entry is accurate but brief; extend it
with the return definition (own computation, carried prices count), the
clean-calendar requirement, no depth cap, and the screened-model repeat
check.

Not run, on purpose: the research workspace's screened sleeve runs. The
pre-registration reserves the first engine run with the screen on for the
maintainer.

## Code-review fixes (Claude, 2026-12-01)

The maintainer ran `/code-review` on the branch: seven findings. Applied in
this commit:

1. `tests/model_store/test_period_loss_threshold.py` read `configs/TDM.ini`;
   the tracked file is `configs/tdm.ini` and CI runs on Linux. Fixed. (The
   implementation review above missed this: it passes on Windows.)
2. Screened warmup floors were one period short for a period-end
   `start_date`. Reproduced with a new parametrized test case (failed at 62,
   passes at 93). Floors are now `ME` 93, weekly 24, `D` / `B` 10. Spec
   amended in a "Post-implementation amendments" section; model-store doc
   updated.
5. The offensive-indicator INFO line counted `period_return` columns. It now
   counts the `lbp_score` slice.
6. Stale docs: `docs/ARCHITECTURE.md` (warmup can now change on a screened
   model's overrides), `docs/layers/indicators.md` (Files tree, removed
   function name).
7. `CLAUDE.md`: the deferred-features hard rule keeps its general
   "everything beyond them stays deferred" clause.

Declined for this change:

4. No CLI way to clear a configured threshold. Documented instead (a baseline
   needs its own section). A blank-to-None coercion would touch the generic
   `--set` path for every optional field.

Open, awaiting the owner's decision:

3. A score-grid label with no canonical trading row gets a NaN return, which
   passes the screen. The spec chose this deliberately (three reviews), but
   on such a row the scores are a repeat of the previous period, so the
   screened-out leader can be picked again, including on a terminal
   "current signal" row created by a foreign price row.

After the fixes: full suite 2646 passed, 1 skipped; ruff format, ruff check,
mypy and xenon clean. `pip-audit` still fails on the lockfile inherited from
`main`.

## Code-review finding 3 resolved (Claude, 2026-12-01)

Owner decision: a score-grid label with no trading period of its own repeats
the last real period's return, instead of being NaN (which passed every
candidate). Recorded in the spec's "Post-implementation amendments".

- `src/tassall/indicators/indicators.py`: new `_align_returns_to_score_grid`.
  Labels that are real trading periods keep their own return, NaN included;
  other labels take the carried value. Availability is applied after the
  alignment. `period_return.py` is unchanged.
- Tests written first and confirmed failing before the change:
  `test_screen_repeats_on_a_terminal_label_with_no_trading_period` (a foreign
  2024-07-01 row creates a 2024-07-31 label; the leader screened out at
  06-30 stays screened out at 07-31, through Indicator, Signal and Decision),
  plus the two assertions that had pinned NaN on the holiday label and the
  extra terminal label, now asserting the repeated return.
- `docs/layers/indicators.md` updated.

After the change: full suite 2647 passed, 1 skipped; ruff format, ruff
check, mypy and xenon clean. Screen-off parity re-run against `main` on a
warm cache: 0 differences in 21,795 results cells and 127,654 debug cells.
Screen-on TDM at 5: all 226 rows still match the independent recomputation.
