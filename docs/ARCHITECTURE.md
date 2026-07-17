# TASSALL Architecture Reference
# Tactical ASSet ALLocation — Agreed Layer Stack and Contracts
# Updated from architectural design session, 2026-03

---

## Project Context

TASSALL is a Python backtesting engine for Tactical Asset Allocation (TAA) strategies,
specifically Dual Momentum variants. It is a single-project application (not a library).
`fin-ds` (market data library) is absorbed directly as an internal package: `tassall/market_data/`.

The strategy is built around three asset universes:
- **Possession Universe** — determines offensive vs defensive stance (absolute momentum check)
- **Offensive Universe** — risk-on assets ranked by relative momentum
- **Defensive Universe** — risk-off assets ranked by relative momentum

If `possession_tickers` is empty in config, possession is derived from the offensive universe
(stay offensive as long as one or more offensive assets beat the risk-free rate).

---

## Core Terminology

These definitions are binding throughout the codebase, documentation, and agent context.
Do not use these terms loosely or interchangeably.

### Strategy
A **strategy** is the algorithm: the rules for computing indicators, ranking assets,
determining possession, and applying override logic. It is code. It is versioned.
It is stable relative to any individual model run.

A strategy is identified in config by a short string key (e.g. `"XDM"`).
That key maps to a concrete Python class via the strategy registry.
The key is the stable external contract; the class name is an internal implementation detail.

Example: `strategy: XDM` in an INI file maps to `ExtendedDualMomentum` in the registry.

### Model
A **model** is a parameterized instance of a strategy: specific tickers, lookback periods,
thresholds, and simulation parameters. It is configuration. It is variable. It is user-defined.

A model is defined in an INI file (one file per model) and hydrated into a `Model`
dataclass by the Model Store layer.

**Analogy:** Strategy is the class. Model is the constructor arguments.

### Strategy Registry
The registry is the single mapping from config string keys to strategy classes.
It lives in `src/tassall/strategies/__init__.py`.

```python
STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM": ExtendedDualMomentum,
    "BAA": BoldAssetAllocation,      # future
    "PAA": ProtectiveAssetAllocation, # future
}
```

Rules:
- Registry keys are stable external identifiers — treat them as a public contract.
- Class names are internal — rename freely without breaking configs.
- A config referencing an unregistered key fails fast with a clear error at orchestration time.
- Adding a new strategy = add a class + add one line to the registry.

---

## Project Structure

