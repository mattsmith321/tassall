# Hand-off log: #357 Signals tab on tactical reports

## Spec-review request #1 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/357-feat-report-signals-tab/spec.md (on branch feat/report-signals-tab, its first commit).
Scrutinize especially:
- **The shared finished test (D1).** Is extracting
  `model.end_date < live_index[-1].date()` into `_terminal_period_finished`
  truly behaviour-neutral for `_compute_trades_report` in every case
  (`signal_close`, an open `next_close` run, a pinned historical `end_date`)?
  Is `model.end_date` the run date on an open run, as the spec assumes, and is
  there any case where the calendar test and the trades tab's `is_partial`
  would tell a reader different things on the same page?
- **Row mapping (D2).** `T` is the last label of `result.period_returns.index`
  and the signal rows are read from `decision_data` at `T` and at the label
  before it. Are those two indexes guaranteed to share their terminal label
  for a monthly TAA run, including warmup-truncated windows, a window-end
  shortfall, membership universes and the `next_close` execution tail? When
  could `T` be missing from the decision index, and is returning
  `signals=None` the right guard?
- **Is the row before `T` really what is held now?** Card 1 on an unfinished
  run claims the decision at the previous label produced the current holding.
  Check that against Allocation's `shift(1)`, `signal_period`, and
  `trade_execution = next_close`.
- **`prices_through` (D4).** The rule uses `price_data.trading_calendar`, not
  `prices.index`, because a non-trading row can be stamped on a month-end
  label (reproduced: `end_date=2026-10-31` with the inflation series gives a
  Saturday row and an all-NaN terminal decision row). Is the rule well defined
  for the first label, an empty calendar and that Saturday case, and does it
  give Nov 30 / Oct 30 / the last trading day in the D2 examples?
- **Facts versus the engine's records (D4).** `possession_winners` for the
  marks, `decisions["override_cause"]` and `offensive_screen["screened_out"]`
  for the loss screen and the fallback, `_canonicalize_holdings` for the
  holdings, and reuse of `_build_signal_context_table` for sorting and
  `is_selected`. Are these the right sources for an arbitrary row (not just
  the terminal one), are the frames always indexed by the decision labels, and
  is anything wrong about reading `awaiting` only for the row at `T`?
- **Sentences (D5).** For each row of the Step 1 and Step 2 tables, can the
  stated facts actually occur together, and is any reachable combination
  missing (for example `ABSOLUTE` offensive with no marked winner, a `BREADTH`
  offensive row, a membership fallback whose defensive table is empty, a
  duplicate-slot holding with unequal weights, `failed_held` on the screen)?
  Does each sentence say only what the engine recorded?
- **Zero computation.** D5 has `web.py` compare places with `1..k` to choose a
  sentence and format dates into month names. Say whether either crosses the
  Presentation rule, and whether anything else in D5 to D7 does.
- **`current_signal` and the workbook.** Confirm nothing in the design changes
  `CurrentModelSignal`, `SignalContextTable`, `SignalScoreRow` or any Excel
  output, and that removing `web._signal` and the `signal` payload key leaves
  no other reader.
- **Complexity.** `_report_results` is at 10. Does replacing the `signal`
  entry with `signals=_signals(trades)` really lower it, and can the D4 and D5
  work be written within the gate?
- **Tests.** Can each Analytics case be built with the existing helpers in
  `tests/analytics/test_analytics.py`? Any existing test that asserts the old
  payload key, the collapsed scores or `_signal` and is not listed?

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

## Spec review #1 (Codex, 2026-12-16)

Reviewed the spec against branch `feat/report-signals-tab` at `8cfa0b0`. Two in-memory runs through the existing bounded-execution Simulation fixture and a separate possession comparison exposed the following cases.

