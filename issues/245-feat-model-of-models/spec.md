# Model-of-models: PORTFOLIO constituents may be models (#245)

**Type:** feat - extend PORTFOLIO so weighted constituents may be model
section names (mixed with tickers), composed via model-as-synthetic-price-series
**Files:** see Files section
**Branch:** feat/model-of-models  (this PR closes #245)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Run N existing models as one weighted portfolio (e.g. 50% MJS-Classic-Best
+ 50% MJS-Vanguard-Best), simulated and reported as a single model: one
equity curve, one metrics block, one Excel workbook. Evidence and prior art
are in issue #245: the offline 50/50 blend of the two family flagships
beats every single model and every single-model approximation (+1.3pp CAGR,
-5.9pp MaxDD vs the best approximation), and PV ("Core-Satellite"),
AllocateSmartly, and BestFolio all ship this feature.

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
- Composite window clipping to the all-constituents-live intersection (D3).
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

All seven open questions from issue #245 were resolved with the owner
(2026-08-28); review #1's blockers were adjudicated with the owner
(2026-08-28) and are folded below. Decisions and rationale:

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
- `MODEL` is NEVER registered in the source registry. The Orchestrator
  resolves all `MODEL` constituents before Market Data fetch; if a `MODEL`
  token ever reaches the Fetcher it fails fast through the existing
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
  flat-only, self-reference, collisions per D8) is factored as a shared
  validator invoked BOTH at hydration and after override application, so
  `--set` / `--sweep tickers=...` cannot bypass it.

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
composite - this requires threading the catalog scope through the
resolution path (or resolving references at the `load()` seam where the
scope is known). A composite and its constituents always resolve from one
catalog.

Plain ticker-basket PORTFOLIOs are legal constituents (they contain no
`MODEL|` tokens). Lifting flat-only later is additive.

### D3. Window imposition and all-constituents-live clipping (owner-approved)

Each constituent runs with `start_date` / `end_date` overridden to the
composite's requested window. Everything else - universe, lookbacks,
`trading_frequency`, `trade_execution`, its derived `warmup_days` - stays
per the constituent's own INI.

- **Imposition path:** the constituent is loaded through the same
  `ModelStore` (catalog-scoped per D2) and the window is applied through
  the existing `_apply_overrides()` path, which preserves derived
  `warmup_days` and re-runs `_finalize_open_run()` against the
  store-scoped `today` - so the composite and its constituents share one
  `today` and `open_run` resolution. A bare `dataclasses.replace()` is NOT
  sufficient (stale `open_run`).
- Constituent `start_balance` is irrelevant by construction: the equity
  curve is consumed through returns, which are scale-invariant.

**All-constituents-live clipping (replaces the v1 claim review #1 refuted):**
the existing PORTFOLIO/Simulation machinery starts a fixed basket when ANY
asset is live and books a missing asset's return as 0.0 - correct and
regression-pinned for plain baskets, wrong for a blend (a 60/40 with one
sleeve live would report 60% of one sleeve plus dead weight, which is not
the blend under evaluation). Therefore, for composites only (any `MODEL`
constituent present):

- After all constituent simulations complete, the Orchestrator computes
  the intersection of constituent live windows: composite live start =
  max(constituent `effective_start`), composite live end =
  min(constituent `effective_end`).
- The composite Model's `start_date` / `end_date` are advanced/retracted
  to that intersection (through the same override/finalize path as above)
  BEFORE the composite simulation runs. Plain-ticker availability inside
  the clipped window then behaves exactly as today.
- Clipping is logged, and requested-vs-effective shortfalls surface
  through the existing `effective_start`/`effective_end` +
  `start_shortfall`/`end_shortfall`-style reporting; never fatal (repo's
  no-strict-coverage stance).
- Because the composite's first period is all-live by construction, the
  first period initializes at target weights via the existing
  `rebal_dates.add(index[0])` behavior - no new drift-state code.
- Simulation-layer semantics and the two regression-pinned tests are
  untouched; the policy lives entirely at the composition seam.

### D3a. Synthetic-series construction: anchor-preserving (new; review #1 finding 2)

`BacktestResult.portfolio_value` starts at the first LIVE period
(`portfolio_value[0] = start_balance * (1 + period_returns[0])`) - the
first real return is already compounded in. A synthetic price series that
begins there would lose that first return to `pct_change()` NaN. The
construction is therefore anchor-preserving:

- synthetic series = an anchor value `1.0` placed one constituent trading
  period BEFORE the constituent's `effective_start` (on the constituent's
  own period grid), followed by `cumprod(1 + period_returns)` - i.e.
  `portfolio_value / start_balance` with a prepended `1.0` anchor row.
