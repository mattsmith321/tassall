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
