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
│   ├── ARCHITECTURE.md           ← this file
│   ├── DECISIONS.md              ← architectural decision log (ADR)
│   └── AGENTS.md                 ← agent orientation: context, conventions, DO/DON'T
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
│       │       ├── base_source.py     ← native_frequency class variable lives here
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
│       │   ├── indicators.py
│       │   ├── lbp.py
│       │   └── drawdown.py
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
│           └── web.py
│
├── tests/                        ← mirrors src/tassall/ structure
│   ├── conftest.py
│   ├── test_contracts.py
│   ├── test_orchestrator.py
│   ├── market_data/
│   ├── indicators/
│   └── ...
│
├── configs/
│   ├── defaults.ini              ← shared DEFAULT section baseline (committed)
│   ├── reference/                ← canonical published model definitions (committed)
│   │   ├── tdm.ini
│   │   └── adm.ini
│   └── private/                  ← proprietary models (gitignored, never committed)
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
│  INDICATOR LAYER                                    │
│  LBP, RSI, SMA, asset-level drawdown, etc.          │
│  Output: IndicatorData                              │
├─────────────────────────────────────────────────────┤
│  SIGNAL LAYER              "Playbook"               │
│  Rank assets, determine possession                  │
│  Apply strategy rules mechanically                  │
│  Output: SignalData (recommended play + reason)     │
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
│  SIMULATION LAYER                                   │
│  Apply weights to prices                            │
│  Transaction costs, slippage                        │
│  Output: BacktestResult                             │
├─────────────────────────────────────────────────────┤
│  ANALYTICS LAYER                                    │
│  CAGR, Sharpe, Sortino, drawdown, etc.              │
│  Output: MetricsResult                              │
├─────────────────────────────────────────────────────┤
│  PRESENTATION LAYER                                 │
│  Excel, Web UI, CLI                                 │
│  Zero computation                                   │
└─────────────────────────────────────────────────────┘
```

---

## Typed Contracts

All contracts are defined in `src/tassall/contracts.py`.
Every layer imports from `tassall.contracts`. Do not define dataclasses inside layer packages.

### PriceData
```python
@dataclass
class PriceData:
    prices:             pd.DataFrame        # date × ticker, daily adj_close
    returns:            pd.DataFrame        # date × ticker, daily period returns
    availability:       pd.DataFrame        # date × ticker, bool mask
                                            # False = ticker not eligible this period
    date_range:         tuple[date, date]
    tickers:            list[str]
    source_frequencies: dict[str, str]      # ticker → "D" (daily) or "ME" (monthly)
                                            # populated by MarketData from source registry
```
Notes:
- `availability` is derived from non-NaN prices by default
- Overridden by `valid_from`/`valid_to` in Model
- Backfill chains are resolved here — downstream sees one clean spliced series
- Warmup window is included (not truncated here)
- `source_frequencies` reflects the native frequency of the source adapter for each ticker,
  not the trading frequency of the model. Used by the Orchestrator for compatibility checks.

---

### TickerConfig
```python
@dataclass
class TickerConfig:
    ticker:     str
    source:     str                   # source registry key, e.g. "YF", "PV", "FRED"
                                      # always resolved at parse time — never None downstream
    valid_from: date | None = None    # None = use full available history
    valid_to:   date | None = None    # None = use full available history
    backfill:   TickerConfig | None = None   # recursive backfill chain
```

---

### Model
```python
@dataclass
class Model:
    # Identity
    name:               str
    description:        str
    strategy:           str           # registry key e.g. "XDM" — resolves to a strategy class
    link:               str | None

    # Universe definitions
    possession_tickers: list[TickerConfig]   # empty = derive from offensive
    offensive_tickers:  list[TickerConfig]
    defensive_tickers:  list[TickerConfig]

    # Execution parameters
    trading_frequency:  str           # "ME", "W-FRI", "Q", etc. (pandas offset alias)
    num_assets:         int           # default 1; assets to hold simultaneously
    warmup_periods:     int           # derived from max indicator lookback

    # Indicator parameters
    indicators:         list[str]     # e.g. ["LBP", "DD"]
    lbp_lengths:        list[int]
    lbp_units:          list[str]
    lbp_weights:        list[int]
    lbp_weighting:      str           # e.g. "PERF"

    # LBP per-universe overrides (None = use model-level default)
    possession_lbp_lengths/units/weights/weighting
    offensive_lbp_lengths/units/weights/weighting
    defensive_lbp_lengths/units/weights/weighting

    # Decision parameters
    asset_drawdown_threshold: float

    # Simulation parameters
    start_date:         date
    end_date:           date
    start_balance:      float
    risk_free_ticker:   TickerConfig
    benchmark_ticker:   TickerConfig

    # source is the model-level default registry key for tickers without an explicit prefix
    source:             str
```
Notes:
- Hydrated from INI config by Model Store layer
- DEFAULT section in INI provides base values; model section overrides
- Presentation layer never receives Model — it receives MetricsResult which
  carries a parameter snapshot
- `strategy` field is a registry key, not a class name
- `risk_free_ticker` and `benchmark_ticker` are `TickerConfig` objects with source resolved
- `Model.lbp(universe)` returns resolved `(lengths, units, weights, weighting)` for a given
  universe, applying per-universe overrides over model-level defaults

---

### IndicatorData
```python
@dataclass
class IndicatorData:
    by_universe:       dict[str, pd.DataFrame]
    # Each DataFrame: date × (ticker, indicator_name) MultiIndex columns
    # Includes warmup window — NOT truncated here
    trading_frequency: str    # carried forward
