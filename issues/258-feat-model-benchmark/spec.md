# Allow benchmark_ticker to reference a model (#258)

**Type:** feat - MODEL references in `benchmark_ticker`, resolved to the
referenced model's simulated equity curve
**Files:** `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/market_data/market_data.py`,
`configs/adm.ini`, tests, docs (see Docs)
**Prerequisite:** none (#245 and #265 are merged)
**Branch:** feat/model-benchmark  (this PR closes #258)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`benchmark_ticker` today can only name a real source ticker (e.g. `YF|SPY`).
Once several tuned models exist, the natural benchmark for a candidate is
another model (e.g. judging anything against MJS-Sixth-Sense-Best), which
currently requires offline work on debug dumps.

#245 landed the model-as-synthetic-price-series substrate: MODEL pseudo-source
references, `resolve_reference`, the Orchestrator composite seam
(`_fetch_composite_prices` / `_constituent_result`), and Market Data's
`fetch_composite` assembly. This change extends that substrate to the
benchmark slot: `benchmark_ticker = MODEL|<Section>` resolves to that model's
simulated equity curve, which then flows everywhere the benchmark series is
used today (metrics, charts, workbook). Downstream layers (Simulation,
Analytics, Presentation) only ever read `model.benchmark_ticker.ticker` as a
column name, so no downstream change is needed - the work is in validation
(Model Store), orchestration, and price assembly (Market Data).

## Scope

In scope:

- MODEL refs in `benchmark_ticker` on ANY strategy (not just PORTFOLIO).
- Validation changes in `ModelStore.validate_model_references` and helpers.
- Orchestrator composite-path trigger and synthetic-series assembly for the
  benchmark reference.
- Composite coverage-row visibility for the MODEL benchmark column.
- A living sample config (`[ADM-MB]` in `configs/adm.ini` using
  `benchmark_ticker: MODEL|TDM`).
- Docs per the Docs section.

Out of scope (see Deferred):

- Multiple simultaneous benchmarks; compare-style output (#259).
- MODEL refs in `risk_free_ticker` / `inflation_ticker` (stay rejected).
- Nested/blend benchmarks (benchmark model containing MODEL refs).
- Composite-path `trade_execution` support beyond `signal_close`.

## Design

All owner-approved decisions from the #258 review (2026-08-29) and the
spec-writing session (2026-08-29):

### D1. Placement rule

`_validate_reference_placement` (model_store.py) currently enforces: MODEL
refs are legal only in `tickers`, and only on a PORTFOLIO model. New rule:

- `tickers`: MODEL refs legal, PORTFOLIO strategy only (unchanged).
- `benchmark_ticker`: MODEL ref legal on ANY strategy.
- `offensive_tickers`, `defensive_tickers`, `possession_tickers`,
  `risk_free_ticker`, `inflation_ticker`: MODEL refs rejected (unchanged).

The error message must name the offending field(s) as today. A model with a
MODEL ref only in `benchmark_ticker` and a non-PORTFOLIO strategy is valid.

### D2. Host frequency constraint applies uniformly (decided)

`_validate_composite_frequency(model.name, model.trading_frequency)` continues
to run whenever ANY MODEL ref exists on the model - benchmark-only refs
included. Rationale: `_build_synthetic_series` resamples the constituent
equity curve to the HOST's `trading_frequency`, and the benchmark column goes
through exactly that machinery; a host frequency outside the composite v1
domain (`D`, `B`, `W-MON`..`W-FRI`, `ME`) would exercise unvalidated
resample/anchor behavior regardless of which slot the ref sits in. One rule,
no benchmark-only carve-out.

### D3. Constituent-side rules reused verbatim

`_validate_one_reference` applies to the benchmark reference unchanged:

- Self-reference rejected (`benchmark_ticker = MODEL|<own name>`, casefolded).
- Flat-only: the referenced benchmark model may not itself contain MODEL refs
  anywhere (#245's v1 flatness rule; `_all_model_configs` on the hydrated
  constituent). Benchmarking against a blend is deferred.
- `_validate_constituent_frequency`: constituent in the composite v1 domain,
  host not finer than constituent, weekly aliases exactly aligned.

MODEL benchmark refs also inherit the existing parse rules: no backfill
chains, no `>` suppression, no chain tails (`_parse_ticker` already enforces
this generically for the MODEL pseudo-source, including `benchmark_ticker`).

### D4. Reserved-name self-collision fix (decided)

`_reserved_reference_names` (model_store.py:1652) adds
`model.benchmark_ticker.ticker.casefold()` unconditionally. That line is
redundant for real benchmarks (the `real_names` collection already includes a
non-MODEL benchmark) and self-colliding for MODEL benchmarks (every
`benchmark_ticker = MODEL|X` model would reject itself). **Delete the
unconditional benchmark line.** No conditional replacement: `real_names`
covers the real-benchmark case; nothing should reserve a MODEL benchmark's
own name against itself.

The rest of the reserved set is unchanged: a benchmark MODEL ref whose name
collides (casefolded) with a DIFFERENT real ticker anywhere on the model, or
with a reserved output name (`model`, `offensive`, `defensive`,
`RESULT_WORKSHEET_NAMES`), still rejects.

### D5. Benchmark ref may coincide with a tickers constituent (decided)

A PORTFOLIO host may name the same model in both `tickers` and
`benchmark_ticker` (blend benchmarked against its own best constituent - the
most natural use). Semantics mirror the real-ticker parallel that works today
(`benchmark_ticker = YF|SPY` with SPY also in `tickers`): same reference,
ONE synthetic column serving both roles.

Rules for `_validate_reference_names`:

- The duplicate check (`_duplicate_folded_names`) applies WITHIN the
  `tickers` slot only. Build it from the tickers-slot MODEL refs, not from
  the union across fields.
- A benchmark MODEL ref that casefold-matches a tickers-slot MODEL ref is
  legal ONLY when the raw spelling is identical. If the casefolded names
  match but spellings differ (e.g. `MODEL|tdm` vs `MODEL|TDM`), reject with
  a clear error telling the user to match the spelling exactly. Rationale:
  downstream reads `model.benchmark_ticker.ticker` verbatim as a column
  name; case-aliasing would either KeyError or require a normalization layer
  this change does not want.
- The Excel-safe name check (`_is_safe_excel_name`) applies to the benchmark
  ref unchanged - its name becomes a price column and flows into the
  workbook like any constituent.

### D6. Orchestrator composite trigger and assembly

`_run_loaded_model` (orchestrator.py:610) currently triggers the composite
path on `any(ticker.source == "MODEL" for ticker in config.tickers)`. New
trigger: tickers OR `benchmark_ticker` has `source == "MODEL"`.

`_fetch_composite_prices` iterates `composite.tickers` for MODEL refs. It now
also processes the benchmark reference when `benchmark_ticker.source ==
"MODEL"`, with dedup: if the benchmark ref's name is already a key in
`synthetic_series` (it coincides with a tickers constituent per D5, identical
spelling guaranteed by validation), skip it - the existing column serves both
roles, and the constituent memo cache would have returned the same run
anyway. Otherwise build its synthetic series exactly like a constituent:
`_constituent_result` (imposed host `start_date`/`end_date`, shared
`_constituent_result_cache`) then `_build_synthetic_series` (resample to host
frequency, 1.0 anchor one bucket prior to first live row), and record its
`source_frequencies` / `live_indexes` entries the same way.

No change to `_constituent_result`, `_build_synthetic_series`, or the memo
cache key. The label for the benchmark constituent run follows the existing
`f"{label} / {reference}"` pattern.

### D7. Market Data: assembly works as-is; coverage rows extended

`fetch_composite` needs no assembly change: `_collect_configs` already
includes `benchmark_ticker` (so the ordered-columns pass picks up the
synthetic benchmark column in stable order) and `exclude_model_sources=True`
already keeps MODEL configs out of the real fetch. The synthetic benchmark
series arrives through the same `synthetic_series` /`source_frequencies` /
`live_indexes` dicts.

One visibility change: `_composite_coverage_rows` iterates `model.tickers`
only, so a MODEL benchmark column would be invisible to the trailing/leading
coverage warnings. Extend it to also emit a row for the benchmark reference
when `benchmark_ticker.source == "MODEL"` and its name is not already covered
by a tickers row (the D5 coincide case must not produce a duplicate row).
Real-benchmark coverage behavior in the composite path is NOT changed by this
spec (that is pre-existing #245 behavior; widening coverage to all real
columns is out of scope).

### D8. Warmup/window semantics (decided)

Mirror #245's constituent handling verbatim; no new machinery. The benchmark
constituent runs with imposed host `start_date`/`end_date`; its own Market
Data warmup fetch reaches back before the imposed start, and its own
Simulation-layer warmup truncation applies, so in the normal case its equity
curve is live from the host's first reporting row (with the 1.0 anchor one
bucket prior). A data-driven leading shortfall (benchmark model's tickers
lack pre-start history for its warmup) surfaces through the existing
flagged-but-kept coverage warnings (via D7) - no new fail-fast, consistent
with the repo's no-strict-coverage posture.

### D9. Inherited composite-path constraint: signal_close

`fetch_composite` raises unless the HOST model's `trade_execution` is
`signal_close` (#245 v1 constraint). This now also applies to any model whose
benchmark is a MODEL ref. Not relaxed here; document it in MODEL-CONFIG
alongside the benchmark-ref rules.

### D10. Sample config

Add an `[ADM-MB]` variant section to `configs/adm.ini`:

```ini
[ADM-MB]
description: ADM benchmarked against the TDM model (MODEL benchmark example)
benchmark_ticker: MODEL|TDM
```

The `[ADM]` base section is NOT modified (frozen example; a MODEL benchmark
would make every plain ADM run also run TDM). `MODEL|TDM` resolves across the
catalog to `configs/tdm.ini` `[TDM]` via `resolve_reference`. Note the plain
form: no trailing `>` (MODEL refs reject backfill syntax).

### Decision-log note

This supersedes (narratively, never by editing) the #245 decision that MODEL
references are legal only in the `tickers` field of a PORTFOLIO model: the
placement rule now admits `benchmark_ticker` on any strategy. Entry goes in
`docs/decisions/2026-08.md` with an index line in `docs/DECISIONS.md`.

## Implementation

Suggested sequencing (single PR, no tiers):

1. Model Store: D1 placement rewrite, D4 reserved-set fix, D5 name-check
   rework, and their tests. `validate_model_references`'s overall flow
   (placement -> host frequency -> names -> per-reference) is unchanged; the
   benchmark ref simply participates because `_reference_fields` already
   includes `benchmark_ticker`.
2. Orchestrator: D6 trigger + benchmark assembly in
   `_fetch_composite_prices`, and tests.
3. Market Data: D7 coverage-row extension, and tests.
4. Config sample (D10), docs, decision-log entry.

## Tests

Model Store (`tests/model_store/test_model_store.py`):

- Placement: `benchmark_ticker = MODEL|X` on a non-PORTFOLIO strategy (XDM)
  validates; on PORTFOLIO validates; MODEL refs in `tickers` on
  non-PORTFOLIO still reject; MODEL refs in `risk_free_ticker`,
  `inflation_ticker`, and the three universe fields still reject with the
  field named.
- Self-reference via `benchmark_ticker` rejects (casefolded).
- Benchmark ref to a model that itself contains a MODEL ref rejects
  (flatness).
- Host frequency outside the composite v1 domain rejects when the ONLY
  MODEL ref is the benchmark (D2).
- Constituent cadence on the benchmark ref: constituent outside the domain
  rejects; host finer than benchmark constituent rejects; mismatched weekly
  aliases reject.
- Reserved names: `benchmark_ticker = MODEL|X` with no other collision
  validates (the D4 self-collision is gone); benchmark ref colliding with a
  different real ticker on the model rejects; benchmark ref matching a
  reserved output name rejects; Excel-unsafe benchmark ref name rejects.
- D5: benchmark ref identical (same spelling) to a tickers constituent on a
  PORTFOLIO validates; casefold-equal but different spelling rejects;
  duplicates WITHIN tickers still reject.

Orchestrator (`tests/test_orchestrator.py` /
`tests/test_model_blend_integration.py`):

- A non-PORTFOLIO model with `benchmark_ticker = MODEL|X` takes the
  composite fetch path and its PriceData contains the synthetic benchmark
  column; `validate_frequency_compatibility` still runs on the result.
- The benchmark constituent runs with imposed host start/end and the
  benchmark column is live from the host's first reporting row in the
  normal case (D8), with the 1.0 anchor one bucket prior.
- D5 coincide case: one constituent run total (memo-cache assertion), one
  column serving both roles, run completes through Analytics with benchmark
  metrics computed off that column.
- End-to-end: an ADM-shaped model with `benchmark_ticker = MODEL|TDM`-style
  fixture runs through Analytics; benchmark-derived metrics/series use the
  synthetic curve (assert the benchmark column equals the constituent's
  resampled equity curve, not any real ticker).

Market Data (`tests/market_data/test_market_data.py` or the coverage tests):

- `_composite_coverage_rows` (via `fetch_composite`) emits a row for the
  MODEL benchmark column; a short benchmark curve produces a
  flagged-but-kept leading/trailing warning, not an error; the D5 coincide
  case emits no duplicate row.

Acceptance criteria:

- Full suite green (`python -m pytest tests/ -v`).
- Real CLI run: `tassall ADM-MB --excel-results` (repo root, frozen example
  catalog) completes; the workbook's benchmark column/series is TDM's equity
  curve; a plain `tassall ADM` run is byte-identical in behavior to before
  (no regression on the non-MODEL benchmark path).
- Local CI gate set passes, including xenon (max-absolute B, CC <= 10) -
  note `_fetch_composite_prices` and `_validate_reference_names` both grow
  branches; extract helpers rather than exceed the gate.

## Constraints

- Hard rules in `CLAUDE.md` apply: contracts stay in `contracts.py` (no
  contract change is expected here); layer boundaries hold (validation in
  Model Store, orchestration/assembly at the Orchestrator/Market Data seam,
  zero Presentation computation); `validate_frequency_compatibility` stays
  immediately after the fetch/`fetch_composite` seam.
- Registry keys and the `MODEL` pseudo-source token are stable; no renames.
- No behavior change for models without MODEL refs, and none for #245
  PORTFOLIO blends beyond the D4 reserved-set deletion (which only removes a
  redundant entry for real benchmarks - verify no existing test depends on
  it).
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10.
- No em-dashes in prose, code, or log strings.

## Docs

On close (same PR):

- `docs/MODEL-CONFIG.md`: `benchmark_ticker` accepts `MODEL|<Section>` on any
  strategy; flat-only; cadence rules; identical-spelling rule for the
  coincide case; signal_close constraint; the `[ADM-MB]` example.
- `docs/layers/model-store.md`: placement rule update, reserved/duplicate
  name-check semantics for the benchmark slot.
- `docs/layers/market-data.md`: composite assembly now includes the
  benchmark synthetic column; coverage-row extension.
- `docs/ARCHITECTURE.md`: orchestration/composite-seam description mentions
  the benchmark reference where it describes constituent runs.
- `docs/decisions/2026-08.md`: decision entry (placement-rule extension,
  uniform host frequency constraint, coincide-dedup semantics) +
  `docs/DECISIONS.md` index line.

## Files

- `src/tassall/model_store/model_store.py` - placement, reserved set,
  name checks.
- `src/tassall/orchestrator.py` - composite trigger, benchmark assembly.
- `src/tassall/market_data/market_data.py` - composite coverage rows.
- `configs/adm.ini` - `[ADM-MB]` sample section.
- `tests/model_store/test_model_store.py`, `tests/test_orchestrator.py`,
  `tests/test_model_blend_integration.py`,
  `tests/market_data/test_market_data.py` (or sibling coverage test file).
- Docs listed above.

## Deferred

- Nested/blend benchmarks (benchmark model containing MODEL refs).
- MODEL refs in `risk_free_ticker` / `inflation_ticker`.
- Multiple simultaneous benchmarks; compare-style output (#259).
- `next_close` support on the composite path (D9; #245 v1 constraint).
- Widening composite coverage rows to all real (non-tickers) columns.
