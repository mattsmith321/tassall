# TASSALL Architecture Reference
# Tactical ASSet ALLocation — Layer Stack, Contracts, and Cross-Layer Invariants
# Last updated 2026-08-15

This document is the **big picture**: the layer stack, the contracts that
connect layers, the invariants that span layers, and how a run is
orchestrated. It deliberately does not describe how any individual layer
works inside.

Where detail lives:

| Topic | Document |
|-------|----------|
| Per-layer behavior, pipelines, contracts, layer decisions | `docs/layers/<layer>.md` |
| Architectural decision log with rationale | `docs/DECISIONS.md` |
| Build status, agent guardrails, DO/DON'T | `docs/AGENTS.md` |
| Contract field definitions and semantics | docstrings in `src/tassall/contracts.py` |

If this file and a layer doc ever disagree on layer internals, the layer
doc wins — and this file should be corrected to stop covering that ground.

---

## Project Context

TASSALL is a Python backtesting engine for Tactical Asset Allocation (TAA)
strategies, specifically Dual Momentum variants. It is a single-project
application (not a library). `fin-ds` (a prior market data library) is
absorbed directly as the internal package `tassall/market_data/`.

TAA strategies are built around three asset universes:

- **Possession Universe** — determines offensive vs defensive stance
  (absolute momentum check, "Gate 1"; derived from the offensive universe
  when not configured — see `docs/layers/signals.md`)
- **Offensive Universe** — risk-on assets ranked by relative momentum
- **Defensive Universe** — risk-off assets ranked by relative momentum

---

## Core Terminology

These definitions are binding throughout the codebase, documentation, and
agent context. Do not use these terms loosely or interchangeably.

### Strategy
A **strategy** is the algorithm: the rules for computing indicators,
ranking assets, determining possession, and applying override logic. It is
code. It is versioned. It is stable relative to any individual model run.

A strategy is identified in config by a short string key (e.g. `"XDM"`).
That key maps to a concrete Python class via the strategy registry. The key
is the stable external contract; the class name is an internal
implementation detail.

### Model
A **model** is a parameterized instance of a strategy: specific tickers,
lookback periods, thresholds, and simulation parameters. It is
configuration. It is variable. It is user-defined.

A model is defined as an INI section and hydrated into a `Model` dataclass
by the Model Store layer (resolution grammar and hydration:
`docs/layers/model-store.md`).

**Analogy:** Strategy is the class. Model is the constructor arguments.

### Strategy Registry
The registry is the single mapping from config string keys to strategy
classes. It lives in `src/tassall/strategies/__init__.py`:

```python
STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM":       ExtendedDualMomentum,
    "ASSET":     BuyAndHoldAsset,
    "PORTFOLIO": BuyAndHoldPortfolio,
    "BAA":       BoldAssetAllocation,
}
```

Rules:
- Registry keys are stable external identifiers — treat them as a public contract.
- Class names are internal — rename freely without breaking configs.
- A config referencing an unregistered key fails fast with a clear error at
  orchestration time.
- Adding a new strategy = add a class + add one line to the registry.

---

## Strategy Families

Every strategy implements `BaseStrategy.run(prices, model) -> BacktestResult`.
How much of the layer stack a strategy uses depends on its family:

- **TAA strategies** (`XDM`, `BAA`) extend `TAABaseStrategy`, which runs the
  full signal pipeline: Indicator → Signal → Decision → Allocation →
  Simulation.
- **Buy-and-hold strategies** (`ASSET`, `PORTFOLIO`) bypass the signal
  pipeline entirely: `buy_and_hold.py` constructs stub
  `IndicatorData`/`SignalData`/`DecisionData` contracts and its own
  constant/target-weight `AllocationSeries` (no shift — there is no
  signal-driven decision to lag), then calls Simulation directly.

**Simulation is the one layer no strategy bypasses.** Downstream of
`strategy.run()`, the Orchestrator, Analytics, and Presentation treat all
families identically — they only read `BacktestResult`.

Family behavior, layer injection, and buy-and-hold weight mechanics:
`docs/layers/strategies.md`.

---

## Project Structure