```
Notes:
- Asset-level drawdown is a standard indicator computed here
- Availability mask from PriceData is respected — no indicators computed
  for unavailable tickers

---

### SignalData
```python
@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    # columns: next_possession | next_asset_rank_1..N, scores
    decision_log:      pd.DataFrame
    # date, universe, recommended_assets[], scores[], signal_reason
    trading_frequency: str    # carried forward
```
Notes:
- All values represent END-of-period recommendations for the NEXT period
- No shifting happens in this layer
- Possession state is the central output — determines offensive/defensive/cash stance
- Signal layer is the "playbook": rules applied mechanically to indicators

---

### DecisionData
```python
@dataclass
class PeriodDecision:
    signal_reason:  DecisionReason    # what Signal recommended
    final_reason:   DecisionReason    # what Decision actually chose
    overridden:     bool              # did Decision override Signal?
    override_cause: str | None        # "model_dd_threshold", "asset_dd_threshold", etc.

@dataclass
class DecisionData:
    decisions:         pd.DataFrame   # date × PeriodDecision fields
    final_assets:      pd.DataFrame   # date × slot (up to num_assets)
    trading_frequency: str
```

### DecisionReason (enum)
```python
class DecisionReason(Enum):
    BEST_ASSET   = "best_asset"    # clean case, no fallback needed
    SUBSTITUTION = "substitution"  # asset DD threshold triggered, used 2nd asset
    AUDIBLE      = "audible"       # stayed with possession asset
    PUNT         = "punt"          # fell to defensive/offensive cross
    TIMEOUT      = "timeout"       # cash
    TURNOVER     = "turnover"      # defensive → offensive cross
```
Notes:
- Decision layer owns DecisionReason entirely
- Signal feeds a recommendation; Decision confirms or overrides
- Asset-level DD threshold: computed in Indicator layer, evaluated in Decision layer
- Model-level DD threshold: Decision layer maintains running portfolio state
  for this purpose independently of Simulation layer

---

### AllocationSeries
```python
@dataclass
class AllocationSeries:
    weights:        pd.DataFrame   # date × ticker, sums to 1.0 per row
    possession:     pd.Series      # date → "offensive"|"defensive"|"cash"
    chosen_assets:  pd.DataFrame   # date × slot (up to num_assets)
    signal_period:  pd.Series      # date → date (audit trail: which signal drove this)
```
Notes:
- shift(1) is applied HERE and only here
- weights[t] is always driven by decisions[t-1]
- weights sum to 1.0 per row regardless of num_assets

---

### BacktestResult
```python
@dataclass
class BacktestResult:
    portfolio_value:  pd.Series         # date → float, starts at start_balance
    period_returns:   pd.Series         # date → float
    allocations:      AllocationSeries  # carried forward
    price_data:       PriceData         # carried forward for presentation
    signal_data:      SignalData        # carried forward for debug/presentation
    decision_data:    DecisionData      # carried forward for debug/presentation
```
Notes:
- Warmup rows are dropped HERE and only here
- This is the single truncation point in the entire pipeline

---

### MetricsResult
```python
@dataclass
class MetricsResult:
    model_name:        str
    parameters:        dict          # snapshot of Model — presentation
                                     # never touches Model directly
    cagr:              float
    sharpe:            float
    sortino:           float
    max_drawdown:      float
    # ... additional metrics as needed
    benchmark_metrics: MetricsResult | None   # parallel computation
```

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
- Indicator layer respects it: no indicators computed for unavailable tickers
- Signal layer respects it: only available tickers are eligible for ranking

### Source Frequencies and Compatibility
- `BaseSource.native_frequency` is a class variable: `"D"` (daily, default) or `"ME"` (monthly)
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
- Receives BacktestResult and MetricsResult only
- Never receives Model
- If something must be calculated to render it, it belongs in Analytics layer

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
- `--generate-excel` — produce Excel debug output
- `--force-refresh` — bypass market data cache, force new fetch
- `--debug` - log debug statements

---

## Market Data Layer

### Source Adapters
Each source adapter extends `BaseSource` and declares:
- `source_name` — auto-derived from class name (e.g. `YFinanceSource` → `"YFinance"`)
- `native_frequency` — `"D"` (daily, default) or `"ME"` (monthly); override in monthly adapters
- `api_key_required` — bool, default `True`
- `COLUMN_MAPPINGS` — raw column name → TASSALL standard name
- `COLUMN_ORDER` — columns in canonical order

Monthly-native adapters (`native_frequency = "ME"`) have their date index snapped to
true calendar month-end by `BaseSource._normalize()` automatically. No adapter needs
to implement this logic itself.

### Caching
- One CSV file per ticker per source
- Folder structure: `data/cache/{source_key}/{ticker}.csv`
  (e.g. `data/cache/YF/VFINX.csv`, `data/cache/FRED/DTB3.csv`, `data/cache/PV/CASH.csv`)
- Cache validity determined by file mtime
- `--force-refresh` flag bypasses cache only — never touches `data/custom/`
- OHLCV + Adjusted Close stored per file
- Indicator data is NOT cached (recalculation is fast enough; caching adds complexity)

### Ticker Token Syntax (INI files)
```
[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]
```
Examples:
```ini
VFINX                         # source = model default
PV|CASH                       # PortfolioVisualizer source
FRED|DTB3                     # FRED source
YF|TSLA:2012-01-01:2023-12-31 # YF source, both date bounds
TSLA:2012-01-01:              # model default source, valid_from only
VFINX::2005-12-31             # model default source, valid_to only
```
`TickerConfig.source` is always resolved at parse time by `ModelStore`. No fallback
logic exists downstream — the Fetcher routes directly via `registry[config.source]`.

---

## Future-Proofing (Not Built Yet)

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