1. **D1 needs an as-of date for open signals.** Model Store sets `open_run` for any end date on or after today (`model_store.py`, `_finalize_open_run`). A blank date resolves to today, but an explicit future date survives. With a requested end of 2024-12-31, prices through March 15 and a March 31 live label, D1 returns finished. Specify how the report obtains its effective as-of date on an open run and test a future end date with observations mid-month. The proposed Boolean inversion itself preserves trade behavior for both execution modes and pinned runs. Keep the terminal-episode guard, `open_partial`, and the existing `as_of` assignment. An open next-close trade marked at signal close can legitimately show a partial return alongside a final signal. Preserve the owner's calendar-day rule for weekend month-ends.

2. **D2 can discard the newest decision and announce that an observed month has not started.** With historical next-close execution, an end date of 2024-03-31 and prices through March 29, the last decision was March 31 and the last live return was February 29. Simulation's `_clip_unexecutable_tail` removes the period with no successor close. D2 selects February as final and says March has not started. `_clip_dead_periods` can also remove trailing rows. Allocation preserves decision labels, so a surviving live label should exist in the decision index, but it can be an earlier member. The missing-label guard is reasonable for inconsistent inputs and does not catch this case. Specify which decision and price window the cards describe when those indexes diverge, and cover this actual clipped run. Warmup can put the preceding decision before the first live return. Allocation's one-period shift and `signal_period` support calling that decision the target for the holding period. Under next-close execution the fill occurs at a later session, so the decision alone cannot establish a fill.

3. **D4 needs per-row alignment for gaps and scores.** Market Data's `_detect_partial_last_row` records the price anchor in `CoverageGap.window_end`. Match that anchor to the signal month or a March gap can suppress a February pick after clipping. A nonempty indicator frame can also lack the requested label. In `indicators/lbp.py`, D/W lookbacks restrict scores to the canonical calendar before resampling. A different universe using M lookbacks can retain an additional month from the outer price index. Decisions already accommodates missing selection labels. Define the table and step output for a missing score row, and test distinct values at the two labels plus a missing label in one universe. Reading the last available row would silently display a different month's scores.

4. **D3-D5 conflate an empty calendar slice with a period that has not started.** Define the interval by the signal month, including its first eligible calendar observation, even when that is the only one. An empty calendar or a month without an observation also gives `prices_through=None` on a real decision row. D5 then claims the month has not started and refers to a final month that may be absent or have no signal. Distinguish the synthetic next card from missing observations, or use wording valid for both. Test a single unfinished row with no calendar and a finished row with no stance. The October 31 Saturday case correctly gives October 30 with a Friday observation, including when an inflation row is stamped Saturday. The November and December examples likewise depend on the last calendar observation in the selected month. Browser check 3 should require the date only where one exists.

5. **D5 can claim a comparison that Signals could not make.** With an asset score of 0.1 and a missing risk-free score, `_possession_comparison` returned defensive and marked neither ticker. “Nothing beats <rf>” implies a comparison took place. Use that sentence only with evidence such as a marked risk-free row. Provide stance-only wording when the comparison or optional winner frame is unavailable, and test final and provisional wording. A normal ABSOLUTE offensive row has a non-RF winner. BREADTH can be offensive and should retain all marked gate assets, including RF if configured in the gate. The Summary pointer also needs waiting text that makes sense without the scores displayed under the full card.

6. **Selection and screen records support the remaining sentences with qualifications.** Use the holdings component of `_canonicalize_holdings`, preserving display order and duplicate-slot weights (A, A, B displays as A 67%, B 33%). A membership fallback requires a defensive pick. A defensive row can carry an offensive screen audit without that screen having determined the holding. Gate the loss-screen sentence on the actual override cause as proposed. A `failed_held` slot can still be held, so retain wording limited to the names actually passed over. An empty pick warrants a statement about the selected universe only. The existing sorted context table and its selection flags are suitable when supplied the corresponding row.

