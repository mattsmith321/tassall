# Hand-off log - #215 next_close open period

## Spec-review request #1 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period, its first commit).
Scrutinize especially:
- The open-period predicate `boundary > signal_end` (where
  `signal_end = prices.prices.index.max()`): is it truly unique to the current
  incomplete period for every trading frequency (ME/W-*/D/B), and can any genuine
  mid-history trailing gap ever produce `boundary > signal_end` and be wrongly
  spared? Confirm the resample last-label semantics make this hold.
- The mark-to-market source: filling the open boundary from
  `_compute_period_prices(prices.prices, freq)` (the signal-close period price).
  Verify this reads only the signal frame (no `execution_prices` past the
  boundary, no data past `end_date`) so the CLAUDE.md execution-tail / look-ahead
  rule is not violated, and that the resulting `pct_change` in
  `_compute_execution_asset_returns` yields a valid open-period return.
- The claim that no special-casing is needed at `simulation.py:216`
  (`end_shortfall or execution_clipped`) or in `_window_shortfalls`
  (`simulation.py:552`) once the open period books - i.e. that `execution_clipped`
  becomes False and the ME month comparison stops flagging. Check for any other
  path (dead-zone clip 3b, benchmark-NaN handling, `preserve_trailing_benchmark_nan`
  at `simulation.py:263`) that could still clip or misreport the now-booked open
  period.
- The safety valve: a dark held ticker in the open period must still clip and set
  `end_shortfall` (its signal-close price is NaN too). Confirm
  `_execution_period_is_valid` still fails for that required set.
- The verify-only claim for the #112 Trades tab (`analytics.py:337-360`): that
  booking the open period is sufficient for the open/partial row to render with
  `is_open`/`is_partial`/`as_of` and no analytics change is needed.
- Test coverage: are cases 1-7 sufficient and correctly targeted, and is the PV
  validation acceptance criterion appropriately bounded (open-month asset
  performance sane; cumulative-balance parity explicitly out of scope)?
- The xenon complexity budget for `_compute_execution_period_prices` after adding
  the open-period branch (max-absolute B, CC <= 10).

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

## Spec review #1 (Codex, 2026-08-19)

Findings:

1. **Blocking: `boundary > signal_end` does not uniquely identify an open
   period.** Pandas 3.0.3 gives `resample("ME").last()` the calendar month-end
   label even when month-end is not a trading session. For example, signal data
   through Friday 2026-05-29 produces boundary 2026-05-31, so the proposed
   predicate is true. With `model.end_date == 2026-05-31`, however, this is a
   completed requested month and the execution tail can contain the genuine
   next close on 2026-06-01. The proposed branch would bypass that strict sample
   and substitute the 2026-05-29 signal close, changing a completed period's
   execution basis in direct conflict with Scope, test 5, and the acceptance
   criterion. `W-*` has the same problem when the labeled week-end is a market
   holiday. The spec needs a predicate that distinguishes a partial requested
   period from a completed period whose label is merely later than its last
   session, and it must define what happens when the live date is itself a
   period-end with no close available yet.

2. **Blocking ambiguity: the stated all-frequency behavior is not true for
   `D`/`B`.** In the pinned pandas, daily and business-day resampling labels the
   last bucket at or before `signal_end`; `boundary > signal_end` never selects
   the terminal daily bucket. Such a `next_close` run therefore continues to
   drop its last row and sets `execution_clipped`, unlike the generic claims
   that the live-edge period books and both execution modes cover the same
   effective window. If the fix is intentionally limited to incomplete
   label-right periods (`ME` and `W-*`), narrow the scope and docs explicitly.
   If `D`/`B` should have parity too, the design must specify their mark and add
   tests. This must be resolved before implementation because the two choices
   imply different behavior.

3. **The dark-ticker safety rationale assumes the wrong `PriceData.prices`
   shape.** Market Data captures `availability` and then applies a general
   `prices.ffill()` at `market_data.py:259-263`; Simulation's own dead-zone
   documentation likewise notes that a trailing stale-forward-filled price can
   yield a 0.0 return. A ticker dark for the open period therefore need not have
   a NaN signal-close period price as the spec claims. With no genuine
   observation after the preceding boundary, its preceding sampled execution
   endpoint should still be NaN and make the open return invalid, and step 3b
   can still clip an entirely dark traded universe. Test 3 must nevertheless
   use the real forward-filled signal-frame shape and prove the required-set
   return remains invalid; merely injecting a NaN fallback cell does not test
   the production safety path. A Market Data integration case should also pin
   this interaction.

4. **The downstream no-special-casing claim is otherwise sound, conditional on
   correctly retaining only the intended period.** A retained final row makes
   `execution_clipped` false; ME/W frequency comparisons then stop reporting an
   end shortfall for the same requested period. Step 3b can still clip a truly
   dead edge. `preserve_trailing_benchmark_nan` affects only benchmark filling
   and does not resize the model grid, so it does not reintroduce a shortfall.

5. **The mark-to-market source and Trades verify-only path are sound.** The
   proposed fallback reads `_compute_period_prices(prices.prices, freq)`, whose
   frame is bounded by `end_date`, and does not read execution-tail data, so it
   respects the execution-tail/look-ahead guardrail. With a valid prior sampled
   endpoint, `pct_change(fill_method=None)` produces the intended open-position
   mark. Once the row exists, `_compute_trades_report` derives `is_open`,
   `is_partial`, and `as_of` exactly as claimed, with no Analytics or
   Presentation change required.

