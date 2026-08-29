# Model-of-models: PORTFOLIO constituents may be models (#245)

**Type:** feat - extend PORTFOLIO so weighted constituents may be model
section names (mixed with tickers), composed via model-as-synthetic-price-series
**Files:** see Files section
**Branch:** feat/model-of-models  (this PR closes #245)
**Status:** GO v5 (reviews #1-#4 folded; review #5 clean; approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Run N existing models as one weighted portfolio (e.g. 50% MJS-Classic-Best
+ 50% MJS-Vanguard-Best), simulated and reported as a single model: one
equity curve, one metrics block, one Excel results workbook. Evidence and
prior art are in issue #245: the offline 50/50 blend of the two family
flagships beats every single model and every single-model approximation
(+1.3pp CAGR, -5.9pp MaxDD vs the best approximation), and PV
("Core-Satellite"), AllocateSmartly, and BestFolio all ship this feature.

The decided direction (issue #245, review of 2026-08-28): extend the
existing `PORTFOLIO` strategy - no new strategy key. A portfolio
constituent may be a model reference; the referenced model is run as a full
simulation and its equity curve becomes the constituent's price series; the
existing PORTFOLIO weight/drift/rebalance math then applies unchanged.
Mixing model references with plain tickers in one basket is allowed
(reproducing PV's Core-Satellite static-core + TAA-satellite shape).

## Scope

**In scope**

- `MODEL|<Section-Name>` token support in PORTFOLIO `tickers:`.
- Constituent execution, synthetic-series composition, and the batch memo.
- The composite all-live window policy (D3): a composite allocates only in
  periods where EVERY traded column - synthetic AND plain - is live.
- Standard single-model reporting for the composite, with constituents
  appearing as the per-asset columns.
- Sweeping the composite's `portfolio_weights` (nested projection, D7).

**Out of scope** (see also Deferred)

- Benchmark-as-model (#258) - but the token grammar and the resolution
  mechanism built here are shaped for that consumer too.
- Multi-model comparison output (#259).
- Nested blends (model-referencing constituents), namespaced sweeps into
  constituents, dynamic weights, AllocateSmartly-style tranching.
- Any behavior change to plain (ticker-only) PORTFOLIO models: their
  any-asset-live start and late-joiner 0.0-return semantics are
  regression-pinned (`test_late_ticker_nans_preserved_when_portfolio_still_runs`,
  `test_late_joiner_does_not_clip_when_other_asset_alive`) and stay
  exactly as they are.

## Design

The seven open questions from issue #245 were resolved with the owner
(2026-08-28). Review #1's blockers were adjudicated with the owner and
folded (draft v2); reviews #2 and #3 correct the mechanisms without
changing any owner-approved semantic and are folded here (drafts v3, v4).

### D1. Token syntax: `MODEL|<Section-Name>` (owner-approved)

A model reference is written with the existing `SOURCE|TICKER` grammar
using the reserved pseudo-source `MODEL`:

```ini
[MJS-Blended]
strategy: PORTFOLIO
tickers: MODEL|MJS-Classic-Best MODEL|MJS-Vanguard-Best
portfolio_weights: 50 50
rebalance_frequency: ME
```

Rationale (owner-stated): a bare token is not neutral - it inherits the
model's default `source` and is fetched there, so a bare `MJS-Classic-Best`
under `source: TIINGO` would be looked up as a Tiingo symbol and fail (or
worse, coincidentally resolve). Explicit `MODEL|` scoping both avoids
ticker/section-name collisions and opts the token out of source resolution
entirely. Reusing the token grammar also hands #258 its syntax for free.

Mechanics:

- `ModelStore._parse_ticker` yields a normal `TickerConfig` with
  `source="MODEL"` and `ticker=<Section-Name>`. No `TickerConfig` schema
  change; `MODEL` is a value, not a new field.
- `MODEL` is NEVER registered in the source registry. If a `MODEL` token
  ever reaches the Fetcher it fails fast through the existing
  unregistered-source `ValueError` (enforcement backstop; a test pins it).
- Explicit backfill chains (`>`) and validity windows on a `MODEL` token
  are rejected at parse time. The implicit `backfills.ini` registry lookup
  is also bypassed for the `MODEL` pseudo-source - a MODEL token never
  consults or receives a backfill chain.
- v1 placement: `MODEL|` tokens are legal ONLY in the `tickers:` field of a
  `strategy: PORTFOLIO` model. Anywhere else (ASSET/TAA ticker fields,
  risk-free, benchmark, inflation, universe lists) is a hydration-time
  `ModelError` naming the offending field. (#258 will relax the benchmark
  slot.)
- **Post-override enforcement:** CLI ticker overrides are parsed and
  installed after hydration by the Orchestrator, and
  `_validate_model_overrides()` currently checks only trade-execution and
  weekly-LBP rules. The MODEL-reference validation (placement, existence,
  flat-only, self-reference, collisions per D8, cadence domain per D4) is
  factored as a shared validator invoked BOTH at hydration and after
  override application, so `--set` / `--sweep tickers=...` cannot bypass
  it. The catalog scope is passed to the validator explicitly as a
  parameter at both call sites - never stored as mutable per-call state on
  `ModelStore` (review #2 finding 9).

### D2. Flat-only recursion; catalog-scoped resolution (owner-approved)

A constituent must be a model that runs standalone today. Validation
rejects the composite with a clear `ModelError` if:

- the reference names the composite itself (checked BEFORE any recursive
  load - the degenerate cycle must not recurse),
- the referenced section does not exist in the catalog,
- the referenced model itself contains any `MODEL|` reference (flat-only;
  cycles are structurally impossible - no cycle-detection machinery).

**Catalog scope:** `load(model_name, config_dir=...)` resolves the outer
section per-call, but `load_section()` / `_hydrate()` do not currently
carry that resolution scope. Reference resolution must hydrate the
referenced section against the SAME per-call catalog (`config_dir`) as the
composite - threading the catalog scope through the resolution path as
explicit parameters (or resolving references at the `load()` seam where
the scope is known). A composite and its constituents always resolve from
one catalog.

Plain ticker-basket PORTFOLIOs are legal constituents (they contain no
`MODEL|` tokens). Lifting flat-only later is additive.

### D3. Window imposition and the all-live allocation policy (owner-approved; mechanism revised per review #2)

Each constituent runs with `start_date` / `end_date` overridden to the
composite's requested window. Everything else - universe, lookbacks,
`trading_frequency`, `trade_execution`, its derived `warmup_days` - stays
per the constituent's own INI.

- **Imposition path:** the constituent is loaded through the same
  `ModelStore` (catalog-scoped per D2) and the window is applied through
  the existing `_apply_overrides()` path, which preserves derived
  `warmup_days` and re-runs `_finalize_open_run()` against the
  store-scoped `today` - so the composite and its constituents share one
  `today` and `open_run` resolution. A bare `dataclasses.replace()` is
  NOT sufficient (stale `open_run`).
- Constituent `start_balance` is irrelevant by construction: the equity
  curve is consumed through returns, which are scale-invariant.

**All-live allocation policy** (owner-approved semantics; the v2
re-windowing mechanism is replaced - review #2 findings 1, 2, 10):

The composite Model's `start_date` / `end_date` are NEVER altered; they
remain the requested window that shortfall reporting and `CoverageGap`
records compare against. The policy lives in the PORTFOLIO strategy
(`BuyAndHoldPortfolio`), which already builds the allocation. The
mechanism (revised per review #3 finding 1 - rows are never deleted):

- The strategy keeps the FULL allocation grid. When the model contains
  any `MODEL` constituent, it computes the all-live mask - periods where
  EVERY traded column is live: synthetic columns per their genuine live
  spans (D3a) and plain columns per merged `PriceData.availability`, both
  evaluated on the composite's resampled period grid - and emits an
  ALL-NaN weights row on every period where the mask is False. Mixed
  baskets are therefore covered: `MODEL|Satellite + CORE` waits for
  `CORE` too.
- **Eligibility is applied INSIDE the allocation loop, not by masking the
  finished frame** (review #4 finding 1): while the basket is ineligible,
  drift is NOT advanced (no phantom state accrues on ffilled prices), and
  the first eligible row after EVERY internal gap RESETS to target
  weights - the coherent cash/re-entry behavior: a gap period holds
  nothing, so re-entry is a fresh deployment at target, like a rebalance
  event. A test gives another asset a non-zero return inside the gap and
  asserts both the 0.0 composite return during the gap and the exact
  post-gap weights (target, not pre-gap drifted state).
- Simulation is untouched and receives the full-grid allocation: its
  existing dead-EDGE clipping owns the effective bounds (leading and
  trailing all-NaN edges fall outside the live window), while an INTERNAL
  non-all-live period (e.g. a short plain-ticker gap below
  `_check_coverage()`'s fatal threshold) stays IN the timeline with the
  established time-preserving behavior - the calendar period is never
  deleted, so period counts, annual returns, and CAGR remain correct.
  Because Simulation still sees the full window, per-asset
  leading-shortfall reporting (`_leading_asset_shortfalls()`) keeps
  working on the excluded leading rows.
- Rationale (unchanged from the owner decision): today's any-asset-live
  start with 0.0 returns for absent assets is correct and
  regression-pinned for plain baskets, but wrong for a blend - a 60/40
  with one sleeve absent is not the blend under evaluation.
- `effective_start` / `effective_end` and the shortfall flags derive from
  Simulation comparing against the UNTOUCHED requested
  `Model.start_date` / `end_date`; `format_effective_window()` displays
  requested-vs-effective with its usual decoration. Tests assert the
  displayed/summary dates and shortfall markers, not only the effective
  bounds.
- **First live row initializes at target weights EXPLICITLY** (review #2
  finding 10): the strategy's rebalance-date set must include the first
  all-live period (the first non-NaN weights row), not rely on
  `rebal_dates.add(index[0])` of the full fetched grid (normally a
  warmup/anchor row) or on missing-return drift freezing. Tested with a
  mid-window intersection under `rebalance_frequency=YE` and
  `rebalance_frequency=none`.
- Both edges: a late-starting constituent excludes the front; an
  early-ending constituent (or plain ticker) excludes the tail. Logged
  and flagged, not fatal (repo's no-strict-coverage stance) - with ONE
  exception (review #3 finding 2; type corrected per review #4 finding
  2): an EMPTY all-live intersection (two valid constituents with
  disjoint live spans) has no meaningful result and raises a clear
  per-model `ValueError` naming each constituent's live span - matching
  the exception type existing all-dead Simulation behavior uses, and
  avoiding a Strategy-to-Model-Store import (`ModelError` stays in Model
  Store). The check runs over the REQUESTED-WINDOW allocation grid, not
  a warmup-enlarged grid: an overlap that exists only before
  `model.start_date` still raises the clear error rather than failing
  later inside Simulation. Acceptance tests cover fully disjoint spans
  AND the overlap-only-before-start case.
- Tests include an internal one-period plain-data gap asserting the
  calendar period is NOT deleted (time preserved, established internal
  behavior).

### D3a. Synthetic-series construction: composite-boundary anchor (revised per review #2 finding 3)

`BacktestResult.portfolio_value` starts at the first LIVE period
(`portfolio_value[0] = start_balance * (1 + period_returns[0])`) - the
first real return is already compounded in. A synthetic price series that
begins there would lose that first return to `pct_change()` NaN.

- Base construction: synthetic series = `portfolio_value / start_balance`
  on the constituent's live period labels.
- **Anchor placement is on the COMPOSITE period grid**, not the
  constituent's: a calculation-only price of `1.0` is placed so that the
  composite-period bucket immediately PRECEDING the constituent's first
  live composite bucket resolves to `1.0` under the composite's
  `resample(...).last()`. (A constituent-grid anchor is insufficient for
  coarser composites: a weekly constituent starting 2020-01-10 would put
  a W-FRI anchor at 2020-01-03 - the same January ME bucket - and the
  first monthly return would still be lost. The anchor must land in the
  prior composite bucket, e.g. 2019-12-31.)
- The anchor is a price value only: `availability` False, excluded from
  `observation_bounds`, and it cannot advance the constituent's live span
  used by D3 (which derives from the constituent's `effective_start`, not
  from anchor rows).
- The merge may enlarge the composite's price index backward to hold
  anchor rows; the forward bound is pinned by D6 (never past the
  requested `end_date`).
- The first-period acceptance matrix covers equal grids (ME->ME via the
  CSV blend) AND coarser composites: W->ME and D->ME at unit level
  (synthetic constituent results constructed directly), asserting the
  first composite period return in each.

### D4. Frequency compatibility: direct cadence check over a closed v1 domain (owner-approved, revised)

Compatibility for composites is enforced by a NEW direct check at the
composition seam (part of the shared validator, D1), where constituent
`trading_frequency` values are known exactly. The existing
`validate_frequency_compatibility()` has no general cadence comparison
(review #1) and is left unchanged.

- **Closed v1 domain (review #2 finding 6):** for a composite, both the
  composite's and every constituent's `trading_frequency` must be in
  {`D`, `B`, `W-MON`..`W-FRI`, `ME`}. `trading_frequency` is a general
  pandas alias for standalone models (quarterly etc. remain legal
  standalone); a composite or constituent outside the v1 set is rejected
  with a clear error naming the frequency. No rank behavior is defined
  outside the domain.
- Rule inside the domain: composite cadence must be coarser-or-equal to
  every constituent's, rank `D`/`B` < `W-*` < `ME`.
- Weekly handling: bare `W` normalizes to `W-FRI` (existing input-seam
  convention). Weekly-over-weekly requires the SAME anchor alias
  (`W-FRI` vs `W-THU` is rejected) - differing weekly grids do not align.
- Synthetic columns report into `PriceData.source_frequencies` using the
  existing `"D"`/`"ME"` vocabulary: `"ME"` for monthly constituents,
  `"D"` otherwise. Review #2 finding 8 confirmed this is operationally
  safe on the composite path (PORTFOLIO bypasses Indicator; the direct
  check carries the real weekly identity; PORTFOLIO is signal-close
  only). The contract docstring and layer doc must describe the synthetic
  value as the legacy compatibility bucket - NOT as the literal native
  frequency (finding 8's caveat).

`trading_calendar`: the composite's canonical calendar derives from its
real fetched tickers (risk-free and benchmark at minimum are always real
in v1) and is KEPT UNCHANGED by the merge. There is no post-fetch
"calendar definer" hook, and `_build_trading_calendar()` does not consider
PORTFOLIO tickers as definers - unchanged-by-merge is both correct and
cheap. A test covers a synthetic period label absent from the real price
index (the calendar stays a sorted/unique subset of the enlarged index; no
synthetic label enters it).

### D5. trade_execution ownership (owner-approved)

Constituents run with their own INI `trade_execution`, never coerced -
execution basis is part of a constituent's validated identity. PORTFOLIO
is currently restricted to `signal_close`; the composite therefore runs
`signal_close`, and the assembly API asserts that precondition, which is
why `execution_prices` / native execution provenance remain untouched by
the merge. For model constituents the execution basis is baked into their
returns. Documented in MODEL-CONFIG and the layer doc.

### D6. The composition seam: one Market Data assembly call (revised per review #2 findings 4, 7)

The Orchestrator conducts. Review #1 finding 10's factoring stands: a
result-producing single-run helper is extracted from
`_execute_loaded_run()`, with separate helpers for reference resolution,
synthetic anchoring, and the nested override projection.

1. Hydrate the composite; the shared validator (D1/D2/D8, cadence D4)
   runs; post-override it runs again.
2. For each `MODEL` constituent: load via the catalog-scoped path, impose
   the window (D3), and run it through the extracted single-run helper
   (fetch -> coverage logging -> frequency validation -> strategy.run),
   consulting the memo first (D7).
3. Build each synthetic series per D3a.
4. **One Market Data-owned assembly call** produces the composite's final
   PriceData (review #2 finding 7): e.g.
   `MarketData.fetch_composite(model, synthetic_series, frequencies)`.
   Internally it:
   - excludes `source == "MODEL"` ticker configs from fetch collection
     (`_collect_configs()` filtering lives inside Market Data; no
     contract-invalid transient "real-only Model" is ever constructed -
     review #2 finding 4b; the direct-Fetcher failure remains the tested
     backstop for stray MODEL tokens),
   - fetches the real tickers (plain constituents, risk-free, benchmark,
     inflation) exactly as today,
   - merges the synthetic columns per the invariants below,
   - returns the final merged PriceData.
5. `Orchestrator.validate_frequency_compatibility(prices, model)` runs
   IMMEDIATELY after the assembly call - the fetch-then-validate guardrail
   is preserved with the assembly call as the single Market Data seam for
   composites (plain models keep the verbatim `fetch()` -> validate path).
   `docs/ARCHITECTURE.md` and CLAUDE.md wording are updated to name the
   assembly seam rather than claiming nothing moved.
6. The PORTFOLIO strategy runs with the D3 all-live policy - constituent
   columns are assets.

**Merge invariants** (inside the assembly call):

- `prices` / `returns` / `availability` share one index and one column
  universe after the merge; the index may be enlarged BACKWARD by anchor
  rows and by constituent period labels absent from the real index.
- **Forward bound with partial-period clamping (review #3 finding 3):**
  `prices.index.max() <= model.end_date` always (the hard execution-tail
  guardrail: the signal frame never extends past `end_date`). Constituent
  simulations CAN produce a post-end period label from a partial terminal
  bucket (an ME constituent ending Aug-28 labels its last bucket Aug-31;
  W-* analogous), so a naive `<= end_date` slice would drop the terminal
  return and fabricate an early end. Instead, a terminal synthetic
  observation whose bucket label falls after `end_date` is CLAMPED to
  `end_date` itself (review #4 finding 3) - adding a synthetic-only index
  row when no real row exists at that date. Clamping to "the last real
  in-window date" would be unsafe: trailing real data may lag into a
  prior bucket, colliding with or reordering the preceding synthetic
  observation. `end_date` cannot collide (the previous synthetic label is
  a full bucket-end strictly before it) and keeps the bound trivially.
  The clamped row retains its value and genuine availability; the
  composite's own resampling then recreates its proper period label.
  Tested with closed AND open mid-period ME and W cases asserting both
  `prices.index.max() <= end_date` and preservation of the terminal
  return - including cases where ALL real columns end before the terminal
  bucket - plus an early-ending-intersection case.
- `availability` for synthetic columns is captured BEFORE any fill: True
  exactly on the constituent's live period labels (anchor rows False,
  leading rows False, trailing rows False).
- `prices` are ffilled after availability capture; `returns` equal
  `prices.pct_change()` of the merged ffilled frame.
- `date_range` equals the merged price index bounds.
- `source_tickers`, when present because any real asset uses a backfill
  chain, is reindexed/extended so its index and columns still match
  `prices`; synthetic columns carry the canonical section label on their
  genuine live rows and are absent/NaN on anchor and non-live rows
  (review #2 finding 11) - so the constituent's asset tab Ticker column
  reads correctly.
- `observation_bounds` covers every synthetic column with its genuine
  first/last live points (anchors excluded); `tickers` and
  `source_frequencies` cover every synthetic column (D4 vocabulary and
  doc caveat).
- **Combined trailing-coverage pass (review #3 finding 4):** the
  real-only coverage pass inside the fetch cannot see MODEL columns, and
  existing `_check_coverage()` compares open-run tickers against the
  combined data frontier, not blindly against `model.end_date`. The
  assembly therefore forms trailing-coverage rows for real AND synthetic
  traded columns TOGETHER and applies `_emit_trailing_gaps()`'s
  open/closed horizon semantics ONCE over the combined set - so a lagging
  synthetic is caught, a uniformly aligned open composite is not falsely
  warned, and real gaps are judged against a frontier that includes the
  models. Internal-gap validation is applied in a form appropriate to
  sparse synthetic period series (period-spaced observations must not
  false-positive as internal gaps). Tested with one lagging and one
  uniformly aligned open composite. The D3 all-live policy ensures a
  stale ffilled sleeve is never traded.
- `trading_calendar` remains sorted, unique, unchanged by the merge, and
  a subset of the (enlarged) price index.
- The API asserts the `signal_close` precondition (D5) and leaves
  `execution_prices` / `native_observations` / `terminal_observations`
  untouched.

`contracts.py` changes are docstring-level plus (if needed) optional
fields; ALL dataclasses stay in `contracts.py`.

### D7. Sweeps and the constituent memo (owner-approved, revised)

**`portfolio_weights` sweeping is a nested projection, not a parser
tweak:** `portfolio_weights` is `PortfolioConfig.weights`, not a `Model`
field; `_coerce_value()` derives valid names from `Model`;
`_parse_sweep_arg()` special-cases only LBP weight aliases; and the
Orchestrator's `_partition_overrides()` / `_apply_overrides()` know only
Model, LBP, and scalar-TAA targets. Required:

- CLI: `_parse_sweep_arg` / `_coerce_value` learn `portfolio_weights` as a
  named nested target carrying a space-separated int list; brace-sweep
  values like `{50 50,60 40,70 30}` split on commas into per-point lists
  (the generic integer-glob parser is NOT expected to handle this).
- Orchestrator: `_partition_overrides()` / `_apply_overrides()` learn the
  nested `PortfolioConfig.weights` projection, rebuilding the config via
  the dataclass (never mutating), re-using Model Store validation for
  integer type, count-vs-tickers, and sum-to-100, and rejecting the
  override for non-PORTFOLIO models with a clear error.
- v1 nested projection is LIMITED to `portfolio_weights`;
  `rebalance_frequency` and other `PortfolioConfig` fields are explicitly
  not sweepable in v1.
- Tests cover BOTH `--set portfolio_weights=...` and
  `--sweep "portfolio_weights={...}"` parsing and application, plus the
  non-PORTFOLIO rejection.

Out of scope: namespaced overrides reaching inside a constituent. Tuning a
constituent = sweep it standalone, then blend the tuned result.

**Constituent-result memo** (required):

- Key: resolved canonical `(config file, section)` identity plus the
  normalized imposed window plus the catalog scope. Composite-level
  overrides do not enter the key (no namespaced overrides exist by rule).
- Reset at `run_batch()` start, exactly as the PriceData memo is reset.
- Serial sweeps share one Orchestrator, so the memo yields global
  exact-once there; spawned parallel workers each hold a worker-local memo
  via their `_WORKER_ORCHESTRATOR`, giving at-most-once PER WORKER, not
  globally. Cross-process sharing is explicitly not required.
- Tests: exact-once counter test runs with `workers=1`; a separate
  parallel test asserts per-worker-safe, result-equivalent behavior (not
  global exact-once).

### D8. Synthetic column identity: reject collisions (owner-approved; extended per review #2 finding 5)

Constituent section names become pandas column keys and reach the Excel
workbook. Hydration-time validation (part of the shared D1 validator, so
it also runs post-override) rejects the composite with a clear
`ModelError` when a referenced section name - ALL comparisons
case-insensitive (casefolded), because XlsxWriter compares sheet names
case-insensitively:

- duplicates another `MODEL` reference in the same composite,
- collides with any real ticker in the composite's resolved universe
  (plain constituents, risk-free, benchmark, inflation - the same
  per-asset column universe the unified DataFrames use),
- collides with a reserved unified column key (`model`, `offensive`,
  `defensive`) or the benchmark column key,
- collides with any FIXED workbook tab name (`Parameters`, `Metrics`,
  `Trades`, `Possession`, and any other fixed tabs the Excel presenter
  creates). **Seam (review #3 finding 5):** these names move to a neutral
  reserved-output-names constant in `contracts.py` (today they are
  literal strings in `presentation/excel.py`; only Model/Offensive/
  Defensive are constants). Both the Model Store validator and the
  presenter consume that constant - Model Store must NOT import
  Presentation (no upward layer dependency). The presenter refactor to
  use the constant is in scope, `presentation/excel.py` is in Files, and
  a test asserts the presenter's actual tab names equal the constant so
  the two can never drift,
- is Excel-unsafe: longer than 31 characters, containing any of
  `[ ] : * ? / \`, or beginning/ending with an apostrophe.

Reject-don't-rename (owner decision): the owner controls section names;
auto-renaming machinery would hide a problem better surfaced. Tests cover
each rejection class, including mixed-case variants (`spy` beside real
`SPY`, a constituent named `Metrics`, `'Core`).

## Implementation

Tiers, each leaving the suite green:

1. **Parsing and validation (Model Store + shared validator).** `MODEL|`
   token parsing; D1 placement rules; backfill bypass (explicit and
   implicit); D2 catalog-scoped resolution and flat-only/existence/
   self-reference ordering; D4 cadence-domain and rank checks; D8
   collision matrix (casefolded); the shared validator callable from both
   hydration and the post-override seam with explicit catalog-scope
   parameters. Tests at this tier need no simulation.
2. **Composition (Orchestrator + Market Data + strategy).** Extract the
   result-producing single-run helper from `_execute_loaded_run()`;
   constituent execution with imposed windows via `_apply_overrides()`;
   the memo (keying/reset per D7); D3a composite-boundary anchored
   synthetic series; the Market Data assembly call with the full D6
   invariant set (including the forward bound and `source_tickers`
   values, partial-terminal clamping, combined trailing coverage); the D3
   all-live weight masking, explicit first-live-row target
   initialization, and empty-intersection error in `BuyAndHoldPortfolio`;
   Fetcher backstop test; post-override validation wiring.
3. **Reporting and sweeps.** Verify constituent columns flow through the
   unified DataFrames and workbook (section names as asset labels,
   workbook builds); requested-vs-effective window display with shortfall
   decoration asserted; the D7 nested `portfolio_weights` projection
   through CLI and Orchestrator; memo-effectiveness under a weights sweep.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. New coverage:

- **Model Store / validator:** MODEL token parse; rejection matrix -
  placement, explicit backfill/validity syntax, implicit `backfills.ini`
  bypass; missing section; flat-only; self-reference rejected before
  recursion; catalog-scope resolution (composite + constituent from one
  per-call `config_dir`, scope passed as parameters); weights count over
  mixed baskets; D4 domain rejection (e.g. a quarterly constituent) and
  rank/alias matrix; D8 collision matrix incl. mixed-case and apostrophe
  cases; the presenter-tab-names-equal-the-constant drift test;
  post-override enforcement (`--set tickers=MODEL|...` invalid reference
  rejected).
- **Composition (deterministic, offline):** blend two CSV-backed ASSET
  models with known return series; assert the composite's period returns
  equal the hand-computed weighted combination (50/50 and 60/40),
  INCLUDING the first composite period; mixed basket (one model + one
  plain ticker); drift + rebalance semantics match existing PORTFOLIO
  math on the synthetic columns.
- **D3a anchor matrix:** first-period correctness for ME->ME (CSV blend),
  and W->ME and D->ME at unit level with directly constructed constituent
  results.
- **All-live policy (D3):** late-starting MODEL constituent excludes the
  front; early-ending constituent excludes the tail; mixed-basket cases
  where the PLAIN ticker is the late starter and the early ender (the
  composite waits/stops for it too); an INTERNAL one-period plain-data
  gap keeps its calendar period (time preserved, established internal
  behavior - the row is all-NaN weights, never deleted); the drift-state
  gap test (non-zero other-asset return inside the gap; 0.0 composite
  return during it; post-gap weights are exactly target); an EMPTY
  all-live intersection raises the clear `ValueError` naming both
  constituent spans (fully disjoint AND overlap-only-before-start
  cases); per-asset leading-shortfall warnings still fire for
  the excluded leading rows; `Model.start_date`/`end_date` remain the
  requested dates; `effective_start`/`effective_end` and
  `start_shortfall`/`end_shortfall` reflect the exclusion; the
  displayed/summary window shows requested-vs-effective with the usual
  decoration; the two regression-pinned plain-PORTFOLIO tests pass
  untouched; first live row initializes at target under
  `rebalance_frequency=YE` and `none` with a mid-window intersection.
- **Cadence check (D4):** D and B composites over a W constituent
  rejected; W over ME rejected; ME over W and ME over ME pass; W-FRI over
  W-FRI passes; W-FRI over W-THU rejected; bare `W` normalizes to
  `W-FRI`; out-of-domain frequency (quarterly) rejected for composites
  while remaining legal standalone.
- **Merge invariants (D6):** aligned indexes/columns; availability-before-
  fill for synthetic columns (anchor False, leading False, trailing
  False); `returns == prices.pct_change()`; `date_range` equals merged
  bounds; `prices.index.max() <= model.end_date` with closed AND open
  mid-period ME and W partial-terminal cases asserting the terminal
  return is preserved (clamped to `end_date`, incl. cases where all real
  columns end before the terminal bucket), plus an
  early-ending-intersection case; `source_tickers` reindexed with synthetic labels on live rows
  only; the combined trailing-coverage pass (one lagging open composite
  caught; one uniformly aligned open composite not falsely warned; sparse
  synthetic period spacing not flagged as internal gaps);
  `trading_calendar` unchanged, sorted, unique, subset of the enlarged
  index, with a synthetic period label absent from the real index;
  `signal_close` precondition asserted; execution surfaces untouched.
- **Fail-fast backstop:** a MODEL-source TickerConfig reaching the Fetcher
  raises the unregistered-source error.
- **Memo (D7):** exact-once counter test with `workers=1`; parallel test
  asserting per-worker-safe, result-equivalent outcomes; memo reset at
  `run_batch()` start.
- **Sweeps (D7):** `--set portfolio_weights=...` and
  `--sweep "portfolio_weights={50 50,60 40}"` parse, apply through the
  nested projection with Model Store validation, and are rejected for
  non-PORTFOLIO models.
- **Reporting smoke:** composite workbook builds; per-asset columns keyed
  by section names present in the unified DataFrames.

**Acceptance criteria**

- Full suite green (`python -m pytest tests/`).
- Real CLI run: a blend INI backed by committed CSV-source constituents
  runs end-to-end via `tassall <name> --excel-results` on a clean checkout
  and produces a workbook whose asset columns are the constituent section
  names, with the first-period return correct (D3a). (The real MJS blend
  validation happens in the lab post-merge.)
- A `portfolio_weights` sweep over a blend runs; the memo holds
  (counter/log evidence, `workers=1`).
- Local CI gate set clean (see Constraints).

## Constraints

- ALL dataclasses stay in `src/tassall/contracts.py`; never split it.
- Layer boundaries per `docs/ARCHITECTURE.md`: warmup truncation only in
  Simulation; `shift(1)` only in Allocation (PORTFOLIO path takes
  neither); Presentation computes nothing. For composites, the single
  Market Data assembly call is the fetch seam and
  `validate_frequency_compatibility` runs immediately after it (plain
  models keep the verbatim `fetch()` -> validate sequence); the
  architecture/guardrail wording is updated to name the assembly seam
  (D6). The D3 all-live policy lives in the PORTFOLIO strategy; the D4
  cadence check lives in the shared validator; Simulation is untouched
  and retains sole ownership of window flags and truncation.
- Registry keys are stable: no new strategy key; `MODEL` is a reserved
  pseudo-source that must never enter the source registry.
- Plain-PORTFOLIO behavior is regression-pinned and untouched (see Scope).
- The `next_close` execution-tail rules are untouched: synthetic series
  are built from live post-warmup equity curves only, never from
  execution surfaces; `prices.index.max() <= end_date` always; the
  assembly call asserts the `signal_close` precondition.
- Factoring: extract a result-producing single-run helper from
  `_execute_loaded_run()`; separate helpers for reference resolution,
  synthetic anchoring, the assembly/merge, the all-live restriction, and
  the nested override projection; each new helper gets targeted unit
  coverage; xenon max-absolute B, CC <= 10 throughout.
- CI gate set: ruff format, ruff check, mypy src/, pytest, xenon,
  pip-audit.

## Docs

- `docs/layers/model-store.md` - token grammar addition (`MODEL|`,
  placement rules, flat-only, backfill bypass), catalog-scoped
  resolution, the shared validator and its post-override seam, D4 cadence
  domain, D8 collision policy.
- `docs/layers/market-data.md` - the assembly call and its invariant set,
  synthetic-series anchoring, the `source_frequencies` compatibility-
  bucket caveat (finding 8: the synthetic value is a legacy bucket, not a
  native frequency), calendar-unchanged-by-merge, `source_tickers`
  synthetic labeling.
- `docs/layers/strategies.md` - PORTFOLIO section: model constituents,
  the all-live allocation policy for composites vs the any-live
  plain-basket behavior (D3), first-live-row initialization,
  execution-basis ownership (D5).
- `docs/layers/simulation.md` - REQUIRED (review #3 finding 7): the
  ownership wording changes - distinguish strategy-owned composite
  eligibility/weights (all-NaN rows) from Simulation-owned warmup
  truncation and dead-edge clipping; Simulation code itself is untouched.
- `docs/ARCHITECTURE.md` + CLAUDE.md guardrail wording - the composite
  assembly seam and the validator's position immediately after it (D6).
- `docs/MODEL-CONFIG.md` - INI field reference: `tickers:` with `MODEL|`
  tokens, worked example, collision rules, cadence domain, sweepable
  `portfolio_weights`.
- `docs/USAGE.md` - brief: running and sweeping a blend.
- `docs/DECISIONS.md` - new dated entry: model-of-models direction (extend
  PORTFOLIO, MODEL| grammar, flat-only v1, all-live allocation policy for
  composites, single Market Data assembly seam); notes #258/#259 as the
  split-out consumers. Never edit old entries.

## Files

Expected to change (implementation may add helpers within these areas):

- `src/tassall/contracts.py` (docstrings; the reserved-output-names
  constant; optional fields if needed)
- `src/tassall/model_store/model_store.py` (+ the shared validator's home)
- `src/tassall/orchestrator.py`
- `src/tassall/market_data/market_data.py` (assembly call)
- `src/tassall/market_data/__init__.py` (exports, if the API surfaces there)
- `src/tassall/strategies/buy_and_hold.py` (all-live weight masking,
  first-live-row initialization, empty-intersection error)
- `src/tassall/presentation/cli.py` (nested `portfolio_weights` sweep target)
- `src/tassall/presentation/excel.py` (consume the reserved-output-names
  constant; no behavior change)
- `tests/model_store/test_model_store.py`, `tests/test_orchestrator.py`,
  `tests/market_data/test_market_data.py`, `tests/test_integration.py`,
  `tests/presentation/test_cli_sweep.py`, strategy tests (+ new test
  modules where the conventions call for them)
- Docs per the Docs section

## Deferred

- Benchmark-as-model (#258; shares the resolution substrate and grammar).
- Multi-model comparison output (#259).
- Nested blends / recursion depth > 1; cycle detection (unnecessary under
  flat-only).
- Namespaced sweep overrides into constituents; sweeping `PortfolioConfig`
  fields other than `portfolio_weights`.
- Composite/constituent trading frequencies outside the v1 cadence domain
  (quarterly and other aliases stay standalone-only).
- Dynamic (non-static) blend weights; AllocateSmartly-style tranching.
- Cross-process constituent-memo sharing.
- Any change to plain-PORTFOLIO availability semantics.
