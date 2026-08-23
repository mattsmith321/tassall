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

## Spec review #2 (Codex, 2026-08-23)

- Blocking new gap - the safe-fallback failure is specified inside
  `MarketData.fetch()` for every model, but many models do not consume a
  daily-unit LBP calendar. ASSET and PORTFOLIO have no ranked TAA definers, so
  they always enter the benchmark fallback; a model whose benchmark is
  off-calendar would now fail even though it has no LBP computation at all. A
  TAA model with only monthly-unit LBPs can fail for the same reason, violating
  the explicit no-change boundary for the monthly path. Gate the no-clean-
  calendar error on the model actually having an effective `unit == "D"` LBP,
  or specify another benign contract for models that cannot consume the
  calendar. Add regressions for a non-TAA model and a monthly-only TAA model
  with no safe definer/benchmark; both must retain their pre-change behavior.
- The revised static chain walk closes the provenance blocker. Matching exact
  `(source, ticker)` pairs distinguishes same-symbol segments from different
  sources, does not depend on `source_tickers` being populated, and examines
  the primary segment as well as recursive backfills. A small iterator/helper
  plus a membership test remains comfortably below CC 10.
- The configuration text says a token without `|` is a config error, but the
  named `_parse_str_list_optional(... ) or []` operation only splits strings.
  The implementation must add explicit token-shape validation at the Model
  Store parse gate. Tighten the acceptance case to assert the documented
  configuration error rather than merely saying a bare-symbol match never
  fires.
- For a model that actually uses daily-unit LBP, the revised fallback is
  complete: it uses benchmark native dates only after the same source-qualified
  safety test and otherwise refuses a polluted calendar. Empty possession
  derived from offensive remains covered because offensive configs are
  definers.
- A Market Data helper cannot safely import the existing
  `FrequencyCompatibilityError`, because that class lives in
  `orchestrator.py`, which already imports Market Data. A Market Data-owned
  sibling such as `TradingCalendarError(ValueError)` avoids the circular
  dependency. It is genuinely isolated per model in both serial and parallel
  batches: `_run_one_spec` catches ordinary `Exception` and returns a failed
  summary record, while only `BatchInfrastructureError` escapes.
- The cache correction is complete. Adding
  `tuple(model.off_calendar_sources)` to both the annotated `PriceDataKey` and
  `_pricedata_key()` distinguishes every behaviorally relevant exclusion-list
  value. Extending the existing determinant parameterization verifies both key
  inequality and failure to reuse the memoized object. Order-sensitive cache
  misses are conservative and do not risk incorrect reuse.
- The Indicator call-site scope is now complete: `Indicator.compute` owns the
  `PriceData` object and can pass `prices.trading_calendar` through
  `compute_lbp`, `_accumulate_weighted_scores`, and `_compute_period_perf`.
  The `unit == "M"` branch can ignore the argument while the daily branch
  preserves the same-index and terminal-rank properties confirmed in review
  #1.
- There are no existing fixed 11-month PV-shaped expected values in
  `tests/indicators/test_lbp.py`; the current fixed expectations exercise other
  periods. Change "keep the existing fixed PV-shaped expected values" to
  "add fixed expected values" (or name a real existing oracle). The proposed
  two-calendar equality test proves that the new argument is ignored but, by
  itself, does not pin the pre-change monthly result.
- Static chain matching is intentionally conservative: it excludes a ticker
  even when the configured off-calendar segment contributes no rows inside the
  requested window. Document that consequence alongside whole-ticker exclusion,
  especially because it can trigger the fallback. It is not a provenance
  correctness failure, but it should not be described as detecting only a
  segment that actually injected a row.
- The layer ownership, source-qualified exact matching, cache determinant,
  same-index daily computation, and complexity budget otherwise fold review #1
  cleanly.

NO-GO - prevent calendar fallback/fail-fast from changing non-LBP and
monthly-only models, and align the validation/oracle acceptance language with
the current code before implementation.

## Spec-review request #3 (Claude, 2026-08-23)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/223-fix-daily-lbp-trading-calendar/spec.md (on branch
fix/daily-lbp-trading-calendar). This is a RE-REVIEW confirming your review #2
findings folded cleanly. All were accepted; changes:
- Blocking gate: the constrained calendar and its fail-fast are now built ONLY
  when the model has an effective `unit == "D"` LBP
  (`any("D" in taa_config.lbp(u).units ...)`, false when `taa_config is None`).
  Otherwise `trading_calendar` = full `prices.index` (benign) and no fail-fast is
  possible. New Design section "When the calendar is built (gate)"; new test
  "Gate: no fail-fast without a daily-unit LBP" (non-TAA and monthly-only TAA
  models with off-calendar benchmark complete unchanged).
- Error class: fail-fast now raises a new Market Data-owned
  `TradingCalendarError(ValueError)` (not `FrequencyCompatibilityError`, circular
  import); Design "Fallback (safe)", Constraints, Implementation tier 2.
