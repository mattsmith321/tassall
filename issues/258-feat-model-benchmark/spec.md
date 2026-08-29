# Allow benchmark_ticker to reference a model (#258)

**Type:** feat - MODEL references in `benchmark_ticker`, resolved to the
referenced model's simulated equity curve
**Files:** `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/market_data/market_data.py`,
`src/tassall/contracts.py` (docstrings only), `configs/adm.ini`, tests,
docs (see Docs)
**Prerequisite:** none (#245 and #265 are merged)
**Branch:** feat/model-benchmark  (this PR closes #258)
**Status:** GO v4 (approved for implementation; review #3 GO, its two
non-blocking notes folded)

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
(Model Store), orchestration, and a Market Data coverage-row generalization
for non-PORTFOLIO composite hosts (D7); the composite price assembly itself
already handles the benchmark column unchanged.

## Scope

In scope:

- MODEL refs in `benchmark_ticker` on ANY strategy (not just PORTFOLIO).
- Validation changes in `ModelStore.validate_model_references` and helpers.
- Orchestrator composite-path trigger and synthetic-series assembly for the
  benchmark reference.
- Composite coverage-row generalization to the full checked-role union, so
  non-PORTFOLIO hosts keep their normal trailing diagnostics on the
  composite path (benchmark/risk-free/inflation roles stay excluded).
- A living sample config (`[ADM-MB]` in `configs/adm.ini` using
  `benchmark_ticker: MODEL|TDM`).
- Docs per the Docs section.

Out of scope (see Deferred):

- Multiple simultaneous benchmarks; compare-style output (#259).
- MODEL refs in `risk_free_ticker` / `inflation_ticker` (stay rejected).
- Nested/blend benchmarks (benchmark model containing MODEL refs).
- Composite-path `trade_execution` support beyond `signal_close`.
- Benchmark coverage/leading diagnostics at the host level (the benchmark
  ROLE, real or MODEL, is not coverage-diagnosed; a column shared with a
  checked traded role is still checked via that role; see D7/D8).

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

### D7. Market Data: coverage rows generalized to the checked-role union;
the benchmark ROLE stays outside coverage (revised, reviews #1 and #2)

`fetch_composite`'s price assembly needs no change: `_collect_configs`
already includes `benchmark_ticker` (so the ordered-columns pass picks up
the synthetic benchmark column in stable order) and
`exclude_model_sources=True` already keeps MODEL configs out of the real
fetch. The synthetic benchmark series arrives through the same
`synthetic_series` / `source_frequencies` / `live_indexes` dicts.

Its coverage rebuild DOES change (review #2). `fetch_composite` suppresses
the nested real fetch's coverage emission (`_emit_coverage=False`) and
rebuilds trailing-coverage inputs via `_composite_coverage_rows`, which
iterates `model.tickers` only - sufficient while the composite path was
PORTFOLIO-only (whose checked universe IS `tickers`), but a silent
regression once a non-PORTFOLIO host takes the composite path solely
because its benchmark is MODEL-backed: an XDM/BAA host carries its checked
assets in `possession_tickers` / `offensive_tickers` / `defensive_tickers`
and commonly has empty `tickers`, so its real universe's trailing warnings
would disappear. Fix: `_composite_coverage_rows` iterates the same
checked-role union as `_check_coverage` - `tickers` plus possession,
offensive, and defensive - in that order, with deterministic
de-duplication by column name (first occurrence wins). Internal-gap
validation is unaffected: the nested `fetch(..., _emit_coverage=False)`
still executes `_check_coverage`, and that flag suppresses only the
returned trailing records.

Two implementation notes (review #3, non-blocking):

- The union matches `_check_coverage`'s SET, not its literal iteration
  order (`_check_coverage` sorts alphabetically; this helper keeps the
  role/config order above). Frontier calculation is order-independent, so
  only coverage-gap ordering differs; tests and docs assert the role/config
  order specified here, never alphabetical parity. A small shared
  checked-ticker helper is welcome if it fits the complexity gate.
- Preserve `_check_coverage`'s absent-column behavior when generalizing:
  skip a configured column missing from `availability.columns` rather than
  letting the `.loc` lookup raise a `KeyError` (the current helper assumes
  every `model.tickers` column exists).

Exclusion is by ROLE, not by column. The benchmark, risk-free, and
inflation roles contribute no coverage row - matching `_check_coverage`'s
existing exclusion of reference tickers - so a benchmark-ONLY column (real
or MODEL) is not coverage-diagnosed and its `data_end` never participates
in the open-run `max(valid_ends)` trailing frontier. But in the D5 coincide
case the shared column IS still checked once, via its traded `tickers`
role, exactly as a real benchmark that also belongs to a checked universe
is checked today.

(History: draft v1 proposed adding a benchmark coverage row; review #1
showed that was doubly wrong - the composite coverage machinery emits only
`gap_type="trailing"`, since leading selectability is owned by Simulation
per the 2026-08-14 decision, and a benchmark row's `data_end` would let a
fresher benchmark generate spurious trailing warnings against the traded
set.)

Data problems in the benchmark model are not silent overall: the benchmark
constituent runs as a full backtest under the `f"{label} / {reference}"`
label, and that run logs its OWN coverage gaps and leading-asset shortfalls
through the normal channels at the layer that owns them.

### D8. Warmup/window semantics (decided; revised, review #1)

Mirror #245's constituent handling verbatim; no new machinery. The benchmark
constituent runs with imposed host `start_date`/`end_date`; its own Market
Data warmup fetch reaches back before the imposed start, and its own
Simulation-layer warmup truncation applies, so in the normal case its equity
curve is live from the host's first reporting row (with the 1.0 anchor one
bucket prior).

A data-driven leading shortfall (benchmark model's tickers lack pre-start
history for its warmup) behaves at the host level exactly like a
late-starting REAL benchmark does today: the benchmark column's leading NaN
returns are filled with 0.0 by the existing benchmark-return path, with no
host-level warning. No new fail-fast and no new diagnostic - uniform with
real benchmarks, consistent with the repo's no-strict-coverage posture, and
the shortfall's cause is visible in the constituent run's own logs (D7). A
host-level benchmark-leading diagnostic, if ever wanted, is a separate issue
about benchmarks generally.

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
3. Market Data: D7 checked-role-union generalization of
   `_composite_coverage_rows`, and tests.
4. Config sample (D10), contracts docstrings, docs, decision-log entry.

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
- D8 shortfall case: a benchmark constituent whose curve starts after the
  host's first reporting row runs without error and its leading benchmark
  returns are 0.0-filled, matching the real-benchmark path.

Market Data (`tests/market_data/test_market_data.py` or the coverage tests):

- Non-PORTFOLIO composite host (XDM-shaped, empty `tickers`, universes in
  possession/offensive/defensive) with a stale real universe ticker still
  emits that ticker's normal trailing gap on the composite path.
- Benchmark-role exclusion: a benchmark-only MODEL column contributes no
  coverage row, and an open-run composite with a benchmark fresher than the
  traded set produces no trailing warnings against the traded constituents
  (the benchmark neither defines the frontier nor adds gaps).
- D5 coincide case: the shared column is checked exactly once, via its
  traded `tickers` role (no duplicate row, no benchmark-role row).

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
- `docs/layers/market-data.md`: composite assembly may now include a
  benchmark synthetic column; composite coverage rows generalized to the
  checked-role union (benchmark/risk-free/inflation roles stay outside
  coverage diagnostics).
- `docs/ARCHITECTURE.md`: orchestration/composite-seam description mentions
  the benchmark reference where it describes constituent runs.
- `src/tassall/contracts.py` docstrings (review #1): `Model` ("A PORTFOLIO
  ticker with source MODEL names a flat model constituent") and `PriceData`
  ("Composite PORTFOLIO runs may also contain synthetic MODEL columns") no
  longer describe MODEL columns as PORTFOLIO-constituents-only; update both
  to admit the benchmark slot on any strategy. No dataclass shape changes.
- `docs/USAGE.md` (review #1): the model-of-models section describes MODEL
  tokens as PORTFOLIO `tickers` only; mention the benchmark form.
  (CLAUDE.md was checked and carries no placement statement - no change.)
- `docs/decisions/2026-08.md`: decision entry (placement-rule extension,
  uniform host frequency constraint, coincide-dedup semantics) +
  `docs/DECISIONS.md` index line.

## Files

- `src/tassall/model_store/model_store.py` - placement, reserved set,
  name checks.
- `src/tassall/orchestrator.py` - composite trigger, benchmark assembly.
- `src/tassall/market_data/market_data.py` - `_composite_coverage_rows`
  checked-role-union generalization.
- `src/tassall/contracts.py` - `Model` / `PriceData` docstrings only.
- `configs/adm.ini` - `[ADM-MB]` sample section.
- `tests/model_store/test_model_store.py`, `tests/test_orchestrator.py`,
  `tests/test_model_blend_integration.py`,
  `tests/market_data/test_market_data.py` (or the coverage test file).
- Docs listed above.

## Deferred

- Nested/blend benchmarks (benchmark model containing MODEL refs).
- MODEL refs in `risk_free_ticker` / `inflation_ticker`.
- Multiple simultaneous benchmarks; compare-style output (#259).
- `next_close` support on the composite path (D9; #245 v1 constraint).
- Host-level benchmark coverage/leading diagnostics (real or MODEL
  benchmarks alike; would be its own issue about benchmarks generally).