```
tassall/                          ← repo root
│
├── .venv/                        ← virtual environment (gitignored)
├── .gitignore
├── pyproject.toml                ← single source of truth for deps, tools, metadata
├── README.md
│
├── docs/                         ← all documentation except README.md
│   ├── ARCHITECTURE.md           ← this file (project-level overview)
│   ├── DECISIONS.md              ← architectural decision log (ADR)
│   ├── AGENTS.md                 ← agent orientation: context, conventions, DO/DON'T
│   └── layers/                   ← per-layer deep-dive documents
│       ├── market_data.md
│       ├── model_store.md
│       ├── indicators.md
│       ├── signals.md
│       ├── decisions.md
│       ├── allocation.md
│       ├── simulation.md
│       ├── analytics.md
│       └── presentation.md
│
├── src/
│   └── tassall/                  ← the Python package
│       ├── __init__.py
│       ├── orchestrator.py
│       ├── contracts.py          ← ALL typed dataclasses (shared layer contracts)
│       │
│       ├── strategies/
│       │   ├── __init__.py       ← STRATEGY_REGISTRY lives here
│       │   ├── base_strategy.py
│       │   └── dual_momentum.py
│       │
│       ├── market_data/
│       │   ├── __init__.py
│       │   ├── market_data.py
│       │   ├── fetcher.py
│       │   ├── cache.py
│       │   ├── splice.py
│       │   └── sources/
│       │       ├── __init__.py
│       │       ├── base_source.py     ← source_frequency class variable lives here
│       │       ├── yfinance_source.py
│       │       ├── fredapi_source.py
│       │       └── private/           ← gitignored; e.g. portfoliovisualizer_source.py
│       │
│       ├── model_store/
│       │   ├── __init__.py
│       │   └── model_store.py
│       │
│       ├── indicators/
│       │   ├── __init__.py
│       │   ├── indicators.py     ← IndicatorLayer entry point
│       │   └── lbp.py            ← LBP indicator implementation
│       │
│       ├── signals/
│       │   ├── __init__.py
│       │   └── signals.py
│       │
│       ├── decisions/
│       │   ├── __init__.py
│       │   ├── decisions.py
│       │   └── reasons.py        ← DecisionReason enum
│       │
│       ├── allocation/
│       │   ├── __init__.py
│       │   └── allocation.py
│       │
│       ├── simulation/
│       │   ├── __init__.py
│       │   └── simulation.py
│       │
│       ├── analytics/
│       │   ├── __init__.py
│       │   └── analytics.py
│       │
│       └── presentation/
│           ├── __init__.py
│           ├── cli.py
│           ├── excel.py
│           └── web/              ← deferred sub-package
│               ├── __init__.py
│               ├── api.py
│               └── server.py
│
├── tests/                        ← mirrors src/tassall/ structure
│   ├── conftest.py
│   ├── test_contracts.py
│   ├── test_orchestrator.py
│   ├── market_data/
│   ├── indicators/
│   │   ├── test_lbp.py
│   │   └── test_indicators.py
│   └── ...
│
├── configs/
│   ├── defaults.ini              ← shared DEFAULT section baseline (committed)
│   ├── backfills.ini             ← backfill chain registry (committed)
│   ├── reference/                ← canonical published models (committed)
│   │   ├── assets.ini            ← multi-section: one [SECTION] per tracked instrument
│   │   ├── portfolios.ini        ← multi-section: one [SECTION] per static portfolio
│   │   ├── tdm-variants.ini      ← multi-section: TDM-ETF, TDM-PV, TDM-VMF, etc.
│   │   ├── adm-variants.ini      ← multi-section: ADM-ETF, ADM-PV, ADM-VMF, adm-cash
│   │   ├── baa-variants.ini      ← multi-section: BAA-Aggressive, BAA-Balanced
│   │   └── <standalone>.ini      ← single-model files not part of a family
│   ├── private/                  ← proprietary models (gitignored, never committed)
│   │   └── <model-name>.ini      ← one file per model, unchanged
│   └── test/                     ← committed test-only model configs, excluded
│       └── {STRATEGY}-TEST.ini      from default ModelStore resolution scope
│
├── data/
│   ├── cache/                    ← fetched market data CSVs (gitignored)
│   │   ├── YF/
│   │   ├── FRED/
│   │   └── PV/
│   └── custom/                   ← user-supplied data not owned/publishable (gitignored)
│
└── outputs/                      ← backtest results, Excel exports (gitignored)
```

### Naming Conventions
- All Python files and folders: `snake_case`
- The entry point file for each layer package is named after its folder:
  `indicators/indicators.py`, `signals/signals.py`, etc.
- `contracts.py` is a single flat file at the package root — do not scatter dataclasses
  into layer folders.
- Config string keys (strategy identifiers): `UPPER_CASE` short codes (e.g. `XDM`, `BAA`)

---

## Layer Stack

```
┌─────────────────────────────────────────────────────┐
│  MARKET DATA LAYER                                  │
│  Fetch, cache, validate                             │
│  Output: PriceData (with availability mask          │
│          and source_frequencies)                    │
├─────────────────────────────────────────────────────┤
│  MODEL STORE LAYER                                  │
│  Load/save model configurations                     │
│  Output: Model (with valid_from/valid_to)           │
├─────────────────────────────────────────────────────┤
│  INDICATOR LAYER                          BUILT ✓   │
│  LBP weighted momentum                              │
│  Output: IndicatorData                              │
│  Future: asset-level drawdown (deferred)            │
├─────────────────────────────────────────────────────┤
│  SIGNAL LAYER              "Playbook"      BUILT ✓  │
│  Rank assets, determine possession (Gate 1)         │
│  Apply strategy rules mechanically                  │
│  Output: SignalData (selections only, no scores)    │
├─────────────────────────────────────────────────────┤
│  DECISION LAYER            "Sideline"               │
│  Check field conditions vs recommended play         │
│  Asset DD threshold, model DD (running), avail.     │
│  Confirm or call audible                            │
│  Output: DecisionData (final play + override trace) │
├─────────────────────────────────────────────────────┤
│  ALLOCATION LAYER          "Field Execution"        │
│  Consume final play, apply shift(1)                 │
│  Produce weights                                    │
│  Output: AllocationSeries                           │
├─────────────────────────────────────────────────────┤
│  SIMULATION LAYER          "Game Clock"             │
│  Truncate warmup rows (single truncation point)     │
│  Apply weights to period returns (dot product)      │
│  Compound portfolio value from start_balance        │
│  Transaction costs, slippage — deferred             │
│  Output: BacktestResult                             │
├─────────────────────────────────────────────────────┤
│  ANALYTICS LAYER           "Scoreboard"  BUILT ✓    │
│  45-field MetricsResult — PV-verified               │
│  CAGR, Sharpe, Sortino, ratios, drawdown detail,    │
│  benchmark-relative metrics                         │
│  Output: MetricsResult                              │
├─────────────────────────────────────────────────────┤
│  PRESENTATION LAYER                                 │
│  Phase 1: Excel output + CLI                        │
│  Phase 2: Web UI (deferred)                         │
│  Zero computation                                   │
└─────────────────────────────────────────────────────┘
```