- The anchor row is a real price value in the merged `prices` frame (so
  the composite's `pct_change` recovers the constituent's first return)
  but is NOT genuine availability: `availability` at the anchor row is
  False, and the anchor must not enter `observation_bounds` as a first
  observation or otherwise move a constituent's live start earlier. D3's
  clipping uses `effective_start`, not the anchor, so the anchor cannot
  advance the composite window.
- The merge may enlarge the composite's price index to hold anchor rows
  (PORTFOLIO `warmup_days` is 0, so the fetched frame starts near
  `start_date`; anchor labels can precede it). All merged frames stay
  index-aligned (D6).
- An acceptance test asserts the FIRST composite period return equals the
  hand-computed weighted combination of the constituents' first returns -
  not just later periods.

### D4. Frequency compatibility: direct cadence check (owner-approved, revised)

Review #1 established that `validate_frequency_compatibility()` has no
general cadence comparison (it only rejects `"ME"` sources under a fixed
sub-monthly set, and the `source_frequencies` vocabulary is documented as
`"D"`/`"ME"` only). Rather than teach the general validator a weekly
vocabulary, compatibility for composites is enforced by a NEW direct check
at the composition seam, where constituent `trading_frequency` values are
known exactly:

- Rule: the composite's `trading_frequency` must be coarser-or-equal to
  every constituent's, with cadence rank `D`/`B` < `W-*` < `ME`.
- Weekly handling: bare `W` normalizes to `W-FRI` (existing input-seam
  convention). A weekly composite over a weekly constituent requires the
  SAME anchor alias (`W-FRI` vs `W-THU` mismatch is rejected) - weekly
  grids with different anchors do not align.
- Violations are a clear pre-simulation error naming both frequencies.
- Synthetic columns report into `PriceData.source_frequencies` using the
  EXISTING documented vocabulary: `"ME"` for monthly constituents, `"D"`
  otherwise (weekly/daily are both sub-monthly for the general validator's
  purposes). The general validator continues to run unmoved on the merged
  PriceData and needs no changes.

`trading_calendar`: the composite's canonical calendar derives from its
real fetched tickers (risk-free and benchmark at minimum are always real
in v1) and is KEPT UNCHANGED by the merge. Review #1 confirmed there is no
reusable post-fetch "calendar definer" hook, and `_build_trading_calendar()`
does not consider PORTFOLIO tickers as definers - so unchanged-by-merge is
both the correct mechanism and the cheap one. A test covers a synthetic
period label absent from the real price index (calendar stays a
sorted/unique subset of the enlarged index; no synthetic label enters it).

### D5. trade_execution ownership (owner-approved)

Constituents run with their own INI `trade_execution`, never coerced -
execution basis is part of a constituent's validated identity. PORTFOLIO
is currently restricted to `signal_close`; the composite therefore runs
`signal_close`, and the merge API asserts that precondition, which is why
`execution_prices` / native execution provenance remain untouched by the
merge. For model constituents the execution basis is baked into their
returns. Documented in MODEL-CONFIG and the layer doc.

### D6. The composition seam and the merge API (revised per review #1 finding 4)

The Orchestrator conducts. Review #1 finding 10's factoring is adopted:
the current `_execute_loaded_run()` returns only a summary record, so a
small result-producing single-run helper is extracted from it, and
composition uses separate helpers for reference resolution, real-only
fetch-model construction, synthetic anchoring, and the merge - keeping
every function within the xenon gate.

1. Hydrate the composite; the shared validator (D1/D2/D8) runs; the
   cadence check (D4) runs against the hydrated constituents.
2. For each `MODEL` constituent: load via the catalog-scoped path, impose
   the window (D3), and run it through the extracted single-run helper
   (fetch -> coverage logging -> frequency validation -> strategy.run),
   consulting the memo first (D7).
3. Build each synthetic series per D3a; compute the D3 intersection and
   re-window the composite.
4. **Real-only fetch:** `_collect_configs()` would hand `model.tickers`
   (including MODEL tokens) to the Fetcher, so the Orchestrator constructs
   an explicit real-only fetch model - the composite minus its `MODEL`
   constituents (plain tickers, risk-free, benchmark, inflation) - and
   calls `MarketData.fetch()` on that. The direct-Fetcher failure for a
   MODEL token remains the tested backstop, not the mechanism.
