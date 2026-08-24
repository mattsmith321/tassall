# Hand-off log - #226 ungated trading calendar / dump calendar view

## Spec-review request #1 (Claude, 2026-08-24)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/226-mod-ungated-trading-calendar/spec.md (on branch
mod/ungated-trading-calendar, its first commit).
Scrutinize especially:
- The fallback semantics in Design 1: for every model shape that runs today
  (including all-monthly/PV-source models and models whose definers are all
  off-calendar), confirm the new terminal branch reproduces today's effective
  behavior exactly - no model that currently runs may start raising
  TradingCalendarError, and daily-LBP models that raise today must still raise.
- The consumer audit in Design 4: `trading_calendar` changes value for
  non-daily models. Verify by searching the current code that the Indicator
  daily branch and the dump are the only readers; flag any other consumer
  (including tests, verify paths, and presentation) whose behavior would shift.
- The cache-key change in Design 2: confirm removing the `_has_daily_lbp`
  component from `_pricedata_key` cannot alias two models that would now
  receive different PriceData, and check the `PriceDataKey` type alias and any
  test constructing keys directly.
- Design 3 mechanics: row-filtering the four Market Data sheets to the calendar
  (calendar is a subset of the index by construction - confirm that invariant
  holds on every path, including the full-index fallback) and the
  `prices_off_calendar` complement tab, including the empty-omission rule and
  the `availability.astype(int)` interaction.
- The Tests section's line-number references to existing tests - confirm they
  point at the right cases and that the listed adjustments are complete (no
  other existing test encodes the gated behavior).
- Runtime-identical acceptance: confirm nothing in the change can alter any
  backtest number for any model.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