6. **Test 5 and the file list are too weak for the predicate risk.** A weekday
   month-end such as 2026-06-30 cannot catch finding 1. Add at least a completed
   weekend/holiday ME case with an available strict next session and a W-* holiday
   analogue, then parameterize or explicitly pin the decided D/B semantics.
   Case 6 belongs in `tests/analytics/test_analytics.py`, which is missing from
   the spec's Files section. The current function is complexity B (CC 6); one
   simple branch remains below the CC <= 10 gate, but the revised predicate
   should be rechecked after implementation.

7. **The PV acceptance boundary is appropriate.** Validating the current
   open-period asset performance while leaving cumulative-balance parity out of
   scope is consistent with the deliberately different completed-period entry
   basis.

NO-GO (revise the open-period predicate so completed non-session boundaries stay
strict next-close, and resolve the D/B behavior and coverage before implementation)

## Spec-review request #2 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period). This is a RE-REVIEW to confirm your review #1
(2026-08-19, NO-GO) folded cleanly. What changed in draft v2:

- Predicate rewritten (your finding 1). The trigger is no longer
  `boundary > signal_end`. A ticker's final-boundary cell is marked to the
  signal-close price ONLY when its strict sample fails via the "no successor
  session" branch (`execution_pos >= len(native)` in
  `_execution_price_for_boundary`), never via the missing-price branch
  (`execution_date not in execution_prices.index` / NaN value). Only the final
  boundary can hit this. The completed-non-session-label month (end_date
  2026-05-31, tail has 2026-06-01) now books strict next-close, no fallback.
- D/B fork resolved (your finding 2): UNIFORM across ME/W-*/D/B, no carve-out;
  the "no successor session" trigger is frequency-agnostic. W-* is called out as
  a near-term real case (weekly models incoming), D/B books the terminal bucket
  at ~0%.
- Dark-ticker safety rationale corrected (your finding 3): safety comes from the
  PRIOR boundary's strict endpoint staying NaN (only the final boundary is
  relaxed) plus the dead-zone clip, NOT from the open mark being NaN; the ffill
  at market_data.py:259-263 is acknowledged.
- Tests reworked (your findings 3, 6): completed weekend/holiday-label ME case +
  W-* holiday analogue that actually guard the predicate; D/B terminal case;
  test 3 uses the real ffilled shape via the production path; Trades case moved
  to tests/analytics/test_analytics.py; added a Market Data ffill-interaction
  case. Files list and the xenon note updated.

Scrutinize especially:
- That the "no successor session" trigger truly cannot fire for any completed
  requested period across ME / W-* / D / B, and that the NaN-reason distinction
  (no-successor vs missing-price vs anchor<0) is drawn correctly against the
  actual branches in `_execution_price_for_boundary`.
- That relaxing ONLY the final boundary preserves gap-clipping in every case
  (held ticker dark at the tail; entirely dark universe via step 3b), given the
  ffill shape.
- That the proposed NaN-reason plumbing (enum/sentinel from the boundary helper)
  is the cleanest route and stays inside the layer/complexity constraints, and
  that the revised test set is sufficient and correctly targeted.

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

## Spec re-review #2 (Codex, 2026-08-20)

Findings:

1. **Blocking: "no successor session" is not unique to the live edge.** It is
   also the normal result for a ticker whose history genuinely exhausts during
   the final requested period. `PriceData.terminal_observations[ticker] is None`
   explicitly represents that exhaustion (`contracts.py:312-313`, 347-349), and
   `_validate_ticker_execution_cadence` deliberately permits it
   (`orchestrator.py:902-904`) so Simulation can perform the trailing clip. A
   completed-period counterexample is a held asset with genuine observations
   through Friday 2026-05-29 and no later history, `end_date == 2026-05-31`, and
   a healthy risk-free ticker with its 2026-06-01 successor. The asset's final
   2026-05-31 sample fails via `execution_pos >= len(native)`, so draft v2 marks
   it to 2026-05-29. Its preceding 2026-04-30 sample can still have a valid early-
   May successor, making the May return valid; risk-free is also valid, and May
   availability is true. `_execution_period_is_valid` therefore passes and step
   3b does not clip. A completed requested month has now been booked on the
   fallback basis instead of remaining strict next-close and flagging its
   genuinely unexecutable tail. This contradicts Scope, Deferred, and the stated
   gap-safety guarantee.

2. **The assertion that only the final boundary can hit the no-successor branch
   is false for exhausted tickers.** Once a ticker has no later native
   observation, every later boundary anchors to its last observation and reaches
   `execution_pos >= len(native)`. Restricting substitution to the final boundary
   limits the mutation to one cell, but it does not turn that reason into an
   open-period predicate. It preserves a gap ending several periods early only
   because the prior endpoint remains NaN; it does not preserve a late-final-
   period exhaustion whose prior endpoint is valid.