5. Merge the synthetic columns into the fetched `PriceData` via a NEW
   Market Data-owned API (`MarketData.merge_synthetic_series(...)`):
   PriceData surgery lives in the layer that owns the contract. The merge
   preserves EVERY PriceData invariant:
   - `prices` / `returns` / `availability` share one index and one column
     universe after the merge; the index may be enlarged by anchor rows
     and by constituent period labels absent from the real index.
   - `availability` for synthetic columns is captured BEFORE any fill:
     True exactly on the constituent's live period labels (anchor row
     False; leading rows before its live start False; trailing rows after
     its live end False).
   - `prices` are ffilled after availability capture; `returns` equal
     `prices.pct_change()` of the merged ffilled frame.
   - `date_range` equals the merged price index bounds.
   - `source_tickers`, when present for any real backfill chain, is
     reindexed/extended so its index and columns still match `prices`.
   - `observation_bounds` covers every synthetic column with its genuine
     first/last live points (anchor excluded); `tickers` and
     `source_frequencies` cover every synthetic column (D4 vocabulary).
   - A constituent ending before the composite's requested end produces
     the required trailing `coverage_gaps` records - but D3's clipping
     retracts the composite window to min(constituent `effective_end`),
     so a stale ffilled sleeve can never be traded inside the live window.
   - `trading_calendar` remains sorted, unique, unchanged by the merge,
     and a subset of the (enlarged) price index.
   - The API asserts the `signal_close` precondition (D5) and leaves
     `execution_prices` / `native_observations` / `terminal_observations`
     untouched.
6. `validate_frequency_compatibility` runs on the merged PriceData in the
   same guardrail position as today (unchanged, per D4).
7. The PORTFOLIO strategy runs verbatim - constituent columns are assets.

`contracts.py` changes are docstring-level plus (if needed) optional
fields; ALL dataclasses stay in `contracts.py`.

### D7. Sweeps and the constituent memo (owner-approved, revised)

