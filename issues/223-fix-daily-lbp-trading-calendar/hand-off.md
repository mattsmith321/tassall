# Hand-off log - #223 daily-unit LBP trading calendar

## Spec-review request #1 (Claude, 2026-08-23)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/223-fix-daily-lbp-trading-calendar/spec.md (on branch
fix/daily-lbp-trading-calendar, its first commit).
Scrutinize especially:
- The same-index invariant in the daily branch. The spec computes
  `prices.reindex(trading_calendar).pct_change(N).reindex(prices.index,
  method="ffill")`. Confirm this preserves the "return the input index"
  contract of `_compute_period_perf`, keeps mixed-unit (e.g. `30D 6M`)
  accumulation aligned, and that the terminal `resample(...).last()` in
  `compute_lbp` reads the correct last-genuine-trading-day value and rank for
  both D/D/ME and D/D/W.
- The claim that the monthly-unit path is byte-for-byte unchanged and that the
  11-month `TDM-PV-DailyLBP` PV match cannot regress. Verify nothing in the
  threading of `trading_calendar` touches the `unit == "M"` branch.
- The whole-ticker exclusion and benchmark fallback. Is `native_indices`
  actually the right genuine-trading-day set to union (windowed, pre-join, pre
  foreign-ffill)? Is `source_tickers` reliable for the `.isin(...).any()`
  exclusion given it is itself foreign-row-ffilled? Does the benchmark fallback
  cover every empty-definer case (including possession-derived-from-offensive)?
- `off_calendar_sources` matching: the spec matches on the bare symbol (part
  after `|`) recorded in `source_tickers`. Flag any ambiguity (two sources, same
  symbol) or any case where `source_tickers` is None but an off-calendar source
  is present.
- Layer boundary: computing the calendar in Market Data (which must read ticker
  roles + the new Model field) vs the guardrail that Market Data is the data
  surface. Confirm this does not overstep.
- Complexity budget (xenon B, CC <= 10) for `_build_trading_calendar` and the
  daily branch.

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