3. **The D/B behavior is mechanically coherent for a healthy live edge, but it
   inherits the same unresolved classification.** For a healthy live terminal
   daily bucket, the prior strict endpoint and final signal mark are the same
   close, so the stated approximately 0% result follows. A completed daily bucket
   for a ticker that genuinely exhausts on that date produces the identical
   no-successor reason. The sentinel alone cannot decide which case should be
   spared. The spec needs an independent, deterministic definition of a live
   mark versus genuine exhaustion, or it must explicitly redefine all terminal
   no-successor periods as mark-to-market and revise the completed-period and
   gap-clipping guarantees accordingly.

4. **The revised gap tests still permit the defect in finding 1.** Test 2 ends
   the ticker several complete periods early, and test 3 expressly requires the
   prior boundary endpoint to be NaN. Both pass under the flawed trigger. Add a
   completed ME/W (and, if uniform semantics remain, D/B) late-exhaustion case
   where the ticker has a valid prior strict endpoint, has genuine data in the
   final period, and has no successor anywhere in full history. Pair it with the
   healthy live-edge case so the implementation must distinguish the two rather
   than merely recognize the helper branch.

5. **NaN-reason plumbing is technically clean but does not solve the semantic
   ambiguity.** A private enum or sentinel returned with the sampled value can
   distinguish `anchor_pos < 0`, no successor, and missing execution price
   without crossing a layer boundary or changing a contract. Avoid introducing
   a private dataclass outside `contracts.py`. The current sampler functions are
   comfortably within the xenon budget (`_compute_execution_period_prices` is B,
   CC 6), but both should be rechecked after the final predicate is designed.

6. **The other review #1 corrections folded cleanly.** A completed weekend or
   holiday-labeled period with a real successor stays on strict next-close under
   this design. The signal-frame mark remains bounded by `end_date`, so the
   look-ahead guardrail holds. Once the intended row is validly retained, the
   shortfall, dead-zone, benchmark-NaN, and Trades paths need no special casing.
   The PV acceptance boundary remains appropriately scoped.

7. **Minor spec consistency gap:** the bottom Files section now includes
   `docs/DECISIONS.md`, Analytics tests, and Market Data tests, but the top
   `**Files:**` header still lists only Simulation code/docs/tests and the
   integration test. Keep those two inventories consistent before handing the
   spec to implementation.

NO-GO (distinguish the healthy live edge from genuine per-ticker exhaustion in
the final completed period, and add the late-exhaustion regression before implementation)

## Spec-review request #3 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period). This is a RE-REVIEW to confirm your re-review #2
(2026-08-20, NO-GO) folded cleanly. What changed in draft v3:

- Predicate is now a TWO-condition trigger (your findings 1-4). Substitution
  requires BOTH: (A) `is_live_edge = all(v is None for v in
  prices.terminal_observations.values())` - the run reaches the true data edge,
  using the existing `PriceData.terminal_observations` contract
  (contracts.py:312-313, 347-349; built by `_build_execution_provenance`,
  market_data.py:561-586), where None is the explicit exhaustion marker; AND
  (B) the ticker's final-boundary strict sample fails via
  `execution_pos >= len(native)` (no successor session), never the missing-price
  branch. Your counterexample (held asset exhausted 2026-05-29, end_date
  2026-05-31, healthy RF with a 2026-06-01 successor) is now rejected by
  condition A: RF's terminal_observations is non-None, so is_live_edge is False,
  no substitution, the asset's NaN stands, the tail clips and flags.
- D/B behavior re-grounded on the same two-condition gate (your finding 3): a
  completed daily bucket for an exhausted ticker has is_live_edge False and stays
  strict; only a healthy live edge marks ~0%.
- Tests: added case 6, the completed-period late per-ticker-exhaustion guard
  (held ticker genuine through the final period with no later history + valid
  prior successor + another ticker continuing past end_date -> must CLIP and set
  end_shortfall), with W-*/D/B analogues, each paired with a healthy live-edge
  counterpart so the implementation must consult is_live_edge, not just the helper
  branch (your finding 4). Renumbered downstream cases; Files list updated.
- NaN-reason plumbing constrained to a module-level enum/sentinel in
  simulation.py, not a private dataclass (your finding 5; contracts.py owns
  dataclasses).
- Fixed the top `**Files:**` header to match the bottom Files section (your
  finding 7).

Scrutinize especially:
- That condition A (`all terminal_observations None`) is the correct and complete
  discriminator for "live edge" vs "completed per-ticker exhaustion" across every
  scenario, including a whole-universe exhaustion before a past end_date (is that
  correctly handled by step 3b / acceptable?), a lagging-but-live data provider,
  and mixed frequencies. Flag any case where all-None does NOT mean live edge or
  where a genuine live edge yields a non-None terminal.
- That reading `prices.terminal_observations` in the Simulation layer is a clean
  consumption of the existing contract (no layer-boundary or population-timing
  issue for signal-close, where the dict is empty -> `all(...)` over empty is
  True; confirm that is inert because the substitution also needs a next_close
  no-successor branch, or state the guard explicitly).
- Whether case 6 and its analogues are sufficient to lock the two-condition gate,
  and whether any acceptance criterion is now stale.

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

## Spec re-review #3 (Codex, 2026-08-20)

Findings:

1. **Blocking: all `terminal_observations` being `None` does not identify a live
   edge.** The contract defines `None` as no genuine observation after
   `Model.end_date`, explicitly calling it an exhaustion marker
   (`contracts.py:312-313`, 347-349). It contains no wall-clock or open-ended-run
   provenance. A past run in which every fetched series genuinely exhausts in
   the final completed period therefore has the same all-`None` vector as a
   healthy run ending today. For example, let every required ticker have daily
   data through 2026-05-29, no later history, and `end_date == 2026-05-31`; let
   each ticker's 2026-04-30 boundary have a valid early-May successor. Condition
   A and condition B are both true, so draft v3 marks every final cell to May 29,
   produces valid May returns, and retains a completed month on the fallback
   basis. That still violates the strict-completed-period and genuine-tail-gap
   guarantees.

2. **Step 3b does not repair the all-series-exhaustion counterexample.** Its
   availability test asks whether any traded ticker had genuine data inside the
   period. The exhausted series did trade during May, so the final May bucket is
   alive and remains after the fallback. If all data instead ended several
   periods earlier, the prior execution endpoint and/or dead-zone clip would
   protect the result, but that is the easier shape already covered by tests 2
   and 3. A past `end_date` later than the last data bucket still reports a
   frequency-level shortfall, but draft v3 incorrectly changes the execution
   basis and advances the effective end by one available bucket before doing so.

3. **Blocking false-negative risk: condition A ranges over unrelated terminal
   proofs.** `terminal_observations` is built for every fetched config, including
   the inflation ticker, while `_execution_tickers` and the Simulation required
   set exclude inflation. A single non-execution observation after `end_date`
   makes the global `all(...)` false and prevents every held ticker's live mark.
   This is not purely synthetic: monthly-native sources normalize observations
   to calendar month-end (`base_source.py:160-166`), so a current-month value can
   carry a label later than a mid-month live `end_date`. Such an inflation or
   other non-execution reference row would suppress the open-period fix even
   though no execution ticker has a usable successor. Any terminal-proof gate
   must at least be scoped to semantically relevant tickers, but that alone does
   not solve finding 1.

4. **Lagging-but-live providers otherwise follow the intended downstream
   mechanics.** A lagging provider normally has `None` terminal proof. If it has
   a genuine observation in the open period and a valid prior execution endpoint,
   marking to its latest signal close is consistent with the stated goal. If it
   has no observation after the preceding boundary, the prior endpoint remains
   NaN, and the execution or dead-zone clip still applies. Mixed daily/monthly
   calendars do not change those return mechanics; they do make the global proof
   aggregation in finding 3 unsafe.

5. **The empty-dict case should fail closed, not merely be commented.** It is
   inert on the production `signal_close` branch, as the spec says. However,
   `PriceData.terminal_observations` has an empty default and Simulation unit
   fixtures construct `next_close` data directly, so `all({}.values()) == True`
   can activate fallback when live-edge status is actually unknown. If a proof
   aggregation remains in the final design, require a populated relevant proof
   set (or assert the upstream invariant) and update the direct fixtures.

6. **Case 6 still proves only the mixed-exhaustion half of the discriminator.**
   Its healthy risk-free successor forces condition A false, so it folds review
   #2's exact counterexample correctly. Add the all-tickers late-exhaustion case
   from finding 1, with valid prior endpoints, plus a genuine-live case containing
   a non-execution post-end/month-end-labeled observation from finding 3. Without
   those, the tests accept both false positives and false negatives from the new
   gate.

7. **The remaining revisions are sound.** Reading a correctly defined
   `PriceData` execution-proof surface in Simulation is layer-consistent. The
   module-level enum/sentinel, frequency-independent final-boundary handling,
   signal-frame mark, no-look-ahead constraint, downstream shortfall/Trades
   behavior, complexity plan, and synchronized Files lists are all suitable.
   The acceptance criteria need the discriminator regressions above before they
   are complete.

NO-GO (the existing terminal-proof contract cannot distinguish a healthy live
edge from simultaneous historical exhaustion, and the all-ticker aggregation can
also suppress a genuine live mark because of non-execution post-end observations)

## Spec-review request #4 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period). This is a RE-REVIEW after a design change that folds
your re-review #3 (2026-08-20, NO-GO). The approach changed materially - draft v4:

- The discriminator is now REQUEST PROVENANCE, not data inference. Your finding 1
  proved the price data cannot separate a live edge from simultaneous historical
  exhaustion (identical datasets, all-None terminal_observations either way), so
  the terminal_observations gate is DROPPED entirely (this also moots your
  findings 3 and 5). New discriminator: a resolved `Model.open_run = (end_date >=
  today)`, computed at config resolution against an injectable reference `today`.
  Blank end_date (-> today) and explicit future end_date are open_run True; past
  end_date is open_run False. Your counterexample (all series exhausted,
  end_date 2026-05-31 in the past) is open_run False -> clips.
- The owner added a requirement: an explicit FUTURE end_date (e.g. a script run
  all year with --set end_date=2026-12-31) must behave live - book through the
  actual data edge and NOT flag the not-yet-reached future as a shortfall. So the
  spec now also suppresses the end-shortfall and reports the effective end
  undecorated when open_run (future-date reporting), and the End Date question is
  noted as the one Open question.
- Mark-to-market mechanics are otherwise as you approved in review #3 (finding 7):
  final-boundary-only substitution, no-successor branch via a module-level
  enum/sentinel, signal-frame mark, prior-endpoint-NaN gap safety, ~0% D/B
  terminal, uniform across frequencies.

