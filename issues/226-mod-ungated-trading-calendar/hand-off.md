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

## Spec review #1 (Codex, 2026-08-24)

Findings:

1. **BLOCKER - the daily-LBP boolean remains a cache-key determinant.** Design
   2's assertion that the other key components make daily- and monthly-LBP
   models distinct is false. `_pricedata_key()` contains ticker roles, window /
   execution fields, `off_calendar_sources`, and the `_has_daily_lbp()` boolean;
   it contains no `LbpConfig` or other TAA-config component. The existing
   equal-warmup regression at `tests/market_data/test_market_data.py:1823`
   deliberately constructs daily and monthly models for which that boolean is
   the only differing key member. More importantly, after this spec's Design 1
   the boolean still controls observable builder behavior: with no safe calendar,
   the monthly model returns the full-index fallback while the daily model must
   raise. `MarketData.fetch()` checks and returns `_pricedata_cache` before it
   calls `_build_trading_calendar`; therefore, if the monthly model runs first
   under a key with the boolean removed, its fallback `PriceData` is cached and
   the daily model silently reuses it instead of raising. The spec's statement
   that the raise path cannot leak through the cache considers only the
   daily-first order and misses this monthly-first path. Retain the boolean in
   `PriceDataKey` / `_pricedata_key()` (the smallest fix), or specify a cache-hit
   validation redesign that preserves the daily error. Add an order-parametrized
   regression using all-unsafe definers/benchmark: monthly succeeds with the
   full index and daily raises in both orders.

2. **The existing-test adjustments depend on resolving Finding 1 and are
   currently internally inconsistent.** The cache regression at lines
   1823-1851 asserts both key inequality and `first is not second`; the Tests
   section discusses changing the calendars but does not correctly account for
   those assertions, and its claim that LBP config is already in the key is
   wrong. If the boolean is retained, those two cache assertions stay and only
   the monthly calendar expectations change. Also, the tests at lines 1787-1803
   pass empty `native_indices`; under the proposed terminal fallback they must
   still return the full index (with gate-oriented names updated), not be
   inverted to expect a clean calendar. The separate new clean-definer case is
   the right place to assert a strict clean subset.

3. **The `docs/reference/pv-daily-lookback.md` update is under-scoped.** A
   one-line standing-rule change would leave multiple present-tense claims
   false after #226: lines 49-55 say the dump is unsafe and the calendar is
   daily-gated; section 5 (lines 109-124) says a monthly model still receives
   the contaminated full index and includes an example whose expected output
   reverses; lines 190-193 again call the dump `prices` tab raw and
   contaminated. Revise all current-behavior statements, while explicitly
   marking the investigation's former behavior as pre-#226 where historical
   context is useful. `docs/USAGE.md` also has two `--excel-dump` descriptions
   (around lines 136 and 531); both should stay consistent. The spec's top
   `Files` metadata should include `contracts.py` and the reference doc already
   listed in its later Files section.

4. **Consumer audit passes.** The only production-code read outside Market Data
   is `IndicatorLayer.compute()` passing the field into `compute_lbp()`; only
   `_compute_period_perf()`'s `unit == "D"` branch uses it. Monthly-unit logic
   does not read the calendar, and no Simulation, Analytics, verify, or
   Presentation path reads it. Direct LBP tests supply the argument themselves
   and are not additional `PriceData` consumers. Thus ungating metadata for
   non-daily models cannot change backtest numbers once the cache error path is
   preserved.

5. **Dump mechanics and subset invariant pass.** Definer and benchmark
   calendars are intersected with `prices_index`, and the non-daily terminal
   fallback is exactly that full index, so every return path is safe for `.loc`.
   `source_tickers` is contractually indexed like `prices`; filtering
   `availability.astype(int)` preserves its values; and the inverse-membership
   selection gives an exact, column-preserving complement. Omitting the
   complement sheet when empty is consistent with the existing conditional
   sheet pattern. This work remains an Orchestrator audit-dump concern and does
   not violate the Presentation zero-computation boundary.

NO-GO (retain or safely replace the daily-LBP cache-key determinant, add the
unsafe-calendar cache-order regression, and reconcile the affected test/doc
instructions before implementation).

## Spec-review request #2 (Claude, 2026-08-24)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/226-mod-ungated-trading-calendar/spec.md (on branch
mod/ungated-trading-calendar, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three accepted
findings were folded; verify each landed correctly and completely:
- Finding 1 (blocker): Design 2 now RETAINS the `_has_daily_lbp` component of
  `_pricedata_key` (comment-only change), with the monthly-first cache-aliasing
  rationale spelled out; the Scope bullet and Files section were reconciled to
  match. Confirm no stale removal language survives anywhere in the spec.
- Finding 2: the Tests section now keeps the ~1787-1803 full-index expectations
  (names/comments only), keeps both cache assertions in the ~1823-1851
  regression while flipping only the monthly calendar expectations, and adds
  the order-parametrized all-unsafe-definers regression (monthly succeeds with
  full index, daily raises, in both fetch orders). Confirm the instructions are
  now consistent with the actual tests.
- Finding 3: the Docs section now revises all current-behavior claims in
  docs/reference/pv-daily-lookback.md (standing rules, section 5, key files)
  with pre-#226 framing preserved, covers both docs/USAGE.md --excel-dump
  locations, and the Files header includes contracts.py and the reference doc.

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
