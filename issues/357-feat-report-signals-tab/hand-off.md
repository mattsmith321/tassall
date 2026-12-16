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

## Spec review #2 (Codex, 2026-12-16)

Reviewed draft v2 at `3145fd5` on `feat/report-signals-tab`. The switch to the decision index fixes the clipped March next-close example. One distinction still matters for publication: a missing decision row establishes what the model reported, but cannot establish when a month started trading.

1. **Blocking: D2/D5 can describe a month that has already ended as “not started.”** I ran Indicator, Signal and Decision on the existing April 2020 price fixture with an additional May 31 CPI-only row and a May 31 as-of date. With a daily-unit possession lookback the last canonical observation was April 17, the last possession decision was April 30 (offensive), and both selection frames extended through May 31. D2 therefore creates a May card titled “Provisional until May 2020 is finished” and says May has not started trading, on May 31. With the daily lookback on the offensive universe instead, the same inputs gave a May 31 possession label with NaN stance. The latter is the intended “No signal is available” case. The decision index follows the possession score grid, not necessarily the month of the last outer price row. An ME label can also legitimately postdate the last observation within its own month. Keep the decision-row lookup. For a synthetic card, describe the absence of a decision in this run, or distinguish a genuinely upcoming month from one already reached by the as-of date. Make the subtitle consistent and cover both configurations and a stale run. This needs no change to the engine's decisions or calendar.

2. **D5 also needs to check whether the final pick is publishable.** A partial gap can coexist with a recorded offensive or defensive stance. At month-end the final card correctly suppresses the pick and the Summary says it is waiting for prices. The synthetic current card nevertheless says the final month's “signals are the latest” because it checks only for a stance. Use the latest-signal sentence only when the final card can actually show its decision, or use the same factual no-row message for either case. Add a web case with a final stance, nonempty `awaiting`, and a synthetic current card.

3. **D1's clock and compatibility.** The normal Orchestrator and the Analytics fallback both call naive local `datetime.now()`. The Orchestrator does so after Simulation, immediately before Analytics, so the docstring should identify that instant as well as correcting “UTC.” The clock fits the stated report-time rule. Model Store separately freezes `today` at construction and supports an injected date, including in batch workers. A replay or midnight crossing can therefore give different dates for open-run classification and report time. The cap does not change an ordinary historical run. Direct two-argument callers retain the existing trade fields when the default resolves to `model.end_date`. Pass the resolved date through `_compute_gated_trades_report` and include one test through `AnalyticsLayer.compute` with an explicit context to catch a missing forwarding argument. Market Data still uses the configured end as a fetch bound, and Simulation uses it for requested-window shortfalls. Neither is another trade-partial calculation. The approved correction changes `is_partial` and potentially the displayed price date, while `is_open` stays true; open next-close trades can already be partial under the old rule.

4. **D1 caps the completion test only.** Market Data windows prices to the requested end, and monthly-native source normalization can stamp an observation at month-end. On an explicit future-end run such a calendar stamp can be later than the report timestamp. D4 takes the last calendar date in the period, so “Current data (as of <day>)” can print a date later than the run. Define the wording when the available row is a period stamp ahead of the report date, and test it. Simply capping the printed date while presenting scores derived from later rows would misstate their basis. No change to historical price handling is needed to describe this accurately.

5. **D3-D7 checks.** Verified that subtracting `to_offset("ME")` gives February 29 for March 31, 2024, and September 30 for October 31, 2026. The open lower bound handles the first observation correctly. The only Market Data producer of a partial gap sets `window_end=anchor.date()` even when the individual ticker lacks observations. The revised gap attribution, missing-table behavior, RF evidence, breadth marks, selection wording and Summary precedence are consistent with the recorded facts. D6 can represent both a sentence without a table and score tables with a waiting message. D7 should explicitly render those tables after the message. For a BREADTH fallback with count or threshold one, apply the same singular/plural rule as the ordinary BREADTH row. Date formatting and sentence selection stay in Presentation. D7's “Show all <n>” needs either permission to display the supplied row array's length or a supplied count if “no counting” is literal.

6. **Acceptance criteria.** Browser check 6 needs a month-end on or before the run date with a corresponding decision row; a future month-end is now the D1 counterexample. Scope's blanket Excel exclusion should cross-reference the approved exception: Excel renders the same trade object's partial end and as-of date. The unchanged cells/styles check is appropriate for the ordinary TDM run. The design otherwise preserves the legacy workbook signal and requires no new layer dependency.