Scrutinize especially:
- `open_run = end_date >= today` as the complete, correct discriminator across
  open-ended / future / past, and whether ">=" (vs ">") is right at the boundary
  (end_date exactly today).
- The single-comparison-point requirement: open_run must reflect the FINAL
  end_date after any `--set end_date=` override, against the same reference today
  used for the blank->today default. Check the actual override path in
  orchestrator.py (dataclasses.replace on resolved overrides) and model_store's
  self._today, and flag if the spec's recommended placement can still desync or
  double-reads date.today().
- The reporting change: suppressing end_shortfall and reporting the effective end
  undecorated for open_run - does this interact cleanly with the existing
  _window_shortfalls / format_effective_window / _build_summary_record paths and
  the per-run vs batch summary, and does it wrongly hide a REAL start-side or
  historical gap? Confirm only the end-side, only for open_run, is affected.
- Whether adding Model.open_run is the right contract home (vs deriving it
  elsewhere), and whether any existing consumer of Model or the summary is
  disturbed.
- Test sufficiency for the provenance gate: open-ended books; future books + no
  asterisk + data-edge End Date; past (incl all-exhausted) clips; --set override
  flips open_run; dark-ticker prior-endpoint safety; D/B and W-* both directions.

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

## Spec re-review #4 (Codex, 2026-08-20)

Findings:

1. **The request-provenance discriminator is sound, and `>=` is the right
   boundary.** Price data cannot distinguish current exhaustion from historical
   exhaustion, while the resolved request can. An `end_date` equal to the
   captured `today` is a live as-of run and should mark the current terminal
   position; future dates are likewise open, and past dates remain historical.
   The current Orchestrator already captures `self._today` once, passes that same
   value into `ModelStore`, and carries it into spawned workers
   (`orchestrator.py:124-138`, 161-187), so no second wall-clock read is needed.

2. **Blocking: adding `Model.open_run` silently exposes the derived flag as a
   user override.** `_partition_overrides` accepts every dataclass field via
   `{f.name for f in dataclasses.fields(model)}` (`orchestrator.py:1166-1175`).
   Without an explicit derived-field exclusion, `--set open_run=false` can defeat
   the provenance invariant, and an `open_run` value supplied alongside
   `end_date` can conflict with the required recomputation. The spec must require
   rejection of direct `open_run` overrides and a test for it. It should also
   name one shared finalizer/formula using the ModelStore's captured reference
   date, invoked after all `_apply_overrides` return paths; the current function
   has separate flat-only, TAA-only, and LBP return branches
   (`orchestrator.py:1254-1297`). Computing once during load and ad hoc again in
   only one override branch would still desynchronize the field.

3. **Blocking: the end-shortfall design contradicts its own dark-tail safety
   test.** The Reporting section and implementation step 4 say `open_run` makes
   `end_shortfall = False`, while test 5 requires an `open_run` with a genuinely
   dark held ticker to clip and retain `end_shortfall is True`. The existing code
   has two distinct inputs before combining them: the calendar-window comparison
   and `execution_clipped` (`simulation.py:213-216`). Only the not-yet-reached
   future-window component may be suppressed. A genuine execution clip must
   remain capable of setting the result flag, for example conceptually
   `execution_clipped or (window_end_shortfall and not model.open_run)`.
   `format_effective_window` must then decorate a true result shortfall even for
   an open run, and use the undecorated effective edge only when that flag is
   false. An unconditional `open_run` presentation override would hide the real
   gap that test 5 is intended to preserve.

4. **Blocking: the future-date Trades claim is false in current Analytics.** The
   report computes `is_partial = model.end_date < live_index[-1].date()`
   (`analytics.py:350-355`). With a requested 2026-12-31 end and an August data
   edge, that comparison is false, not true as draft v4 states. The final trade
   becomes `is_open=True`, `is_partial=False`, `as_of=None`, so test 9 cannot pass
   without an Analytics change. The spec must define partialness against the
   actual live/as-of edge for `open_run`, add `analytics.py` to scope and Files,
   and test both blank-today and explicit-future requests.

5. **Blocking under-scope: future requests still produce DATA GAP warnings and
   yellow Excel highlighting.** Market Data compares each universe ticker to
   `model.end_date` and emits trailing `CoverageGap` records
   (`market_data.py:697-708`, 798-818). For a December request run in August,
   every otherwise-current ticker is therefore reported short. Orchestrator logs
   each record as a warning (`orchestrator.py:585-602`), and the workbook colors
   the End Date yellow whenever any trailing gap exists
   (`excel.py:1721-1724`, 1638-1642), independently of `result.end_shortfall`.
   That does not satisfy the stated requirement that a future run silently use
   the available edge without treating the not-yet-reached future as a
   deficiency. The spec must define an open-run coverage horizon that stops at
   the current/data edge while still detecting a ticker that genuinely lags that
   edge, then include the Market Data/logging/highlighting files and tests, or
   explicitly narrow the user requirement and accept those warnings.

6. **The summary plumbing itself is centralized and can support the intended
   result once findings 3 and 5 are resolved.** `format_effective_window` feeds
   the per-run workbook and `_build_summary_record`, which in turn feeds stdout
   and batch output (`excel.py:833-852`, `orchestrator.py:1300-1342`). No separate
   batch calculation is needed. Add direct Presentation and summary-record tests
   for: healthy future run shows an undecorated effective edge; genuine
   open-run execution shortfall stays decorated; historical behavior and the
   start-side flag remain unchanged. Those test files are currently absent from
   draft v4's Files section.

