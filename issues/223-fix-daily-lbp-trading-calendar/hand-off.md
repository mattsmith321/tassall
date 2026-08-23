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

## Spec review #1 (Codex, 2026-08-23)

- Blocking - `off_calendar_sources` is a new determinant of assembled
  `PriceData`, but the spec does not add it to `_pricedata_key` / `PriceDataKey`.
  The current batch memo reuses `PriceData` across models with identical ticker
  roles, dates, frequencies, and execution settings. Two such models with
  different exclusion lists would therefore reuse the first model's
  `trading_calendar`. Add the field to the cache key and add it to the existing
  per-determinant cache-miss regression.
- Blocking - the proposed `SOURCE|SYMBOL` contract cannot be implemented
  reliably from the current `source_tickers` surface. That frame records only
  bare symbols, so `YF|X` and `FRED|X` are indistinguishable and either token
  excludes both. More seriously, `source_tickers` is deliberately `None` when
  every contributed provenance value equals the canonical column name. A
  same-symbol, different-source backfill such as `PV|GLD>YF|GLD`, or a directly
  configured off-calendar primary, can therefore contain an off-calendar
  source while providing no provenance frame to match. Carry source-qualified
  provenance, validate and document a narrower globally-unique bare-symbol
  contract, or otherwise define these cases explicitly; add collision and
  absent-provenance acceptance coverage.
- Blocking - the benchmark fallback is not guaranteed to define a clean
  calendar. Current model validation requires a benchmark configuration but
  does not constrain its source, calendar, or identity; `benchmark_ticker` may
  be the same ticker as the sole excluded risk asset or may itself have an
  off-calendar chain. In either case the fallback restores the polluted native
  index and the stated fix is ineffective. Define a safe fallback invariant
  (with validation or fail-fast behavior if necessary) and test the
  same-as-excluded-definer and off-calendar-benchmark cases. Empty possession
  derived from offensive is otherwise covered because offensive tickers are
  already definers.
- Blocking under-scoping - `compute_lbp` currently receives only the price
  DataFrame. Supplying the new `PriceData.trading_calendar` requires changing
  `Indicator.compute` in `src/tassall/indicators/indicators.py`, but that file is
  absent from both the implementation tiers and the Files list. Add the call
  site and its verification scope explicitly.
- The proposed daily calculation does preserve `_compute_period_perf`'s
  same-index contract: both daily and monthly results land back on
  `compute_prices.index`, so mixed-unit accumulation remains aligned. Because
  every daily column is forward-filled from one sorted clean calendar, the
  rank on an injected terminal row is the last genuine-calendar rank, and the
  final `resample(...).last()` reads that value for both ME and W-FRI. This
  relies on a non-empty, sorted, unique calendar that is a subset of the input
  index, as the contract tests require.
- The existing local `native_indices` is the appropriate pre-join,
  pre-foreign-fill date-label set for a surviving source calendar. For a
  different-symbol backfill offender, aggregate
  `source_tickers[ticker].isin(...).any()` is also stable despite foreign-row
  forward fill: filling may repeat an offender symbol but does not remove its
  genuine contributing row. The provenance limitations above remain.
- The layer boundary is sound. Market Data already owns native observations,
  provenance, ticker roles used for data assembly, and the output contract;
  emitting calendar metadata is not Indicator resampling or signal
  computation. Indicator should only consume it.
- The monthly `unit == "M"` branch can remain behaviorally unchanged while the
  argument is threaded past it. The proposed "byte-identical before and after"
  test needs a concrete oracle: for example, assert identical monthly-unit
  output for materially different valid `trading_calendar` arguments and keep
  the existing fixed PV-shaped expected values. Merely running a shaped model
  after the change cannot prove equivalence to the old implementation.
- `_parse_str_list_optional` returns `list[str] | None`, not `list[str]`.
  Specify the `or []` normalization (or use `_parse_str_list`) so an absent key
  meets the promised empty-list Model contract, and test the genuinely absent
  key rather than only the seeded repository defaults.
- The calendar builder and the new daily branch can remain within CC 10 with a
  small extraction; no layer or complexity conflict is inherent in the design.

NO-GO - resolve the cache-key omission, provenance/config mismatch, unsafe
benchmark fallback, and missing Indicator call-site scope before implementation.

## Spec-review request #2 (Claude, 2026-08-23)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/223-fix-daily-lbp-trading-calendar/spec.md (on branch
fix/daily-lbp-trading-calendar). This is a RE-REVIEW: confirm your review #1
findings folded cleanly. All four blockers plus the two accepted non-blockers
were accepted; the changes are:
- Blocking cache-key: `off_calendar_sources` added to `_pricedata_key` /
  `PriceDataKey`, with a cache-miss regression (Design "Batch cache key",
  Implementation tier 2, Tests "Cache-key determinant").
- Blocking provenance: off-calendar detection switched from the runtime
  `source_tickers` frame to a static, source-qualified walk of each definer's
  `TickerConfig` chain segments `(source, ticker)`; `off_calendar_sources` tokens
  are now exact `SOURCE|SYMBOL`. `source_tickers` is no longer used by the
  feature. New tests: source-qualified collision, absent-provenance /
  off-calendar primary (Design "Off-calendar test", "off_calendar_sources
  config").
- Blocking fallback: benchmark fallback now used only if the benchmark is itself
  calendar-safe, else fail-fast with a catchable `FrequencyCompatibilityError`-
  family error; tests for same-as-excluded-definer and off-calendar-benchmark
  (Design "Fallback (safe)", Constraints, Tests "Safe fallback + fail-fast").
- Blocking under-scoping: `src/tassall/indicators/indicators.py` added to tiers
  and Files as the `trading_calendar` call site.
- Non-blockers: monthly no-regress test now uses a concrete oracle (identical
  output under two materially-different `trading_calendar` args plus fixed
  PV-shaped expected); `_parse_str_list_optional` `or []` normalization specified
  with an absent-key test.

Scrutinize especially:
- Whether the chain-walk off-calendar test is fully specified and closes the
  provenance gap you raised (collision, absent frame, off-calendar primary), and
  whether it stays within CC 10.
- Whether the safe-fallback/fail-fast invariant actually covers every
  empty-definer case, and that the error is genuinely per-model catchable in the
  batch path.
- Whether the cache-key addition is complete and its regression sufficient.
- Any new gap introduced by these edits.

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