NO-GO (revise synthetic-card wording for a stale or withheld decision, specify how to describe a price stamp later than the report date, and cover those cases).

## Spec-review request #3 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/357-feat-report-signals-tab/spec.md (on branch feat/report-signals-tab, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #2 folded cleanly. The spec is now
draft v3. All six findings were accepted; the Review log maps each to its
outcome. What changed:
- **The period with no decision row (finding 1, blocking).** D2 gains your
  May 31 example and states that a missing row says what the run reported,
  not when a month started. D3 adds `PeriodSignal.is_upcoming`; D4 sets it to
  `as_of <= T.date()` on the no-row signal and `False` on every real row. D5
  now has two messages: "<S> has not started." when upcoming, and "This run
  has no signal for <S> yet." otherwise, and the no-row card that is not
  upcoming has no "Provisional until" line. Check that `as_of <= T.date()` is
  exactly "the period after T begins after the as-of date" for `ME`, that the
  two messages cover your daily-lookback-on-possession case and a stale run
  truthfully, and that no remaining text asserts trading activity.
- **"The latest" sentence (finding 2).** It is appended to either no-row
  message only when the final signal exists, has a stance and has an empty
  `awaiting`.
- **Clock and forwarding (finding 3).** D1 names the instant the timestamp is
  taken, records the Model Store `today` difference as accepted, and forwards
  `as_of` through `_compute_gated_trades_report`. Tests add one case through
  `AnalyticsLayer.compute` with an explicit `RunContext`.
- **A period stamp later than the run (finding 4).** D3 adds
  `PeriodSignal.prices_ahead`; D4 sets it when `prices_through > as_of` and
  never caps the date; D5 titles it "Current data (stamped <day>) for <N>".
  Say whether "stamped" describes the basis of the scores accurately, and
  whether the claim "a final signal cannot have `prices_ahead`" holds.
- **Smaller folds (findings 5 and 6).** D7 renders the waiting tables after
  the message and may show the rows array's length in "Show all <n>"; the
  breadth fallback sentence follows the singular and plural rule; browser
  check 6 uses a past month-end with a decision row; Scope cross-references
  the D1 exception for the workbook.
- **Tests.** New cases: as-of equal to `T` (upcoming), a stale run, the two
  April 2020 configurations through the real Indicator, Signal and Decision
  layers, `prices_ahead`, the waiting final beside a no-row current card, the
  "stamped" title and the empty line under a no-row card that is not upcoming.
  Say whether the two real-layer cases are buildable from the existing
  fixtures as described.
Also say whether the new facts (`is_upcoming`, `prices_ahead`) leave any D5
table with two matching rows or none, and whether the fold introduced any
inconsistency.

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

## Spec review #3 (Codex, 2026-12-16)

Reviewed draft v3 at `2656ac8` on `feat/report-signals-tab`. The stale-month and withheld-pick cases from review #2 are resolved. One date-selection rule still conflicts with the definition of a final signal.

1. **Blocking: D2 can label an unfinished month final.** When the last decision label `T` is unfinished, D2 takes its predecessor `P` as final without testing `P`. The supported Analytics entry point accepts a dated `RunContext`, and Market Data bounds input by the requested end. Neither guarantees that the last input month is the report month. I ran the existing April 2020 fixture through Analytics with a March 15 context. The last decision was April 30, its predecessor was March 31, and the predecessor's last canonical price was March 31. D2 selects that March decision as final with `prices_ahead=True`. The fixture's existing January 1 context also produces the counterexample. The implication D5 relies on holds only after Analytics establishes `prices_through <= period_end <= as_of` for each final card. For the Signals tab, select the latest decision label no later than the end of the as-of month before applying the D2 rules, and specify the empty case if all labels are later. This preserves the permitted same-month stamp. Add a regression with March 15 as-of and decisions through April: February is final, March is provisional, and April supplies neither card. The trade records and Excel signal need no change for this correction.

2. **D3-D5 correctly distinguish the two no-row cases.** For ME the next period begins on the calendar day after `T`. On the synthetic branch `as_of >= T.date()` already holds, so `as_of <= T.date()` means equality. With April 30 as the last decision, May is upcoming on April 30, and has already begun on May 1 and May 31. The stale card's factual message and empty subtitle work for a longer shortfall too. The latest-signal suffix now requires a final decision the card actually displays, including an empty waiting list. The rendered wording makes no claim about exchange activity.

