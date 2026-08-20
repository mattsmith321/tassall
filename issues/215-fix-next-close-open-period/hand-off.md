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