7. **Blocking ambiguity: the blank-run End Date open question must be resolved
   before implementation.** The recommendation to show the ME effective label
   (for example 2026-08-31) differs from existing `signal_close`, which shows the
   plain requested date (for example today, 2026-08-19) when there is no
   shortfall. The spec still says to inspect and adjust this during
   implementation, but that is a user-facing semantic choice and conflicts with
   the earlier parity goal. Choose and pin the exact blank-run string in the spec
   and acceptance tests; do not leave it to implementation-time judgment.

8. **The remaining mechanics continue to be sound.** The module-level
   NaN-reason enum/sentinel, final-boundary-only signal-frame mark, prior-endpoint
   gap safety, historical provenance behavior, uniform frequency handling,
   no-look-ahead rule, and complexity plan are suitable once the blockers above
   are corrected.

NO-GO (protect the derived provenance flag from overrides, preserve genuine
open-run shortfalls, fix future-run Trades semantics and coverage diagnostics,
and resolve the exact End Date contract before implementation)

## Spec-review request #5 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period). This is a RE-REVIEW confirming your re-review #4
blockers (2026-08-20, NO-GO) folded cleanly. Your finding 1 (provenance sound,
`>=` correct) and finding 8 (mechanics sound) were confirmations. Changes in
draft v5:

- Finding 2 (open_run override leak): added one shared `_finalize_open_run(model,
  today)` applied at load AND on every `_apply_overrides` return path (the three
  branches at orchestrator.py:1254-1257/1280-1287/1289-1297, all wrapped by
  `_validate_trade_execution_override`), using the reference today already threaded
  (orchestrator.py:124-138, 161-187); and excluded `open_run` from the overridable
  flat fields in `_partition_overrides` (reject `--set open_run=...`), with a test.
- Finding 3 (shortfall contradiction): the result flag is now `execution_clipped
  or (window_end_shortfall and not model.open_run)` - only the future-window
  component is suppressed for open_run; a genuine execution clip still flags (the
  dark-tail test 5 now stays consistent).
- Finding 7 (End Date string, pinned not deferred): in format_effective_window -
  if end_shortfall decorate effective end; else if open_run show
  `min(model.end_date, effective_end)` undecorated (signal_close parity for blank,
  data edge for future); else show model.end_date. Removed the Open question.
- Finding 4 (Trades false for future): analytics.py is now in scope -
  `is_partial = model.open_run`, `as_of = last signal session`, replacing the
  `model.end_date < live_index[-1]` test; tested for blank AND future.
