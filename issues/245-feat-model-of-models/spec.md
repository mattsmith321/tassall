# Model-of-models: PORTFOLIO constituents may be models (#245)

**Type:** feat - extend PORTFOLIO so weighted constituents may be model
section names (mixed with tickers), composed via model-as-synthetic-price-series
**Files:** see Files section
**Branch:** feat/model-of-models  (this PR closes #245)
**Status:** draft v1 (pre-Codex-review)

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
- Standard single-model reporting for the composite, with constituents
  appearing as the per-asset columns.
- Sweeping the composite's own fields (`portfolio_weights` above all).

**Out of scope** (see also Deferred)

- Benchmark-as-model (#258) - but the token grammar and the resolution
  mechanism built here are shaped for that consumer too.
- Multi-model comparison output (#259).
- Nested blends (model-referencing constituents), namespaced sweeps into
  constituents, dynamic weights, AllocateSmartly-style tranching.

## Design

All seven open questions from issue #245 were resolved with the owner
(2026-08-28). Decisions and rationale:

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
entirely. Reusing the token grammar also hands #258 its syntax for free
(`benchmark_ticker: MODEL|...` later, same grammar, different slot).

Mechanics:

- `ModelStore._parse_ticker` yields a normal `TickerConfig` with
  `source="MODEL"` and `ticker=<Section-Name>`. No `TickerConfig` schema
  change; `MODEL` is a value, not a new field.
- `MODEL` is NEVER registered in the source registry. The Orchestrator
  resolves all `MODEL` constituents before Market Data fetch; if a `MODEL`
  token ever reaches the Fetcher it fails fast through the existing
  unregistered-source `ValueError` (this is the enforcement backstop, and a
  test pins it).
- Backfill chains (`>`) and validity windows on a `MODEL` token are
  rejected at parse time (no meaning for a simulated series).
- v1 placement: `MODEL|` tokens are legal ONLY in the `tickers:` field of a
  `strategy: PORTFOLIO` model. Anywhere else (ASSET/TAA ticker fields,
  risk-free, benchmark, inflation, universe lists) is a hydration-time
  `ModelError` naming the offending field. (#258 will relax the benchmark
  slot.)

### D2. Flat-only recursion (owner-approved)

A constituent must be a model that runs standalone today. At hydration,
ModelStore loads each referenced section and rejects the composite with a
clear `ModelError` if:

- the referenced section does not exist in the catalog (same `config_dir`
  resolution as any `tassall <name>` run),
- the referenced model itself contains any `MODEL|` reference (flat-only;
  this also makes cycles structurally impossible - no cycle detection
  machinery),
- the reference names the composite itself (degenerate case of the above).

Plain ticker-basket PORTFOLIOs are legal constituents (they contain no
`MODEL|` tokens). Lifting flat-only later is additive.

### D3. Window imposition; constituent settings otherwise untouched (owner-approved)

Each constituent runs with `start_date` / `end_date` overridden to the
composite's requested window. Everything else - universe, lookbacks,
`trading_frequency`, `trade_execution`, its derived `warmup_days` - stays
per the constituent's own INI. Warmup needs no new machinery: pre-start
history is fetched from `warmup_days` as in any standalone run, and each
constituent truncates per its own warmup/data readiness.

- `open_run` / `today` resolution for the constituent follows the imposed
  window through the existing resolution path (the composite and its
  constituents share one `today`).
- Constituent `start_balance` is irrelevant by construction: the equity
  curve is consumed through returns, which are scale-invariant.
- A constituent whose effective start lands later than the composite's
  requested start yields leading NaNs in its synthetic series. These flow
  through the existing availability/leading-shortfall machinery: flagged
  and reported, never fatal (per the repo's no-strict-coverage stance).
- The composite's live window starts when ALL constituents (and any plain
  tickers) are live - PORTFOLIO holds every asset always, so the existing
  Simulation dead-zone clipping applies with all-assets-required
  semantics. `effective_start` / `start_shortfall` report the outcome.

### D4. Calendar alignment via the existing frequency validator (owner-approved)

A constituent's synthetic series lives on its own trading-frequency
period-end dates (its live simulation index). The synthetic series reports
its native frequency as the constituent's `trading_frequency` into
`PriceData.source_frequencies`; `Orchestrator.validate_frequency_compatibility`
(which must keep running unmoved, immediately after fetch/merge) then
rejects a composite finer than any constituent exactly as it rejects a
weekly model over real monthly source data. No new validation code paths.
Coarser-or-equal composites work through the normal resample-`.last()`
path in the PORTFOLIO strategy. The practical case (ME composite over ME
constituents) is the trivial one.

Synthetic columns are never trading-calendar definers: the composite's
`trading_calendar` derives from its real fetched tickers (risk-free and
benchmark at minimum are always real in v1). The merge step must exclude
synthetic tickers from calendar-definer detection the same way off-calendar
sources are excluded today.

### D5. trade_execution ownership (owner-approved)

Constituents run with their own INI `trade_execution`, never coerced -
execution basis is part of a constituent's validated identity. The
composite's own `trade_execution` field applies only to its plain-ticker
constituents (verbatim existing PORTFOLIO behavior). For model
constituents the basis is already baked into their returns. Documented in
MODEL-CONFIG and the layer doc; no new validation.

### D6. Reporting: constituents are the per-asset columns (owner-approved)

Each constituent enters the pipeline as an asset whose column key is its
section name. The existing unified derived DataFrames (per-asset returns,
drawdown, annual returns) and workbook sheets then provide per-constituent
attribution with zero new Presentation code paths ("Presentation does zero
computation" holds). No dedicated attribution sheets in v1; deeper
drill-down = run the constituent standalone.

### D7. Sweeps: composite-level only, with a constituent-result memo (owner-approved)

- In: sweeping the composite's own INI fields via the existing sweep
  machinery, `portfolio_weights` above all (e.g.
  `--sweep "portfolio_weights={50 50,60 40,70 30}"`). If the existing
  sweep expansion cannot carry a space-separated int-list value, extend it
  minimally to do so.
- Out: namespaced overrides reaching inside a constituent. Tuning a
  constituent = sweep it standalone, then blend the tuned result.
- Constituent-result memo (required): within one `run_batch()` invocation,
  a constituent simulation is keyed by (section name, imposed window,
  config_dir/catalog identity) and executed once; sweep points reuse the
  memoized result. Precedent: the PriceData batch memo. Parallel workers
  may hold per-process memos in v1 (same as the PriceData memo's
  per-process behavior); cross-process sharing is not required.

### Composition seam and layer boundaries

The Orchestrator conducts (it already owns cross-layer sequencing and the
post-fetch validation seam):

1. Hydrate the composite; ModelStore performs D1/D2 validation.
2. For each `MODEL` constituent: load the referenced model, impose the
   window (D3), and run it through the same internal single-run path
   (fetch -> coverage logging -> frequency validation -> strategy.run),
   consulting the memo first (D7).
3. Extract the constituent's synthetic series: `BacktestResult.portfolio_value`
   (live post-warmup index, NaN-free by construction) becomes an adj_close
   price column named by the section name.
4. Fetch the composite's real tickers (plain constituents, risk-free,
   benchmark, inflation) through `MarketData.fetch()` as normal.
5. Merge the synthetic columns into the fetched `PriceData` via a NEW
   Market Data-owned API (`MarketData.merge_synthetic_series(prices,
   series_by_name, frequencies_by_name)` or equivalent): PriceData surgery
   lives in the layer that owns the contract, not in the Orchestrator.
   The merge maintains every PriceData invariant: availability captured
   before ffill (leading NaNs of a late-starting constituent = genuinely
   unavailable), prices ffilled after, returns = pct_change of ffilled
   prices, `source_frequencies` extended per D4, `observation_bounds`
   extended from the synthetic series' first/last points,
   `trading_calendar` unchanged (D4), synthetic tickers appended to
   `PriceData.tickers`.
6. `validate_frequency_compatibility` runs on the merged PriceData in the
   same guardrail position as today.
7. The PORTFOLIO strategy runs verbatim - constituent columns are assets.

`contracts.py` changes are docstring-level plus (if needed) optional
fields; ALL dataclasses stay in `contracts.py`. No layer skips or
cross-reaches: Orchestrator hands contracts between layers; the only new
inter-layer surface is the Market Data merge API.

## Implementation

Tiers, each leaving the suite green:

1. **Parsing and validation (Model Store).** `MODEL|` token parsing, D1
   placement rules, D2 flat-only/existence/self-reference checks, weight
   count already covering mixed baskets (it counts `tickers:` entries of
   both kinds). Tests at this tier need no simulation.
2. **Composition (Orchestrator + Market Data).** Constituent execution
   with imposed windows, the memo, synthetic-series extraction, the
   Market Data merge API with full invariant preservation, frequency
   reporting, calendar-definer exclusion, fail-fast backstop for a MODEL
   token reaching the Fetcher.
3. **Reporting and sweeps.** Verify constituent columns flow through the
   unified DataFrames and workbook (section names as asset labels); make
   `portfolio_weights` sweepable if the existing expansion cannot already
   carry it; memo-effectiveness under a weights sweep.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. New coverage:

- **Model Store:** MODEL token parse (source="MODEL", section name
  preserved, case respected); rejection matrix - MODEL token in ASSET/TAA
  fields, in risk-free/benchmark/inflation slots, with backfill chain or
  validity window; missing section; constituent containing MODEL refs
  (flat-only); self-reference; weights count over mixed baskets.
- **Composition (deterministic, offline):** blend two CSV-backed ASSET
  models with known return series and assert the composite's period
  returns equal the hand-computed weighted combination (50/50 and 60/40);
  mixed basket (one model + one plain ticker); drift + rebalance semantics
  match the existing PORTFOLIO math on the synthetic columns.
- **Window/warmup:** a constituent whose effective start is later than the
  composite's requested start produces a flagged leading shortfall and a
  clipped composite `effective_start`, not an error.
- **Calendar:** a weekly composite over a monthly constituent is rejected
  by `validate_frequency_compatibility`; an ME composite over W and ME
  constituents passes.
- **Fail-fast backstop:** a MODEL-source TickerConfig reaching the Fetcher
  raises the unregistered-source error.
- **Memo:** a 3-point weights sweep simulates each constituent exactly
  once (spy/counter), and results are identical to unmemoized runs.
- **Reporting smoke:** composite workbook builds; per-asset columns keyed
  by section names present in the unified DataFrames.

**Acceptance criteria**

- Full suite green (`python -m pytest tests/`).
- Real CLI run: a lab-style blend INI in `configs/` test fixtures (or a
  temporary INI) runs end-to-end via `tassall <name> --excel-results` and
  produces a workbook whose asset columns are the constituent section
  names. (The real MJS blend validation happens in the lab post-merge;
  engine acceptance uses committed CSV-backed constituents so it runs on a
  clean checkout.)
- A `portfolio_weights` sweep over a blend runs and the constituent memo
  holds (log or counter evidence).
- Local CI gate set clean (see Constraints).

## Constraints

- ALL dataclasses stay in `src/tassall/contracts.py`; never split it.
- Layer boundaries per `docs/ARCHITECTURE.md`: warmup truncation only in
  Simulation; `shift(1)` only in Allocation (PORTFOLIO path takes neither);
  Presentation computes nothing; `validate_frequency_compatibility` stays
  immediately post-fetch in the Orchestrator, now covering the merged
  PriceData.
- Registry keys are stable: no new strategy key; `MODEL` is a reserved
  pseudo-source that must never enter the source registry.
- The `next_close` execution tail rules are untouched: constituent
  simulations own their execution basis internally; synthetic series are
  built from live post-warmup equity curves only, never from execution
  surfaces.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 -
  watch the merge routine and the orchestrator composition path; factor
  helpers early.
- CI gate set: ruff format, ruff check, mypy src/, pytest, xenon,
  pip-audit.

## Docs

- `docs/layers/model-store.md` - token grammar addition (`MODEL|`,
  placement rules, flat-only), hydration validation.
- `docs/layers/market-data.md` - the merge API, synthetic-series
  invariants, frequency reporting, calendar-definer exclusion.
- `docs/layers/strategies.md` - PORTFOLIO section: model constituents,
  execution-basis ownership (D5).
- `docs/ARCHITECTURE.md` - orchestration flow note for composite runs.
- `docs/MODEL-CONFIG.md` - INI field reference: `tickers:` with `MODEL|`
  tokens, worked example.
- `docs/USAGE.md` - brief: running and sweeping a blend.
- `docs/DECISIONS.md` - new dated entry: model-of-models direction (extend
  PORTFOLIO, MODEL| grammar, flat-only v1, composition at the
  Orchestrator/Market Data seam); notes #258/#259 as the split-out
  consumers. Never edit old entries.

## Files

Expected to change (implementation may add helpers within these areas):

- `src/tassall/contracts.py` (docstrings; optional fields if needed)
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/market_data/market_data.py` (merge API)
- `src/tassall/market_data/__init__.py` (exports, if the API surfaces there)
- `src/tassall/presentation/cli.py` (only if `portfolio_weights` sweep
  expansion needs extending)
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
- Namespaced sweep overrides into constituents.
- Dynamic (non-static) blend weights; AllocateSmartly-style tranching.
- Cross-process constituent-memo sharing.