7. **Scope, consumers and verification.** Formatting dates and selecting wording from supplied places and marks are presentation work. Keep rank, breadth and period calculations in Analytics. The legacy records and Excel writer can stay intact. The shipped Summary card is the old web payload reader. In addition to the direct serializer test, `tests/presentation/test_web.py:609` explicitly requires `payload["signal"]`. Its shared Excel fixture only sets `current_signal`, so supply the new fact record in the web test. The Analytics fixtures can be extended locally with a calendar, per-label winners and score rows, and the audit column (the default decisions frame has no columns). Check an empty trade list and a last episode ending before the terminal label. Measured complexities are 10 for `_report_results`, 7 for `_compute_trades_report`, and 8 for `_build_current_model_signal`. Moving the inline conditional into the serializer drops the first to 9. Small row, table and sentence helpers fit the stated gate. For workbook verification, compare the Model Trades sheet's cells and styles or freeze variable workbook metadata before comparing bytes. The whole suite and browser gates belong to implementation.

NO-GO (resolve the signal as-of date, clipped decision and gap alignment, missing per-universe rows, and unsupported date and risk-free comparison messages before implementation).

## Spec-review request #2 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/357-feat-report-signals-tab/spec.md (on branch feat/report-signals-tab, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #1 folded cleanly. The spec is now
draft v2. All seven findings were accepted; the Review log at the end of the
spec maps each to its outcome. What changed:
- **D1 (finding 1).** A period is now judged against an as-of date,
  `min(model.end_date, run_context.timestamp.date())`, by one helper
  `_period_finished(as_of, label)`. The owner approved applying it to the
  trades tab too, so `period_partial` changes for an open run with an explicit
  future end date and for nothing else. `_compute_trades_report` gains a
  keyword `as_of` that defaults to `model.end_date`. Check: is the run
  timestamp the right source for the run date (it is naive local
  `datetime.now()` in the Orchestrator and in `_resolve_run_context`, while
  the `RunContext` docstring says UTC; the spec corrects the docstring only)?
  Does any existing test or caller change behaviour under the default? Is
  there any other place that reads `model.end_date` as "now" and would then
  disagree with the two tabs?
- **D2 (finding 2).** `T` is now the last label of the decision index, not of
  `period_returns`, with your clipped `next_close` run as a worked row. Each
  tab applies the test to its own last period. Confirm the decision index's
  last label is always the period containing the last price row for a monthly
  TAA run, and say whether any decision-index tail could mislead the cards
  (trailing NaN rows, a label beyond the data).
- **D3 and D4 (findings 3 and 4).** `PeriodSignal` gains `is_started`. Every
  frame is read by label and a missing row contributes nothing. The period of
  a label is `(L - one period, L]`. `awaiting` is matched by the gap's
  `window_end`. Check the interval arithmetic with `to_offset("ME")` at a
  month-end label, and that `window_end` is what `_detect_partial_last_row`
  records for a partial gap in every case.
- **D5 (findings 4, 5, 6).** New title rows for a signal with no prices date;
  the message table is ordered with two not-started variants; "Nothing beats
  <rf>" now needs a marked risk-free row; `BREADTH` keeps every marked row;
  the empty-pick sentence names the stance's universe; the loss-screen
  sentence also requires an offensive stance; a step can have no table; the
  Summary line has its own table that does not refer to scores. Check each
  table is exhaustive and that "first matching row applies" gives one answer
  for every reachable combination.
- **D6.** `steps[].table` can be `None`; with no message there are always two
  steps.
- **Tests (finding 7 and the rest).** Regrouped under D1, D2 and D4 with the
  cases you named: a future end date mid-month, the clipped run, distinct
  values at two labels, a missing label in one universe, a single unfinished
  row with no calendar, a finished row with no stance, a missing risk-free
  score, `BREADTH` offensive with the risk-free asset in the gate, an empty
  trade list, a last episode ending before the terminal label, and the second
  `payload["signal"]` test. Workbook verification compares the Model Trades
  sheet's cells and styles.
- **Constraints and Deferred.** "No change to existing outputs" now carries
  the one D1 exception. Deferred notes that the workbook's current signal
  still reads each universe's last score row.
Also say whether the fold introduced any inconsistency between D1 to D7, the
Tests and the Constraints.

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