See `docs/layers/` for per-layer deep-dive documentation.

---

## Typed Contracts

All contracts are defined in `src/tassall/contracts.py`.
Every layer imports from `tassall.contracts`. Do not define dataclasses inside layer packages.

For full contract definitions see the individual layer docs in `docs/layers/`.
Key contract types and their owning layers:

| Contract          | Produced by     | Consumed by                       |
|-------------------|-----------------|-----------------------------------|
| `PriceData`       | Market Data     | Indicator, Simulation             |
| `Model`           | Model Store     | All layers (read-only)            |
| `IndicatorData`   | Indicator       | Signal                            |
| `SignalData`      | Signal          | Decision                          |
| `DecisionData`    | Decision        | Allocation                        |
| `AllocationSeries`| Allocation      | Simulation                        |
| `BacktestResult`  | Simulation      | Analytics, Presentation           |
| `MetricsResult`   | Analytics       | Presentation                      |

---

## Invariants

### shift(1) — Look-Ahead Bias Prevention
- The 1-period lag is owned by the Allocation layer and only the Allocation layer
- Signal layer output represents end-of-period recommendations for the NEXT period
- Decision layer confirms or overrides those recommendations (still unshifted)
- Allocation layer applies shift(1) when converting to weights
- `weights[t]` is always driven by `decisions[t-1]`
- The shift is frequency-relative: monthly data = 1-month lag, weekly = 1-week lag

### Warmup Window — Single Truncation Point
- Market Data fetches `start_date - warmup_periods` through `end_date` (full window)
- Indicator, Signal, Decision, Allocation layers all operate on the full window
- Warmup data is carried through because it is needed for valid indicator computation
  and for debugging warm-up period indicators that impact signals
- Truncation happens ONCE in the Simulation layer
- Analytics and Presentation layers never see warmup data

### Availability Mask
- `PriceData.availability` is a bool DataFrame (date × ticker)
- Derived from non-NaN prices by default
- Overridden by `TickerConfig.valid_from` / `valid_to`
- Indicator layer applies mask: unavailable (date, ticker) cells are set to NaN
- Signal layer respects NaN scores: NaN tickers are ineligible for ranking

### Source Frequencies and Compatibility
- `BaseSource.source_frequency` is a class variable: `"D"` (daily, default) or `"ME"` (monthly)
- Monthly-native sources normalize their date index to true calendar month-end in
  `_normalize()` — not last business day, not whatever day the source used
- `PriceData.source_frequencies` carries the per-ticker frequency as populated by
  `MarketData` from the source registry
- The Orchestrator calls `validate_frequency_compatibility(prices, model)` immediately
  after `MarketData.fetch()` and before any downstream layer
- Rule: if any ticker is monthly-native (`"ME"`), the model must use `trading_frequency="ME"`
  and all LBP units must be `"M"` — sub-monthly trading or lookback units are incompatible
  with monthly source data and are rejected with `FrequencyCompatibilityError`
- A `FrequencyCompatibilityError` is caught per-model in the batch loop — one model's
  incompatibility does not abort the run

### Presentation Layer
- Zero computation
- Receives `BacktestResult` and `MetricsResult` only
- Never receives `Model`
- If something must be calculated to render it, it belongs in the Analytics layer

### num_assets
- Defaults to 1 (current behavior)
- weights sum to 1.0 per row regardless of num_assets value
- Signal layer ranks top-N assets; Allocation distributes weight across slots