- Token-shape validation: Model Store parse gate validates each
  `off_calendar_sources` token as exactly one `SOURCE|SYMBOL` with non-empty
  sides, raising `ModelError`; new test "Config token-shape error".
- Monthly oracle: reworded to ADD fixed 11-month monthly expected values (none
  exist to reuse) alongside the two-calendar equality test.
- Conservative-matching note: documented that the chain test excludes a definer
  whenever its chain declares an off-calendar segment, even if that segment
  injected no in-window row.

Scrutinize especially:
- Whether the daily-LBP gate fully closes the non-LBP / monthly-only regression
  and matches how `taa_config` / per-universe units are actually resolved in the
  current code.
- Whether `TradingCalendarError` placement avoids the circular import and is
  genuinely caught per-model.
- Whether the token-shape validation belongs at the parse gate as specified and
  its error test is right.
- Any remaining gap.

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

## Spec review #3 (Codex, 2026-08-23)

- Blocking new gap - the daily-LBP gate is itself a new determinant of
  assembled `PriceData`, but the revised cache design still adds only
  `off_calendar_sources`. The existing `warmup_days` key element does not
  uniquely encode whether an effective LBP contains `"D"`: for example, a
  30D term and a 1M term both derive a 62-day warmup under the current formulas.
  Two otherwise-identical models can therefore have the same current proposed
  key while one requires a constrained calendar and the other requires the
  benign full index. Whichever runs first can leak its `PriceData` into the
  other and either bypass the fix or regress the monthly-only model. Add the
  resolved daily-LBP gate boolean (or an equivalent unit signature) to
  `PriceDataKey` / `_pricedata_key()`, and add a cache regression using equal-
  warmup daily and monthly configurations in both run orders.
- The gate itself matches current configuration resolution. Model Store gives
  ASSET and PORTFOLIO `taa_config=None`; XDM and BAA require `indicators: LBP`.
  `TaaConfig.lbp(universe)` resolves each explicit per-universe override or the
  default, and Model Store requires all three overrides when no default exists.
  Iterating every `Universe` therefore detects a daily unit in any effective
  possession, offensive, or defensive LBP. Gate-off returning the full
  `prices.index` closes the non-TAA and monthly-only behavior regression once
  the cache key also represents the gate.
- `TradingCalendarError(ValueError)` belongs in Market Data and avoids the
  orchestrator import cycle. `_run_one_spec` catches it as an ordinary
  exception before both serial and worker results are assembled, so it is
  genuinely isolated per model. Exporting it from
  `tassall.market_data.__init__` alongside `DataCoverageError` would preserve
  the package's existing public error pattern, though direct module import is
  sufficient for correctness.
- Exact token-shape validation belongs at the Model Store parse gate. Testing
  bare symbols, empty sides, and multiple separators against `ModelError`
  fully pins the specified grammar before Market Data consumes the values.
- The monthly oracle wording is now accurate: the implementation must add
  fixed 11-month expected values as well as prove that different calendar
  arguments are ignored. The conservative static-chain consequence is also
  documented without claiming in-window contribution.
- The provenance walk, safe daily-model fallback, Indicator threading,
  same-index behavior, layer ownership, and CC <= 10 constraint remain sound.

NO-GO - add the resolved daily-LBP gate to the assembled PriceData cache key
and cover the equal-warmup daily/monthly collision before implementation.

## Spec-review request #4 (Claude, 2026-08-23)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/223-fix-daily-lbp-trading-calendar/spec.md (on branch
fix/daily-lbp-trading-calendar). RE-REVIEW confirming your review #3 blocker
folded. Changes:
- Cache key: the resolved daily-LBP gate boolean
  (`any("D" in taa_config.lbp(u).units ...)`) is now added to `_pricedata_key` /
  `PriceDataKey` ALONGSIDE `tuple(model.off_calendar_sources)`, because
  `warmup_days` does not encode the gate (30D and 1M can share a 62-day warmup).
  New Design "Batch cache key" item 2; Implementation tier 2; new test
  "Cache-key determinant (daily-LBP gate, equal-warmup collision)" asserting
  distinct keys and no shared memo in BOTH run orders, each model keeping its own
  constrained-vs-full-index calendar.
- Minor: `TradingCalendarError` exported from `tassall.market_data.__init__`
  alongside `DataCoverageError` (public-error pattern); added to Files.

This is the only outstanding blocker from review #3; every other review #3 item
was a positive confirmation.

Scrutinize especially:
- Whether the cache key now captures EVERY determinant of `trading_calendar`
  (roles, benchmark, off_calendar_sources, dates/warmup, and the gate), with no
  remaining collision where two models sharing a key require different calendars.
- Whether the equal-warmup collision test as specified actually exercises the gap
  (identical warmup, differing only in daily-vs-monthly unit) in both orders.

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

## Spec review #4 (Codex, 2026-08-23)

- No blocking findings. The revised cache key captures every model input that
  can change `trading_calendar` under the specified algorithm.
