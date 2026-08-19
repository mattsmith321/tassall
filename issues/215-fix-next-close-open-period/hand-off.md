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