```
tassall/                          ← repo root
├── pyproject.toml                ← single source of truth for deps, tools, metadata
├── README.md
│
├── docs/
│   ├── ARCHITECTURE.md           ← this file (big picture only)
│   ├── DECISIONS.md              ← architectural decision-log index
│   ├── AGENTS.md                 ← agent orientation: build status, conventions, DO/DON'T
│   ├── decisions/                ← monthly decision-log shards (oldest first)
│   └── layers/                   ← per-layer deep-dive documents (one per layer)
│
├── tassall.toml                  ← app-operation config (CWD-discovered; not models)
│
├── src/tassall/
│   ├── config.py                 ← pure tassall.toml loader; no global singleton
│   ├── contracts.py              ← ALL typed dataclasses (shared layer contracts)
│   ├── orchestrator.py
│   ├── strategies/               ← STRATEGY_REGISTRY (__init__.py), BaseStrategy /
│   │                               TAABaseStrategy, and concrete strategy classes
│   ├── market_data/              ┐
│   ├── model_store/              │
│   ├── indicators/               │
│   ├── signals/                  │  one package per layer — the file inventory
│   ├── decisions/                │  and each file's role live in that layer's
│   ├── allocation/               │  doc (docs/layers/<layer>.md, Files section)
│   ├── simulation/               │
│   ├── analytics/                │  analytics.py (per-run metrics) +
│   │                             │  batch.py (cross-run Score)
│   └── presentation/             ┘
│
├── tests/                        ← mirrors src/tassall/ structure; shared fixtures
│                                   in conftest.py / fixtures.py
│
├── configs/                      ← model INI configs; full layout and resolution
│                                   scope in docs/layers/model-store.md
├── data/                         ← tracked data root; CSV return series live in CSV/
│                                   (date,return); user sources use workspace data/<KEY>
└── output/                       ← backtest results, Excel exports (gitignored)
```

### Naming Conventions
- All Python files and folders: `snake_case`
- The entry point file for each layer package is named after its folder:
  `indicators/indicators.py`, `signals/signals.py`, etc.
- `contracts.py` is a single flat file at the package root — do not scatter
  dataclasses into layer folders.
- Config string keys (strategy identifiers, source registry keys):
  `UPPER_CASE` short codes (e.g. `XDM`, `YF`, `FRED`)

---

## Layer Stack

The stack is ordered by **first use in a run** — read it top to bottom to
follow how a backtest executes. From Indicator down, each layer consumes
the contract from the layer above and produces the one below; no layer
skips a contract or reaches across layer boundaries. Two entries are
special: Model Store's output (`Model`) is read by every layer below it,
and Strategies is the dispatcher that owns the pipeline slice beneath it
rather than a contract-transforming stage.

```
┌─────────────────────────────────────────────────────────────┐
│  MODEL STORE          Resolve, validate, hydrate INI models │
│                       → Model (read by every layer below)   │
├─────────────────────────────────────────────────────────────┤
│  MARKET DATA          Fetch, cache, splice, validate prices │
│                       → PriceData                           │
├─────────────────────────────────────────────────────────────┤
│  STRATEGIES           Dispatch by STRATEGY_REGISTRY key;    │
│                       run() owns the layers below — TAA     │
│                       uses all of them, buy-and-hold skips  │
│                       to Simulation                         │
├─────────────────────────────────────────────────────────────┤
│  INDICATOR            Compute indicator scores per universe │
│                       (owns all resampling)                 │
│                       → IndicatorData                       │
├─────────────────────────────────────────────────────────────┤
│  SIGNAL "Playbook"    Possession stance (Gate 1) + top-N    │
│                       asset selection, pure rules           │
│                       → SignalData                          │
├─────────────────────────────────────────────────────────────┤
│  DECISION "Sideline"  Confirm or override the recommended   │
│                       play; owns the audit trail            │
│                       → DecisionData                        │
├─────────────────────────────────────────────────────────────┤
│  ALLOCATION           Decisions → weights; owns the single  │
│  "Field Execution"    shift(1)                              │
│                       → AllocationSeries                    │
├─────────────────────────────────────────────────────────────┤
│  SIMULATION           Truncate warmup (single truncation    │
│  "Game Clock"         point), apply weights, compound value │
│                       → BacktestResult                      │
├─────────────────────────────────────────────────────────────┤
│  ANALYTICS            All performance metrics; zero I/O.    │
│  "Scoreboard"         All computation Presentation needs    │
│                       → MetricsResult + batch Score          │
├─────────────────────────────────────────────────────────────┤
│  PRESENTATION         Excel, static HTML and CLI output     │
│                       Zero computation                      │
└─────────────────────────────────────────────────────────────┘
```