### contracts.py Is the Only Source of Typed Contracts
- All dataclasses live in `src/tassall/contracts.py`
- No layer defines its own dataclasses
- Every layer imports from `tassall.contracts`
- This is a hard rule — do not scatter contracts into layer packages

---

## Orchestration

The orchestrator is a pure Python class with no I/O concerns.
CLI and Web UI are thin wrappers around it.

```python
for model_name in models:
    try:
        config = model_store.load(model_name)
        strategy_class = STRATEGY_REGISTRY.get(config.strategy)
        if strategy_class is None:
            raise ValueError(f"Unknown strategy: '{config.strategy}'")
        prices     = market_data.fetch(config)
        Orchestrator.validate_frequency_compatibility(prices, config)  # fail fast
        indicators = indicator_layer.compute(prices, config)
        signals    = signal_layer.compute(indicators, config)
        decisions  = decision_layer.compute(signals, config)
        allocation = allocation_layer.compute(decisions, config)
        result     = simulation_layer.run(allocation, prices, config)
        metrics    = analytics_layer.compute(result, config)
        presenter.render(result, metrics)
    except Exception as e:
        log_error(model_name, e)
        continue    # failure isolation: one model failure does not abort batch
```

### Run Modes
- SINGLE RUN — one model, full output
- BATCH RUN — multiple models, combined metrics, output per model
- COMPARE RUN — multiple models, side-by-side metrics
- RERUN SAVED — select from previously saved models, re-execute

### Execution Flags (examples)
- `--models "TDM ADM"` — run named models sequentially
- `--generate-excel` — produce Excel output
- `--force-refresh` — bypass market data cache, force new fetch
- `--debug` — set log level to DEBUG; each layer emits head/tail of its output DataFrames

---

## Future-Proofing (Not Built Yet)

### DD as Indicator (deferred)
Asset-level drawdown as a ranking/threshold indicator. Distinct from the standard max drawdown
reported in simulation results (which always measures from the start of the backtest period).
The `drawdown.py` file is reserved for this implementation when needed.
See DECISIONS.md for the deferred decision entry.

### Per-Universe LBP Parameters (deferred)
`Model` already has per-universe LBP override fields and `Model.lbp(universe)` resolves them.
Currently all universes use the same model-level LBP config. When this feature is activated,
no changes to contracts or the Indicator layer interface are needed.
See DECISIONS.md for the deferred decision entry.

### Decision Layer Override Logic (deferred)
Gate 2, drawdown thresholds, AUDIBLE, TURNOVER, PUNT, TIMEOUT, and decision flags.
Currently the Decision layer is a confirmed pass-through (all signals confirmed as `BEST_ASSET`).
See DECISIONS.md for the deferred decision entry.

### DecisionProfile Concept (deferred)
A forward-looking architectural preference to define decision switches/levers separately
from model definitions, so one model can be run multiple ways without multiple INI files.
See DECISIONS.md for the deferred decision entry.

### Presentation Phase 2 — Web UI (deferred)
REST API + browser client for model CRUD, run management, and result review.
Will be scoped as a separate sub-system that treats TASSALL as a library.
May live in a separate repo. See `docs/layers/presentation.md` when scoped.

### Dynamic Universe Selection
A future Universe Selection layer (above Market Data) will support rolling universe
strategies that address survivorship bias. The orchestrator loop becomes:
```python
for each rebalance_period:
    universe   = universe_selector.select(criteria, as_of=period)
    prices     = market_data.fetch(universe.tickers, period)
    ... rest of pipeline ...
    accumulate results
```
Individual layers are unchanged — they just get called more times with narrower inputs.

### Asset Inception Control
Controlled via `TickerConfig.valid_from` / `valid_to`.
Example: `valid_from = IPO_date + 365 days`.
Already baked into PriceData.availability mask. No additional work needed.

### BYOD / BYOT
Both are Market Data layer concerns exclusively.
Downstream layers are fully insulated.
Credentials must NOT be stored in INI config files when implemented.
Custom data files live in `data/custom/` — gitignored, never committed.

### Backfill Chains
Modeled as recursive `TickerConfig.backfill`.
Resolved entirely within Market Data layer into a single spliced price series.
Splice point = date where primary ticker data begins.
Downstream layers see one clean series with no knowledge of the splice.

### Plugin System
The strategy registry pattern in `src/tassall/strategies/__init__.py` is the
first step toward a full plugin system. A future plugin would register itself
into `STRATEGY_REGISTRY` at import time with no changes required to the registry file.