3. **D5 has one overlapping title predicate.** A started current card with `prices_ahead=True` matches both “with a prices date” and “prices_ahead.” The prose and test specify the stamped title, so the intended output is clear. Qualify the ordinary “as of” row with `not prices_ahead`. “Stamped” accurately names the recorded calendar date without promising that each asset traded or was observed on that day. A missing date implies `prices_ahead=False`. The other titles cover the reachable states. Ordered message rows give the no-row and waiting cases their intended priority over a missing stance. The new flags do not affect the step or Summary fallbacks.

4. **Fixtures, scope and verification.** I reran both configurations using `_make_metric_neutrality_case("signal_close")` from `tests/indicators/test_lbp.py`, extending the outer price index with May 31, marking only CPI available there and leaving the canonical calendar through April 17. The real Indicator, Signal and Decision layers produced April 30/offensive with a daily possession lookback and May 31/NaN with a daily offensive lookback. Both proposed tests are buildable. The spec now forwards the clock through the gated Analytics entry point, covers the waiting final next to a no-row card, and gives D7 explicit instructions for waiting tables and display row counts. The BREADTH wording, historical browser check and workbook exception agree with the revised rules. The date correction in finding 1 belongs in Analytics and fits the existing scope and layer boundaries.

NO-GO (D2 must select the final and provisional decision months relative to the report date when input includes later months).

## Spec-review request #4 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/357-feat-report-signals-tab/spec.md (on branch feat/report-signals-tab, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #3 folded cleanly. The spec is now
draft v4. Both findings were accepted; the Review log maps each to its
outcome. What changed, and nothing else:
- **D2 (finding 1, blocking).** The Signals tab now considers only decision
  labels on or before the as-of period's label,
  `to_offset(model.trading_frequency).rollforward(pd.Timestamp(as_of))`, then
  applies the existing rules to the last eligible label `T` and its eligible
  predecessor `P`. No eligible label gives `signals = None`. A March 15 row is
  added to the worked table, and the invariant
  `prices_through <= period_end <= as_of` for a final signal is stated. Check
  that `rollforward` on an `ME` offset returns the month-end for a mid-month
  date and the same day for a month-end date, that the rule leaves every other
  row of the worked table unchanged, and that the invariant now holds for
  both branches of D2.
- **D5 (finding 3).** The "as of" title row is qualified with "not
  `prices_ahead`", and the note under the titles table now rests the
  final-signal claim on D2.
- **Tests.** A regression through `AnalyticsLayer.compute` with a `RunContext`
  dated March 15 on the April 2020 fixture, the all-labels-later case, and an
  assertion of the invariant on every final signal built.
Also say whether this last fold introduced any inconsistency elsewhere in the
spec.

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

## Spec review #4 (Codex, 2026-12-16)

Reviewed draft v4 at `f332074` on `feat/report-signals-tab`. Both findings from review #3 are resolved.

1. **D2 selects the correct months.** I checked all seven worked rows with the installed pandas ME offset. March 15 rolls forward to March 31, and a month-end rolls to itself, including Saturday October 31. On the April 2020 fixture, I passed a March 15 context through the existing Analytics entry point and applied the proposed selection rule to its decision index in memory. The input ended April 30. The final decision was February 29 with prices through February 28, and the provisional decision was March 31. Restricting the input to labels after the cutoff left no eligible row. The six earlier worked examples retained their specified outcomes.

2. **The final-date guarantee holds in both branches.** When the last eligible label is finished, it is itself on or before the as-of date. When it is unfinished, it must be the month-end of the as-of month, so any strictly earlier ME label is already finished. If no predecessor exists there is no final card with a decision. D4 bounds any available price date by its own period end. Thus every final decision has `period_end <= as_of` and, when present, `prices_through <= period_end`. D5 now has distinct titles for a started current card with an ordinary date, a date stamped ahead, or no date.