**`portfolio_weights` sweeping is a nested projection, not a parser tweak**
(review #1 finding 5): `portfolio_weights` is `PortfolioConfig.weights`,
not a `Model` field; `_coerce_value()` derives valid names from `Model`;
`_parse_sweep_arg()` special-cases only LBP weight aliases; and the
Orchestrator's `_partition_overrides()` / `_apply_overrides()` know only
Model, LBP, and scalar-TAA targets. The spec therefore requires:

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

**Constituent-result memo** (required; precision per review #1 finding 9):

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

### D8. Synthetic column identity: reject collisions (owner-approved; review #1 finding 7)

Constituent section names become pandas column keys and reach the Excel
workbook. Hydration-time validation (part of the shared D1 validator, so
it also runs post-override) rejects the composite with a clear
`ModelError` when a referenced section name:

- duplicates another `MODEL` reference in the same composite,
- collides with any real ticker in the composite's resolved universe
  (plain constituents, risk-free, benchmark, inflation - the same
  per-asset column universe the unified DataFrames use),
- collides with a reserved unified column key (`model`, `offensive`,
  `defensive`) or the benchmark column key,
- is Excel-unsafe: longer than 31 characters or containing any of
  `[ ] : * ? / \`.

Reject-don't-rename (owner decision): the owner controls section names;
auto-renaming machinery would hide a problem better surfaced. Tests cover
each rejection class.

## Implementation

Tiers, each leaving the suite green:

1. **Parsing and validation (Model Store + shared validator).** `MODEL|`
   token parsing; D1 placement rules; backfill bypass (explicit and
   implicit); D2 catalog-scoped resolution and flat-only/existence/
   self-reference ordering; D8 collision matrix; the shared validator
   callable from both hydration and the post-override seam. Tests at this
   tier need no simulation.
2. **Composition (Orchestrator + Market Data).** Extract the
   result-producing single-run helper from `_execute_loaded_run()`;
   constituent execution with imposed windows via `_apply_overrides()`;
   the memo (keying/reset per D7); D3a anchored synthetic series; D3
   intersection clipping; D4 cadence check; real-only fetch-model
   construction; the merge API with the full D6 invariant set; Fetcher
   backstop test; post-override validation wiring.
3. **Reporting and sweeps.** Verify constituent columns flow through the
   unified DataFrames and workbook (section names as asset labels,
   workbook builds); the D7 nested `portfolio_weights` projection through
   CLI and Orchestrator; memo-effectiveness under a weights sweep.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. New coverage:

- **Model Store / validator:** MODEL token parse (source="MODEL", section
  name preserved); rejection matrix - MODEL token in ASSET/TAA fields and
  reference slots, explicit backfill/validity syntax, implicit
  `backfills.ini` bypass; missing section; flat-only; self-reference
  rejected before recursion; catalog-scope resolution (composite +
  constituent from one per-call `config_dir`); weights count over mixed
  baskets; D8 collision matrix (duplicate ref, real-ticker collision,
  reserved keys, >31 chars, illegal characters); post-override
  enforcement (`--set tickers=MODEL|...` into a non-PORTFOLIO or invalid
  reference is rejected).
- **Composition (deterministic, offline):** blend two CSV-backed ASSET
  models with known return series; assert the composite's period returns
  equal the hand-computed weighted combination (50/50 and 60/40),
  INCLUDING the first composite period (D3a anchor); mixed basket (one
  model + one plain ticker); drift + rebalance semantics match existing
  PORTFOLIO math on the synthetic columns.
- **Window clipping (D3):** a late-starting constituent clips the
  composite's live start to the intersection with a logged shortfall (not
  an error, and NOT the plain-basket any-asset behavior); an
  early-ending constituent clips the live end; the two regression-pinned
  plain-PORTFOLIO tests still pass untouched.
- **Cadence check (D4):** D (and B) composite over a W constituent
  rejected; W composite over ME constituent rejected; ME over W and ME
  over ME pass; W-FRI over W-FRI passes; W-FRI over W-THU rejected; bare
  `W` normalizes to `W-FRI` before comparison.
- **Merge invariants (D6):** aligned indexes/columns across the three
  frames; availability-before-fill for synthetic columns (anchor False,
  leading False, trailing False); `returns == prices.pct_change()`;
  `date_range` equals merged bounds; `source_tickers` reindexed when a
  real backfill chain is present; trailing `coverage_gaps` for an
  early-ending constituent; `trading_calendar` unchanged, sorted, unique,
  subset of the enlarged index, with a synthetic period label absent from
  the real index; `signal_close` precondition asserted; execution
  surfaces untouched.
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
  neither); Presentation computes nothing;
  `validate_frequency_compatibility` stays immediately post-fetch in the
  Orchestrator, unchanged, now receiving the merged PriceData. The D3
  clipping and D4 cadence check live at the composition seam
  (Orchestrator), not inside Simulation.
- Registry keys are stable: no new strategy key; `MODEL` is a reserved
  pseudo-source that must never enter the source registry.
- Plain-PORTFOLIO behavior is regression-pinned and untouched (see Scope).
- The `next_close` execution tail rules are untouched: synthetic series
  are built from live post-warmup equity curves only, never from
  execution surfaces; the merge asserts the `signal_close` precondition.
- Factoring (review #1 finding 10): extract a result-producing single-run
  helper from `_execute_loaded_run()`; separate helpers for reference
  resolution, real-only fetch-model construction, synthetic anchoring,
  merge, and the nested override projection; each new helper gets
  targeted unit coverage; xenon max-absolute B, CC <= 10 throughout.
- CI gate set: ruff format, ruff check, mypy src/, pytest, xenon,
  pip-audit.

## Docs

- `docs/layers/model-store.md` - token grammar addition (`MODEL|`,
  placement rules, flat-only, backfill bypass), catalog-scoped
  resolution, the shared validator and its post-override seam, D8
  collision policy.
- `docs/layers/market-data.md` - the merge API and its invariant set,
  synthetic-series anchoring, frequency-vocabulary mapping,
  calendar-unchanged-by-merge.
- `docs/layers/strategies.md` - PORTFOLIO section: model constituents,
  window clipping semantics for composites vs plain baskets (D3),
  execution-basis ownership (D5).
- `docs/layers/simulation.md` - only if the shortfall reporting wording
  needs a composite note; Simulation code is untouched.
- `docs/ARCHITECTURE.md` - orchestration flow note for composite runs.
- `docs/MODEL-CONFIG.md` - INI field reference: `tickers:` with `MODEL|`
  tokens, worked example, collision rules, sweepable `portfolio_weights`.
- `docs/USAGE.md` - brief: running and sweeping a blend.
- `docs/DECISIONS.md` - new dated entry: model-of-models direction (extend
  PORTFOLIO, MODEL| grammar, flat-only v1, all-live clipping for
  composites, composition at the Orchestrator/Market Data seam); notes
  #258/#259 as the split-out consumers. Never edit old entries.

## Files

Expected to change (implementation may add helpers within these areas):

- `src/tassall/contracts.py` (docstrings; optional fields if needed)
- `src/tassall/model_store/model_store.py` (+ the shared validator's home)
- `src/tassall/orchestrator.py`
- `src/tassall/market_data/market_data.py` (merge API)
- `src/tassall/market_data/__init__.py` (exports, if the API surfaces there)
- `src/tassall/presentation/cli.py` (nested `portfolio_weights` sweep target)
- `tests/model_store/test_model_store.py`, `tests/test_orchestrator.py`,
  `tests/market_data/test_market_data.py`, `tests/test_integration.py`,
  `tests/presentation/test_cli_sweep.py` (+ new test modules where the
  conventions call for them)
- Docs per the Docs section

## Deferred

- Benchmark-as-model (#258; shares the resolution substrate and grammar).
- Multi-model comparison output (#259).
- Nested blends / recursion depth > 1; cycle detection (unnecessary under
  flat-only).
- Namespaced sweep overrides into constituents; sweeping `PortfolioConfig`
  fields other than `portfolio_weights`.
- Dynamic (non-static) blend weights; AllocateSmartly-style tranching.
- Cross-process constituent-memo sharing.
- Any change to plain-PORTFOLIO availability semantics.
