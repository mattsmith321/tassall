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
