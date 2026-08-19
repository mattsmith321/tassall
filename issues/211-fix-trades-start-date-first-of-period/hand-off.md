# Hand-off log - #211 fix: Trades tab Start Date first-of-period

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/211-fix-trades-start-date-first-of-period/spec.md (on
branch fix/trades-start-date-first-of-period, its first commit).
Scrutinize especially:
- The core derivation: confirm `episode_index[0].date().replace(day=1)` is
  correct for the monthly-gated surface - i.e. `episode_index[0]` is guaranteed a
  month-end timestamp (via `_compute_gated_trades_report`'s `trading_frequency ==
  "ME"` gate and the ME resampling upstream), so `replace(day=1)` always yields the
  intended first-of-month and never a mid-month date. Flag any path where an
  episode's first period could be non-month-end.
- Equivalence claim: confirm `replace(day=1)` is provably identical to the general
  rule `(period-end immediately preceding the first held period) + 1 calendar day`
  under monthly, and that basing the shipped code on `replace(day=1)` (not the
  general rule) is the right call given the surface gate and the guardrail against
  building deferred (weekly) features.
- Contract semantics: confirm the `start_date` change (period-end label -> first
  calendar day of the holding period) does not break any other consumer of
  `ModelTrade.start_date`. Grep suggests only Analytics (producer), Presentation
  (`excel.py` write-through), and tests consume it - verify nothing else (the open
  trade / current-signal surfaces, batch/excel-results paths) relies on
  `start_date` being a real trading day or equal to `end_date`.
- Presentation guardrail: confirm the derivation genuinely stays in Analytics and
  that Presentation still does zero computation (writes the supplied `start_date`
  through), so the fix does not smuggle a calculation into `excel.py`.
- `trade_execution` decoupling: confirm the spec's decision to keep `start_date`
  period-based (independent of `signal_close` / `next_close`) is consistent with
  the CLAUDE.md `trade_execution` guardrail, and that the documented `next_close`
  limitation (label precedes the actual fill) is the right thing to accept rather
  than fix here.
- Test adequacy: confirm the updated + added assertions in
  `test_live_window_segmentation_dates_and_returns` (multi-period start becomes
  `2021-01-01`; single-period VEU episode reads `2021-03-01 -> 2021-03-31` with
  `start_date != end_date`) actually guard the defect, and that `end_date`,
  `duration`, and returns are asserted unchanged. Flag any other test in the suite
  that encodes the old `start_date == episode_index[0]` behavior and would break or
  need updating (e.g. Presentation fixtures, batch/excel-results round-trips).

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