- Finding 5 (future coverage diagnostics): SPLIT OUT to #216 (open-run coverage
  horizon for DATA GAP warnings / yellow highlighting). This spec now explicitly
  scopes those OUT and documents the interim state (future runs book correctly and
  show an honest undecorated End Date, but still warn/highlight until #216).
- Finding 6: added presentation/summary-record tests (case 11) for the effective-
  edge, genuine-clip-decorated, blank-parity, and unchanged-start cases.

Scrutinize especially:
- That the shortfall formula and the End Date rule are mutually consistent and
  cover all four cases (blank open_run, future open_run, open_run genuine clip,
  historical) without hiding a real gap or a start-side flag.
- That the finalizer placement genuinely covers all override return paths and the
  `open_run` override rejection is complete (no LBP/TAA back door).
- That `is_partial = model.open_run` is exactly equivalent to the current test for
  all existing signal_close cases (so no signal_close regression) and correct for
  future next_close.
- That the #215 / #216 scope split is clean - nothing in #215 depends on the
  deferred coverage-horizon work, and the interim warn/highlight state is
  acceptable and correctly described.
- Test sufficiency across the new surface (analytics, presentation, orchestrator
  override protection, model_store resolution).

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

## Spec re-review #5 (Codex, 2026-08-20)

1. **Blocking: `is_partial = model.open_run` is not equivalent to the current
   Analytics predicate and regresses existing `signal_close` semantics.** The
   current contract is period-relative, not today-relative:
   `model.end_date < live_index[-1].date()` (`analytics.py:351` and
   `docs/layers/analytics.md`). In particular, the existing
   `test_partial_uses_model_end_date_not_last_daily_close` uses a historical
   intra-month end (`2021-05-14` against the `2021-05-31` ME label) and correctly
   asserts `is_partial=True`, `as_of=2021-05-14`. Its resolved `open_run` is
   False, so draft v5 would flip that established result to non-partial. The
   reverse counterexample also exists: when injected `today` is exactly the
   terminal ME label, the current predicate is False while `open_run` is True.
   Therefore the spec's “explicit end == today -> True” equivalence claim is
   false, and test 9's requirements that the historical case be non-partial and
   an existing `signal_close` test pass unchanged cannot both be implemented as
   written. Preserve the existing period-relative predicate and define a
   narrowly additive rule for the future/open `next_close` mark-to-market case
   (including the intended behavior when today is exactly a period boundary),
   then add regression cases for both the historical intra-period `signal_close`
   example and the exact-boundary-today example.

2. **The shortfall and End Date matrix is otherwise internally consistent.**
   `execution_clipped or (window_end_shortfall and not model.open_run)` suppresses
   only an unreached future window, while a genuine dark-tail execution clip
   remains flagged. Giving a true `end_shortfall` presentation precedence keeps
   that real gap decorated; healthy blank/future open runs use the undecorated
   effective edge; historical behavior and all start-side logic remain intact.

3. **The finalizer and override boundary are implementable as specified.** The
   Orchestrator captures one `today` and passes it to both the Model Store and
   workers. Applying a shared finalizer during hydration and around each of the
   three `_apply_overrides` returns recomputes from the final `end_date` on every
   successful path. Explicitly removing `open_run` from the dataclass-derived
   flat-field set closes the only applicable override path: the name is neither
   an LBP alias nor a scalar TAA alias. The rejection test should assert the
   derived-field-specific error rather than merely any unknown-key failure.

4. **The #215/#216 split is clean and accurately states the interim behavior.**
   Current coverage gaps only drive warnings and yellow Presentation styling;
   they do not control Simulation's execution sampling or tail booking. Thus
   #215 can produce the correct return, result shortfall, and displayed effective
   End Date while #216 later changes the warning/highlight horizon. The explicit
   interim acceptance language is sufficient.

5. **The remaining test surface is proportionate once finding 1 is corrected.**
   The Simulation cases cover provenance, no-successor versus real gaps, and
   ME/W-*/D/B behavior; the presentation matrix covers all four end states and
   unchanged start behavior; and the Model Store/orchestrator cases cover
   injected-today resolution, post-override recomputation, and override
   protection. No additional layer-boundary or guardrail conflict was found.

NO-GO (correct the Trades partialness rule and its contradictory tests before implementation)

## Spec-review request #6 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/215-fix-next-close-open-period/spec.md (on branch
fix/next-close-open-period). This is a RE-REVIEW confirming your re-review #5's
single blocker (2026-08-20, NO-GO, finding 1) folded cleanly. Your findings 2-5
were confirmations (shortfall/End-Date matrix, finalizer/override boundary, the
#215/#216 split, and test surface all sound) - unchanged. Change in draft v6:

- Trades partialness (finding 1): draft v5's wrong `is_partial = model.open_run`
  is replaced by a narrowly-additive, mode-aware rule that PRESERVES the existing
  period-relative predicate:
    period_partial = model.end_date < live_index[-1].date()   # existing, both modes
    open_partial   = model.open_run
                     and model.trade_execution == TRADE_EXECUTION_NEXT_CLOSE
                     and result.price_data.prices.index[-1].date() <= live_index[-1].date()
    is_partial     = period_partial or open_partial
  as_of stays prices.index[-1].date() if is_partial else None. The three-part
  open_partial guard: the next_close gate protects signal_close (including exact-
  boundary-today = non-partial, no regression); the data-edge check
  (prices.index[-1] <= live_index[-1]) distinguishes the marked open period from a
  dark-tail-CLIPPED terminal strict period (non-partial); open_run enables the
  future/blank next_close mark-to-market case.
- New regression tests (case 9): the historical intra-period signal_close case
  (2021-05-14 -> partial, as_of 2021-05-14, unchanged), exact-boundary-today for
  BOTH modes (signal_close non-partial; next_close partial), the future next_close
  case, and a dark-tail-clipped open_run next_close (terminal strict period ->
  non-partial). docs/layers/analytics.md added to Docs/Files for the predicate
  update.

Scrutinize especially:
- That the additive rule is exactly non-regressive for every existing signal_close
  case (re-check test_partial_uses_model_end_date_not_last_daily_close and any
  other analytics partial/as_of tests against the new expression), and correct for
  future/blank/exact-boundary next_close.
- That the data-edge guard `prices.index[-1] <= live_index[-1]` is the right
  discriminator for the dark-tail-clip case and cannot misfire (e.g. internal
  dead-period clips, W-*/D-B labels).
- Whether the exact-boundary-today next_close = partial choice is the intended
  semantics (next-close execution has not occurred on the boundary day).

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

## Spec re-review #6 (Codex, 2026-08-20)

1. **No blocking correctness gap remains in the Trades predicate.** For every
   `signal_close` run, the `trade_execution == TRADE_EXECUTION_NEXT_CLOSE` guard
   makes `open_partial` False, so `is_partial` reduces exactly to the existing
   `model.end_date < live_index[-1].date()` expression. That preserves both
   branches of `test_partial_uses_model_end_date_not_last_daily_close`: the
   completed `2021-05-31` case remains non-partial, while the historical
   intra-period `2021-05-14` case remains partial with the same as-of date. It
   also preserves all other existing Analytics partial/as-of assertions.

2. **The additive cases for `next_close` are correct.** Blank mid-period runs
   remain partial through the existing predicate and the new disjunct; future
   requests become partial through `open_partial`; and an exact-boundary-today
   run becomes partial only under `next_close`. The latter is the intended
   semantic distinction: the calendar signal period has ended, but the strict
   next-close execution has not happened, so the booked value is still a
   signal-close mark with a meaningful as-of date. The same boundary under
   `signal_close` remains fully realized and non-partial.

3. **The data-edge guard matches the current post-clipping contracts.** Trades
   are produced only for `ME`, so W-*/D/B label geometry cannot enter this
   predicate. For a booked terminal ME boundary, the bounded signal-frame maximum
   lies within that boundary, making `prices.index[-1] <= live_index[-1]` true.
   When `_clip_unexecutable_tail` or the trailing dead-zone clip removes the
   terminal period, `result.period_returns.index` ends at the prior ME label while
   the signal price frame still reaches into the later clipped period, making the
   guard false. Internal dead periods are retained and do not alter the terminal
   comparison. Combined with `open_run`, this does not relabel historical clips.

4. **The revised tests close the prior ambiguity.** Case 9 now pins the existing
   historical intra-period behavior, both exact-boundary modes, blank and future
   marked runs, and a genuinely clipped open run. The implementation should set
   `open_run` and `trade_execution` explicitly in these focused Analytics
   fixtures so the assertions exercise each conjunct rather than relying on the
   `Model` defaults. The added Analytics layer documentation is the correct place
   to record the expanded meaning of `is_partial`.

5. **Prior confirmations remain valid.** The shortfall/End-Date precedence,
   single finalizer and derived-field override protection, #215/#216 split, file
   scope, layer ownership, and remaining Simulation/presentation/integration test
   matrix remain coherent with the current code and repository guardrails.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-20)