3. **Nonblocking wording in D1 and Scope.** D1 still says the tabs' last periods can differ only when Simulation clips the live tail. They can also differ when D2 filters later decision months: in the March fixture the last live return was April 30 while the last eligible signal label was March 31. Read D1's “last decision label” as “last eligible decision label.” Likewise, Scope's monthly-report tab statement is subject to D2/D7: with no eligible label the trades report can exist while the Signals tab is absent. D2, D6, D7 and the tests already specify the behavior in both cases.

4. **Acceptance and boundaries.** In the March regression, exclude April decision facts from both cards while keeping April as the March decision's target month. The specified tests cover the earlier blocker, the empty selection and the final-date invariant. The filter stays in Analytics, applies only to the site signal records, and leaves the trade list and legacy workbook signal on their specified paths. No implementation or additional scope decision is needed to finish this review.

GO (ready to implement as specced).

## Implement request (Claude, 2026-12-16)

Repo access assumed. The spec at issues/357-feat-report-signals-tab/spec.md is the source of truth.
The spec is GO v5: review #4's two wording notes are folded (see its Review
log), with no design change since the draft you approved.
Emphasis for this implementation:
- Order: `contracts.py` (D3), then Analytics. Do D1 first and get the
  existing trades tests green before adding anything else, then D2 and D4,
  then `web.py` (D5, D6), then the page (D7, D8).
- D1 is the only permitted change to existing outputs, and only for a run
  whose end date is in the future. For every other run the trades list, the
  workbook, the console and the summary CSV must be identical to `main`.