Presentation's "zero computation" has one named exception on the static
site: the blend allocation calculator (#370) does arithmetic on figures the
reader typed, using shares the engine published. It computes no model
figure. See `docs/layers/presentation.md`.

Per-layer deep dives — responsibility, files, contracts, pipeline, layer
decisions, deferred items, debugging — live in `docs/layers/`, one doc per
box in stack order: `model-store.md`, `market-data.md`, `strategies.md`,
`indicators.md`, `signals.md`, `decisions.md`, `allocation.md`,
`simulation.md`, `analytics.md`, `presentation.md`.

---

## Typed Contracts

All contracts are defined in `src/tassall/contracts.py`. Every layer
imports from `tassall.contracts`. No layer defines its own dataclasses —
this is a hard rule.

Field-level definitions and semantics live in the contract docstrings;
producing/consuming behavior lives in the layer docs. The pipeline
contracts and their owners:

| Contract           | Produced by                          | Consumed by                          |
|--------------------|--------------------------------------|--------------------------------------|
| `Model`            | Model Store                          | All layers (read-only)               |
| `PriceData`        | Market Data                          | Indicator, Simulation, Orchestrator  |
| `IndicatorData`    | Indicator                            | Signal, Simulation (carried on `BacktestResult` for Presentation) |
| `SignalData`       | Signal                               | Decision, Simulation (carried on `BacktestResult` for Presentation) |
| `DecisionData`     | Decision                             | Allocation                           |
| `AllocationSeries` | Allocation (or `buy_and_hold.py`)    | Simulation                           |
| `BacktestResult`   | Simulation                           | Analytics, Presentation              |
| `MetricsResult`    | Analytics                            | Presentation                         |

For screened TAA models Indicator computes one-period offensive returns.
Signal carries those returns and the full ranking. Decision publishes the
screened sleeve, final picks and substitution audit before Allocation shifts
holdings into the following period.

Supporting types (same file): `TickerConfig`, `LbpConfig`, `TaaConfig`,
`PortfolioConfig` (components of `Model`); `Universe`, `DecisionReason`,
`PeriodDecision` (enums / row schemas); `CoverageGap` (Market Data trailing
and partial-last-row warnings); `AssetLeadingShortfall` (Simulation leading
warnings/highlight);
`AllocationStats` (nested in `MetricsResult`);
`RunSpec`, `RunContext`, `RunSummaryRecord`, `VerifyBaseline`, `VerifyResult`
(orchestration/run and verification metadata;
its batch-scoped `score` is computed by Analytics and populated by the
Orchestrator);
and the `COL_KEY_*` unified-frame column constants.

---

## Cross-Layer Invariants

These invariants only make sense at the pipeline level — each has a single
owning layer, and every other layer must leave it alone. Detail lives in
the owning layer's doc.

### shift(1) — Look-Ahead Bias Prevention (owner: Allocation)
- Signal output is an end-of-period recommendation for the NEXT period;
  Decision confirms or overrides it, still unshifted.
- Allocation applies the one-period lag, once, when converting to weights:
  `weights[t]` is always and provably driven by `decisions[t-1]`.
- Allocation applies the same lag to the offensive and defensive reference
  sleeve picks; Simulation and Presentation consume only those shifted picks.
- The shift is frequency-relative: monthly data = 1-month lag, weekly =
  1-week lag. Detail: `docs/layers/allocation.md`.

### Warmup Window — Single Truncation Point (owner: Simulation)
- Market Data fetches the warmup window through `end_date`; Indicator,
  Signal, Decision, and Allocation all operate on the full window (warmup
  rows are needed for valid indicator computation and debugging).
- Truncation happens ONCE, in Simulation. Analytics and Presentation never
  see warmup data. Simulation also owns the edge dead-zone clip (whole
  traded universe dark → not a backtest period) and records the effective
  window on `BacktestResult`. Detail: `docs/layers/simulation.md`.

### Availability Mask (producer: Market Data; enforcers: Indicator, Signal)
- `PriceData.availability` is a bool DataFrame (date × ticker), derived
  from non-NaN prices and overridden by `TickerConfig.valid_from/valid_to`.
- Indicator applies it (unavailable cells → NaN score); Signal treats NaN
  scores as ineligible for ranking. Detail: `docs/layers/market-data.md`,
  `docs/layers/indicators.md`.

### PriceData Is Read-Only (producer: Market Data; all consumers)
- `MarketData` may return one memoized `PriceData` object to multiple runs in
  the same batch. Indicators, Simulation, Analytics, Presentation, and any
  future consumer must treat every field as read-only.
- A layer that needs to mutate a fetched frame or metadata container must copy
  it first. Detail: `docs/layers/market-data.md`.

### Resampling (owner: Indicator)
- The Indicator layer owns all resampling to `trading_frequency`.
  Downstream layers (Signal, Decision, Allocation) never resample;
  Simulation resamples raw daily prices for returns but never touches
  indicator/signal frames. Detail: `docs/layers/indicators.md`.

### Frequency Compatibility (producer: Market Data; enforcer: Orchestrator)
- Every source adapter declares `source_frequency`; `PriceData.source_frequencies`
  carries it per ticker.
- The Orchestrator calls `validate_frequency_compatibility(prices, model)`
  immediately after `MarketData.fetch()` (or the single
  `MarketData.fetch_composite()` assembly seam) and before any downstream layer —
  monthly-native data rejects sub-monthly trading or lookback units with
  `FrequencyCompatibilityError`. Detail: `docs/layers/market-data.md`.

### contracts.py Is the Only Source of Typed Contracts
- All dataclasses live in `src/tassall/contracts.py`; every layer imports
  from `tassall.contracts`. Do not scatter contracts into layer packages.

---

## Orchestration

The Orchestrator (`src/tassall/orchestrator.py`) is a pure Python class
with no I/O concerns beyond logging and optional Excel output. The CLI is
a thin wrapper around it. At startup, the CLI loads root `tassall.toml` once
and injects its operational values through constructor/call arguments; model
behavior remains owned by `configs/*.ini`. The per-run flow:

```python
for spec in runs:                                   # run_batch(); one RunSpec per run
    config = model_store.load(spec.target_model)      # resolve + hydrate (model-store.md)
    config = _apply_overrides(config, spec.overrides)   # sweep/--set runs only
    strategy_class = STRATEGY_REGISTRY.get(config.strategy)  # unknown key → fail fast
    prices = market_data.fetch(config)  # composites use fetch_composite after constituent runs
    # log trailing gaps (INFO if membership-explained) and partial warnings
    Orchestrator.validate_frequency_compatibility(prices, config)  # fail fast
    result  = strategy.run(prices=prices, model=config)   # family-specific pipeline
    # log leading gaps (INFO if membership-explained; otherwise WARNING)
    # warn once with the membership-explained trailing / leading summary
    # Composite assembly retained the ticker sleeve runs; other runs supply an empty sequence.
    metrics = analytics_layer.compute(result, config, run_context, sleeves=sleeves)
    excel_presenter.render(result, metrics, model=config, output_dir=...)  # --excel-results
scores = compute_batch_scores(summary_records)             # complete batch only
# Orchestrator stores aligned scores on RunSummaryRecord.score
# optional consolidated batch summary workbook (--excel-summary)
```

`run_batch(workers=1)` executes that body in the caller. Higher worker counts
use a process pool pinned to the `spawn` context. Module-level worker entry
points receive a frozen, picklable `OrchestratorConfig`, construct one complete
Orchestrator per worker, and return only `RunSummaryRecord` plus written paths.
`executor.map` preserves submission order, so scoring and presentation consume
the same ordered record list in both modes. A Manager-owned cache-write lock is
passed through the pool initializer; market-data reads remain lock-free, while
cold, stale, and force-refresh population is single-flight and atomically
replaces disk entries. Ordinary per-run exceptions remain records. Worker
startup/death, task serialization, and cache-coordination failures abort the
batch as infrastructure errors.

- **Failure isolation:** each spec runs in its own try/except — one model's
  failure (including `FrequencyCompatibilityError`) is recorded as a failed
  `RunSummaryRecord` and does not abort the batch.
- **Verification:** the CLI peek-loads and parses every targeted `verify:` line
  before execution, retains explicit-versus-expanded target provenance locally,
  and builds `RunSpec` objects containing only pinned `start_date`, `end_date`,
  and `start_balance` overrides. `Orchestrator.run_verify()` delegates those
  specs to unchanged `run_batch()`, then compares the returned summary records
  with their typed baselines. Source is assert-only and is never injected.
- **Nested LBP overrides:** `_apply_overrides()` recognizes sixteen flat LBP
  projection aliases in addition to `Model` fields. They cover lengths, units,
  weights, and scalar `PERF`/`RANK` weighting for all four LBP scopes. It rebuilds
  the effective default before seeding unset per-universe configs, validates
  each replacement through Model Store, and rederives the unit-aware
  calendar-day `warmup_days` span. The derived field cannot be overridden
  directly.
- **Model references:** a PORTFOLIO `tickers` entry or any strategy's
  `benchmark_ticker` may use `MODEL|Section`. Model Store resolves it through
  the shared `resolve_reference()` helper against the same catalog. The
  referenced model receives the host's requested window through the normal
  override path and runs through the result-only helper; Market Data assembles
  its anchored equity curve as a synthetic price column. A per-batch memo
  reuses the exact referenced result across serial sweeps (worker-local under
  spawn). If a PORTFOLIO constituent is also the benchmark, one identically
  spelled column serves both roles.
- **Portfolio weight override:** `portfolio_weights` is the sole v1 projection
  into `PortfolioConfig`; it rebuilds the nested value and reuses Model Store's
  count, integer, and sum validation.
- **Scalar TAA possession overrides:** the flat `possession_mode` and
  `possession_breadth_threshold` projection aliases target `TaaConfig`. They
  compose after any LBP rebuild and reuse the Model Store possession validators.
  The BREADTH+RANK check runs once against the fully composed `TaaConfig`, so it
  also covers weighting-only LBP overrides. Scalar-only changes do not rederive
  `warmup_days`. Warmup changes on an LBP rebuild, and on a screened model
  (`period_loss_threshold` set, or just cleared) it is rederived from the final
  LBP configuration and cadence after every override.
- `validate_frequency_compatibility` must stay immediately after the applicable
  Market Data fetch/assembly call — do not move or remove it.
- Presentation receives `Model` (for the Parameters tab and tab gating) —
  the original "never receives Model" rule is superseded; see
  `docs/layers/presentation.md`.

### CLI Surface (`tassall`, in `presentation/cli.py`)

- **Targets:** bare `NAME` (ambiguous matches all run), `file.ini` (every
  section), `file.ini:SECTION` (always unambiguous), or `--all`. Grammar
  and resolution scope: `docs/layers/model-store.md`.
- **Sweeps:** `--sweep PARAM=GLOB` expands one model into many override
  runs (requires exactly one resolved model); `--set` applies fixed
  overrides.
- **Verification:** `--verify` checks the model's live summary against its
  pinned nine-field INI baseline. It rejects `--set`, `--sweep`, and `--dry-run`
  before model loading; mismatches and failed runs exit 1.
- **Flags:** `--dry-run`, `--config-dir`, `--force-refresh`, `--workers`,
  `--info`, `--debug`, `--verify`, `--excel-dump`, `--excel-results`,
  `--excel-summary`.
  Detail: `docs/layers/presentation.md` and `tassall --help`.

---

## Deferred / Future — Do Not Implement Without Instruction

Summaries only — rationale in `docs/DECISIONS.md`, layer-level detail in
each layer doc's Deferred section.

- **DD as indicator** — asset-level drawdown as a ranking/threshold
  indicator; `indicators/drawdown.py` is reserved for it.
- **Decision layer discretionary override logic** - Gate 2, drawdown
  thresholds, AUDIBLE/TURNOVER/TIMEOUT. The membership empty-offensive PUNT
  fallback and offensive period-loss substitution are implemented. Other overrides remain deferred
  (`docs/layers/decisions.md`).
- **DecisionProfile** — decision switches/levers defined separately from
  model definitions, so one model can run multiple ways without multiple
  INI sections.
- **Hosted Web UI** - A REST API and browser client for model management may
  live in a separate repo. Static report browsing is available locally with
  `tassall --publish` (#346). **Design principle when we get there: build a
  model browser + tuner, not a strategy builder.** The strategy graph
  (signals, allocations, if/else routing) lives in `STRATEGY_REGISTRY`,
  written once in code; the UI must expose only the small parameterization
  surface a model actually varies (lookbacks, possession tickers, trading
  frequency, date range) and read/write the same `configs/*.ini` semantics
  we already have. Contrast with TestFol.io, where every backtest is
  hand-assembled from primitives on a blank canvas: it has no strategy/model
  split, so even canonical strategies like TDM have to be rebuilt click by
  click (users there repeatedly petitioned for stock baselines). The Backtest
  vs Optimize mode toggle is worth borrowing — it maps onto our single-run vs
  batch-sweep split.
- **Rule-driven dynamic universe selection** - point-in-time membership-file
  rotation is implemented by #199. Computed screens and rule-driven universe
  construction remain deferred.
- **BYOD / BYOT** — bring-your-own data/tickers; exclusively a Market Data
  concern (rides the user-sources `data/<KEY>` convention), downstream layers
  fully insulated. Credentials must never live in INI config files.
- **Plugin system** — the strategy registry is the first step; a future
  plugin would register itself into `STRATEGY_REGISTRY` at import time.