Repo access assumed. The spec at issues/215-fix-next-close-open-period/spec.md is
the source of truth (Status: GO v6, approved review #6).

Suggested sequencing (the spec's Implementation section is authoritative):
1. contracts.py: add Model.open_run (derived/documented).
2. Resolution: one shared _finalize_open_run(model, today) using the already-
   threaded reference today, applied at load AND on every _apply_overrides return
   path (the three at orchestrator.py:1254-1257/1280-1287/1289-1297); exclude
   open_run from overridable flat fields in _partition_overrides (reject
   --set open_run=...).
3. simulation.py: open_run-gated final-boundary mark-to-market, distinguishing the
   "no successor session" NaN branch from the missing-price branch via a module-
   level enum/sentinel; end_shortfall = execution_clipped or (window_end_shortfall
   and not model.open_run).
4. excel.py format_effective_window End Date rule (decorate on genuine clip; else
   open_run -> min(end_date, effective_end) undecorated; else end_date).
5. analytics.py Trades: is_partial = period_partial or (open_run and next_close and
   prices.index[-1] <= live_index[-1]); as_of unchanged.
6. Docs: docs/layers/simulation.md step 3a, docs/layers/analytics.md is_partial,
   docs/DECISIONS.md addendum (newest-first, dated; do not edit prior entries).

Watch the two hard constraints: the CLAUDE.md execution-tail rule (the mark reads
the signal frame only, never the execution tail past the boundary; prices stay
bounded by end_date), and the xenon gate (max-absolute B, CC <= 10) - recheck
_compute_execution_period_prices and _execution_price_for_boundary after the
changes.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change (the spec lists cases 1-13, including the Analytics partialness
regressions - set open_run/trade_execution explicitly in those fixtures).

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
  (e.g. tassall TDM-Next-Close open-ended, and --set "end_date=2026-12-31", and a
  past --set end_date; confirm the open month books and the End Date is honest)
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch fix/next-close-open-period (already created; the
  issue folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-20)

Implemented issue #215 on `fix/next-close-open-period`:

- Added derived `Model.open_run`, finalized from the resolved end date and the
  one injected reference date at hydration and after every override path. Direct
  `open_run` overrides now fail with guidance to override `end_date` instead.
- Added reason-preserving strict execution sampling. Only an open run's final
  no-successor boundary is marked from the bounded signal-close frame; missing
  execution prices, missing prior endpoints, historical exhaustion, and genuine
  dark tails still clip.
- Split end-shortfall policy so an unreached future window is suppressed for an
  open run while a real execution clip remains flagged. Open-run End Date output
  now reports the honest effective edge without an asterisk, with genuine clips
  retaining precedence.
- Extended Model Trades partialness with the mode-aware open-next-close rule
  while preserving every existing signal-close and historical intra-period case.
- Updated Model Store, Simulation, Analytics, and Presentation layer docs plus a
  newest-first architectural decision entry.
- Added regression coverage for hydration and all override return paths,
  derived-field rejection, no-successor versus missing-price sampling,
  blank/future/historical and genuine-gap behavior, ME/W-*/D/B execution,
  signal-close parity, Trades exact-boundary semantics, effective-date display,
  summary propagation, and strategy-level integration.

Verification:

- Focused issue suite: `171 passed`.
- Full suite: `2092 passed, 1 skipped`.
- Ruff format check: `87 files already formatted`.
- Ruff check: clean.
- Strict mypy on `src/`: clean (`50 source files`).
- Xenon: clean at `--max-absolute B --max-modules B --max-average A`.
- Pip audit: `No known vulnerabilities found`.
- Real CLI, configured target `TDM-NC`:
  - open-ended: End Date `2026-08-20`, no asterisk, August booked;
  - `--set end_date=2026-12-31`: End Date `2026-08-31`, no asterisk; the
    expected #216 trailing coverage warnings remain;
  - `--set end_date=2026-07-31`: historical completed window remained fully
    executable and reported `2026-07-31` unchanged.

No push, PR, merge, or `main` operation performed. Unrelated pre-existing
config, spreadsheet, architecture, cheatsheet, and notes changes were preserved
and excluded from the issue commit.