- D2: select the eligible decision labels first (on or before the as-of
  period's label), then apply the table. Take `T` from the decision index,
  never from `period_returns`.
- D4: read every frame by label. Never use the last row or the row before it.
  A frame with no row at the label contributes nothing.
- Do not modify `_build_current_model_signal`, `CurrentModelSignal`,
  `SignalContextTable`, `SignalScoreRow` or any Excel code. Reuse
  `_build_signal_context_table` for sorting and selection flags.
- D5: every title, line and sentence is composed in `web.py` and tested
  there. Each D5 table is ordered: the first matching row applies. `site.js`
  renders strings and tables and decides nothing about wording.
- The page computes nothing. Places and marks come from the data; the only
  count the page may show is the length of a supplied rows array.
- Complexity: `_report_results` is at 10 and drops to 9 when the inline
  conditional moves into `_signals`. Keep every new function at 10 or less.
- `signals-mock.html` in the issue folder is the styling and layout
  reference. Do not edit it. Move its `#357 mock` CSS block into `site.css`
  without `.mocknote`. Where the mock's wording differs from D5, D5 wins.
- `site.js` keeps its existing style: camelCase helpers, `var`, no build
  step.
- The browser checks in the spec's Tests section are run by Claude at review.
  If you can drive headless Edge, report what you saw; do not commit any
  scratch pages.
- Docs listed in the spec's Docs section are part of this change, including
  the `RunContext` docstring. The decision-log entry is not; Claude writes it
  at close.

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
- Work on the existing branch feat/report-signals-tab (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-12-16)

Implemented GO v5 on `feat/report-signals-tab`. Monthly tactical reports now link from Summary to a Signals tab with final and provisional decisions, their target months, price dates, possession and selection explanations, and ranked score tables. Analytics selects eligible decision labels as of the report month and reads each score, holding, mark and audit at the corresponding label. A missing row, missing stance, incomplete price field and future period stamp have distinct presentations. Model Trades uses the capped report date for the approved future-end correction. The workbook continues to read its existing current-signal record.

Updated the contracts, Analytics, report presenter, site assets, tests, usage guide and both layer guides. The D1 change passed the 24 existing trades tests before work on the signal builder. Regression coverage includes the March 15 replay, real mixed-lookback score grids, the historical next-close clip, gap attribution, duplicate holdings, missing tables, breadth and risk-free evidence, and final/provisional wording.

Verification on Windows:

- Full project suite: 2,835 passed, one skipped (POSIX file-mode bits), six warnings. Utility suite: 28 passed.
- Ruff format and lint passed. Mypy passed on 49 source files. Xenon passed with max absolute B, max module B and average A. Radon measured `_report_results` at 9. The locked-requirements pip-audit found no known vulnerabilities.
- Both ordinary TDM and TDM with Excel output matched the pre-change console summary, including final balance 4,494 and CAGR 0.0838. Compared the pre-change and post-change TDM workbooks: all 486 worksheet positions in the Model Trades surface (worksheet name `Trades`) matched in value, data type, style and number format.
- Engine-root publish exited 0 and built 11 local reports. Headless Edge opened every report in wide/light and narrow/dark configurations. Six monthly tactical reports had the Signals tab immediately after Summary. The Summary link selected it, cards switched from side by side to stacked, marked rows stayed visible, and expand controls revealed the remaining rows. The pinned December 2003 Universe-Demo report showed January as upcoming. No browser script exceptions were observed.

## Implementation review (Claude, 2026-12-16)

Reviewed `f2e06e1` against spec GO v5. Outcome: ready to merge after two small
fixes made at review.

**Fixes made at review.**
- **"Has not started" is now only said of a live run.** The engine's own
  `Universe-Demo` example, pinned to `end_date: 2003-12-31`, rendered
  "January 2004 has not started." in a report built in December 2026. The
  implementation followed the spec; the spec defined "upcoming" against the
  as-of date, which for a pinned run is its end date. `is_upcoming` now also
  requires `model.open_run`, and the other message drops "yet" to read "This
  run has no signal for <S>.". Analytics, the presenter, the contract comment,
  three tests, the Analytics layer doc and the spec (D2, D3, D4, D5, Tests,
  Review log) are updated.
- **The "Show all <n>" control** was an unstyled browser button. It now has a
  class and reads as a link (`site.js`, `site.css`).

**Independent checks.**
- Full suite 2863 passed, 1 skipped (includes `utilities/tests`), before and
  after the fixes. Ruff format and lint, strict mypy (49 files), xenon and
  pip-audit clean.
- Existing outputs unchanged: for TDM, ADM, ADM-MB, BAA-Aggressive,
  BAA-Balanced, Universe-Demo, TDM-W and SPY, the metrics, the last trades,
  the trade count and `current_signal` printed from this branch are identical
  to the same run on main's source (`git archive main`), with a fixed
  `RunContext`. `excel.py`, `cli.py` and `orchestrator.py` are untouched.
- Engine-root `tassall --publish` exit 0, 11 reports.

**Browser checks (headless Edge, spec Tests 1 to 8).**
- Check 1: the six monthly tactical reports have Signals directly after
  Summary. The weekly model, the benchmarks and the fixed portfolio have none.
- Check 2: side by side at full width, stacked at 670px, on every report.
- Check 3, TDM on the run date: "November 2026 signals for December 2026",
  "Final. Prices through Nov 30, 2026.", "Hold VEU for December 2026", "SPY
  beats BIL, so the model is offensive.", "VEU has the best score, so the
  model holds VEU."; and "Current data (as of Dec 16, 2026) for January
  2027", "Provisional until December 2026 is finished.", "Leaning to BND for
  January 2027", "Nothing beats BIL, so the model would be defensive.". The
  scores match the mock. ADM, BAA-Aggressive (breadth wording, singular and
  plural) and Universe-Demo (five winners named) also read correctly.
- Check 4: marked rows carry the wash colour and their tag, including on
  even rows, in light and dark.
- Check 5, on a synthetic 30-row table with marks at places 1, 2 and 14: rows
  1 to 10 and 14 are shown, "Show all 30" reveals all 30 and then hides
  itself; the dimmed table shows 10 of 15.
- Check 6: publishing with `end_date=2026-11-30` shows November as final and
  "This run has no signal for December 2026. The November 2026 signals are
  the latest." on the second card. After the fix above a pinned run cannot
  show "has not started"; that wording is covered by the unit tests.
- Check 7: the Summary card shows "Holding ...", the final-signal line and
  the link; the link opens the Signals tab; no collapsed scores remain.
- Check 8: no script error on any of the 11 reports, light and dark.

**Diff review.** Analytics follows D1, D2 and D4: eligible labels first, the
decision index for `T`, every frame read by label, gaps matched by
`window_end`, `_build_current_model_signal` untouched. `web.py` composes all
text and its tables are ordered as D5 requires. The page computes nothing
beyond the permitted row count.

**Differences from the mock, left as they are.** The mock set the holding in
the banner and the key word of each sentence in bold. The spec carries these
as plain strings and the page shows them without bold.

**Not covered here.** A real (non-headless) browser; the owner's catalog,
including models with 100 to 200 names, the loss screen and rank weighting,
none of which exist in the engine's examples (they are covered by unit tests
only); a real last-calendar-day run.