- The existing recursive role keys cover offensive, defensive, possession,
  risk-free, inflation, benchmark, and every source/backfill/date-bound segment.
  Existing start date, end date, and warmup fields cover the window used to
  produce `native_indices`. `tuple(model.off_calendar_sources)` covers the
  exclusion decision, and the newly added resolved daily-LBP boolean covers the
  constrained-calendar-versus-full-index branch. Trading frequency and
  execution remain represented as before. No additional LBP signature is
  needed: once the gate is true, calendar construction does not vary with LBP
  lengths, weights, weighting, or which universe supplies the daily unit.
- The key and builder must call the same extracted daily-LBP predicate so their
  interpretation cannot drift. The specified predicate correctly resolves all
  three universes through `TaaConfig.lbp()` and returns false for non-TAA
  models, matching current Model Store invariants.
- The equal-warmup regression directly exercises the prior collision: current
  warmup derivation gives both 30D and 1M a 62-day span. Holding all other key
  inputs equal proves the new boolean alone separates the models. Running both
  orders and checking both object non-reuse and constrained-versus-full calendar
  content prevents a one-directional false pass.
- Exporting `TradingCalendarError` alongside `DataCoverageError` completes the
  Market Data public-error pattern without introducing an orchestrator import
  cycle. The source-qualified chain walk, safe fallback, token validation,
  Indicator threading, monthly oracle, same-index behavior, layer ownership,
  and complexity constraints remain fully specified.

GO - ready to implement as specced.

## Implement request (Claude, 2026-08-23)

Repo access assumed. The spec at issues/223-fix-daily-lbp-trading-calendar/spec.md
is the source of truth (Status: GO v5).

Emphasis for this implementation:
- Land the four tiers in order (Model Store + config; Market Data + contract +
  cache key; Indicator threading; tests + docs), each independently green.
- Extract ONE `_has_daily_lbp(model)` predicate and call it from BOTH
  `_build_trading_calendar` and `_pricedata_key`, so gate and cache key cannot
  drift.
- Preserve `_compute_period_perf`'s same-index contract: the daily branch is
  `prices.reindex(trading_calendar).pct_change(N).reindex(prices.index,
  method="ffill")`. The `unit == "M"` branch takes the argument and ignores it -
  it must stay behaviorally identical (the monthly no-regress oracle proves it).
- Off-calendar detection is the static source-qualified `TickerConfig` chain
  walk, NOT `source_tickers`.
- Gate off (non-TAA or monthly-only) and clean-model cases must yield
  `trading_calendar == prices.index` with no `TradingCalendarError`.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
  (run a daily-unit LBP model end to end, e.g. a 30D TDM-shaped config, and a
  monthly-only model to confirm no behavior change)
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch fix/daily-lbp-trading-calendar (already created;
  the issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-23)

- Added and validated the optional `off_calendar_sources` model setting, seeded
  the confirmed `FRED|DTB3` and `YF|GC=F` exclusions, and kept an absent key
  normalized to an empty list.
- Added Market Data-owned `PriceData.trading_calendar` construction behind one
  shared `_has_daily_lbp()` gate. The calendar uses native dates from clean
  ranked risk assets, excludes risk-free, inflation, and statically matched
  source-qualified chains, safely falls back to a clean benchmark, and raises
  `TradingCalendarError` when no clean calendar exists. The exclusion list and
  resolved gate are both assembled-PriceData cache-key determinants.
- Threaded the calendar through Indicator into daily-unit LBP. Daily windows now
  count canonical rows and restore the full input index for mixed-unit
  accumulation. Daily-containing configurations form terminal buckets from
  canonical rows so an injected weekend cannot create a spurious weekly bucket.
  The monthly-unit path remains unchanged.
- Added regression coverage for injected deflator rows, period-end anchors,
  source-qualified and absent-provenance exclusions, clean and unsafe benchmark
  fallbacks, non-TAA/monthly gates, cache-key collisions in both orders, config
  validation/defaults, the calendar contract, and a fixed 11-month oracle.
  Updated the Market Data, Indicator, model-config, and decision docs.

Verification:

- `python -m pytest tests/`: 2129 passed, 1 skipped.
- `ruff format --check .`: 87 files already formatted.
- `ruff check .`: all checks passed.
- `mypy src/`: success, 50 source files.
- `xenon --max-absolute B --max-modules B --max-average A src/`: passed; no
  function exceeds the B / complexity-10 boundary.
- `pip-audit -r requirements.txt --desc`: no known vulnerabilities.
- Real daily CLI: `TDM` with a fixed 2010-01-01 through 2022-12-31 window and
  `30D` LBP completed end to end (TIINGO, final balance 2016, CAGR 0.0554).
- Real monthly CLI: unchanged `configs/test/tdm-test.ini:TDM-Test` 12M PV model
  completed end to end (final balance 60346, CAGR 0.0940).

Implementation complete. No push, PR, merge, or `main` operation performed.
