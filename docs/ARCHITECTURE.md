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
│           └── web.py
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
    indicators:         list[str]     # e.g. ["LBP"]
    lbp_lengths:        list[int]
    lbp_units:          list[str]     # "M" (monthly) or "D" (daily) per period
    lbp_weights:        list[int]     # sum to 100
    lbp_weighting:      str           # "PERF" or "RANK"

    # LBP per-universe overrides (None = use model-level default)
    # Fields: {possession|offensive|defensive}_lbp_{lengths|units|weights|weighting}
    # All default to None — Model.lbp(universe) resolves the effective params.

    # Decision parameters
    asset_drawdown_threshold: float   # 0.0 = disabled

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
    # Keys: Universe.value strings — "possession", "offensive", "defensive"
    # Each DataFrame: date × (ticker, indicator_name) MultiIndex columns
    #   - ticker level: e.g. "SPY", "CASH"
    #   - indicator level: e.g. "lbp_score"
    # Indexed at trading_frequency dates
    # Includes warmup window — NOT truncated here
    trading_frequency: str    # carried forward
```
Notes:
- Availability mask from PriceData is applied: unavailable (date, ticker) cells are NaN
- Signal layer reads scores with: `df.xs("lbp_score", axis=1, level="indicator")`
- PERF mode: higher lbp_score = better → Signal uses `idxmax`
- RANK mode: lower lbp_score = better → Signal uses `idxmin`
- POSSESSION universe output includes the risk_free ticker as a regular column;
  Signal layer compares asset scores against risk_free score for absolute momentum check
- OFFENSIVE universe output excludes risk_free
- DEFENSIVE universe output is defensive tickers only
- `lbp_weighting` must be carried forward so Signal layer knows which direction to sort

---

### SignalData
```python
@dataclass
class SignalData:
    by_universe:       dict[str, pd.DataFrame]
    # "possession" → DataFrame with column "next_possession"
    #                values: "offensive" | "defensive" | NaN (warmup / all-NaN row)
    # "offensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # "defensive"  → DataFrame with columns "next_asset_1" .. "next_asset_N"
    #                values: ticker string | NaN (slot unfilled)
    # Scores are NOT carried here — they remain in IndicatorData (on BacktestResult)
    # and are joined at presentation time.
    # DecisionReason is entirely a Decision layer concern — not produced here.
    trading_frequency: str    # carried forward
```
Notes:
- All values represent END-of-period recommendations for the NEXT period
- No shifting happens in this layer — shift(1) is the Allocation layer's responsibility
- Possession state (Gate 1) is the central output — determines offensive/defensive stance
- Gate 2 (individual offensive asset vs. rf check) is the Decision layer's responsibility
- Signal layer is the "playbook": rules applied mechanically to indicators
- NaN scores from IndicatorData propagate naturally — no special warmup logic needed
- All-NaN rows produce NaN selections with a warning logged; full index always preserved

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
- indicator_data intentionally omitted — deferred until Presentation layer is scoped
- period_returns: first value reflects actual first live period return (not zero);
  the prior period price (last warmup month-end) anchors the pct_change computation
  
---

### MetricsResult
45-field dataclass. Full field list in src/tassall/contracts.py.
Key groupings:
```python
@dataclass
class MetricsResult:
# Identity
model_name:              str
parameters:              dict    # plain dict snapshot — Presentation never sees Model

# Core returns: cagr, total_return, simple_return
# Mean returns: arithmetic_mean_period, arithmetic_mean_annual
# Risk-adjusted: sharpe, sortino, calmar_ratio, ulcer_performance_index, treynor_ratio
# Volatility: annualised_volatility, volatility_period, downside_deviation_period
#             max_drawdown, gain_loss_ratio
# Drawdown detail: ulcer_index, max_drawdown_start, max_drawdown_end, max_drawdown_duration
# Period stats: num_periods, positive_periods, negative_periods, win_rate,
#               average_gain, average_loss, best/worst_period_return/date
# Annual stats: best/worst_year_return, best/worst_year,
#               geometric_mean_period, geometric_mean_annual
# Benchmark-relative: active_return, beta, alpha, r_squared,
#                     market_correlation, tracking_error, information_ratio

benchmark_metrics:       MetricsResult | None = None
```
Notes:
- All return metrics are decimal floats (0.10 = 10%)
- max_drawdown is a negative float (-0.35 = 35% drawdown)
- All ratio metrics (Sharpe, Sortino, Calmar, Treynor, UPI) are annualised
- CAGR = annualised geometric mean: (1 + gm_period)^ppy - 1. Matches PV exactly.
Do NOT use elapsed calendar days.
- Alpha = OLS intercept × ppy (arithmetic annualisation)
- R² = OLS regression R² (not corr²)
- market_correlation = Pearson corr vs model benchmark; will differ from PV's
"Stock Market Correlation" when benchmark is not a broad market index
- Presentation layer never receives Model — parameters dict carries the snapshot
- benchmark_metrics is computed in parallel inside AnalyticsLayer.compute()
(not by the Orchestrator calling compute() twice)
- Fully PV-verified for TDM (Jan 1998–Feb 2026, n=338). Golden values in
tests/analytics/test_analytics.py::TestPVVerification.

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
- `--debug` — set log level to DEBUG; each layer emits head/tail of its output DataFrames

---

## Market Data Layer

### Source Adapters
Each source adapter extends `BaseSource` and declares:
- `source_name` — auto-derived from class name (e.g. `YFinanceSource` → `"YFinance"`)
- `source_frequency` — `"D"` (daily, default) or `"ME"` (monthly); override in monthly adapters
- `api_key_required` — bool, default `True`
- `COLUMN_MAPPINGS` — raw column name → TASSALL standard name
- `COLUMN_ORDER` — columns in canonical order

Monthly-native adapters (`source_frequency = "ME"`) have their date index snapped to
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

## Indicator Layer

### Files
- `src/tassall/indicators/indicators.py` — `IndicatorLayer` class (entry point)
- `src/tassall/indicators/lbp.py` — LBP implementation (`compute_lbp`, internal helpers)

### LBP Frequency Handling
The Indicator layer is responsible for aligning all indicator output to `trading_frequency`
before returning `IndicatorData`. The resample strategy per (native, indicator unit, trading):

| native | indicator | trading | approach |
|--------|-----------|---------|----------|
| ME | M | ME | resample ME → pct_change(N months) |
| D  | M | ME | resample ME → pct_change(N months) → reindex to daily → resample ME |
| D  | M | W  | pct_change(N × 21 days) on daily → resample W-FRI |
| D  | D | ME | pct_change(N days) on daily → resample ME |
| D  | D | W  | pct_change(N days) on daily → resample W-FRI |

Key rules:
- `_compute_period_perf()` always returns a DataFrame with the **same index as input prices**
  (never a resampled index). This ensures mixed-unit LBPs can be safely accumulated.
  For `D/M/ME`, prices are resampled internally then reindexed back via ffill.
- The `× 21` approximation for `D/M/W` is the correct and intended behavior, confirmed
  by PortfolioVisualizer author. It is not a fallback — it is how sub-monthly rebalance
  on monthly-unit lookbacks must work.
- Final `resample(trading_frequency).last()` is called once in `compute_lbp()` after all
  periods are accumulated.

### Mixed-Unit LBP
A single LBP may contain up to 5 periods with different units (e.g. `30D 60D 6M 250D`).
Each period is computed independently on the same daily price series. `M` periods use
`length × 21`, `D` periods use `length` directly. All results share the same daily index
and can be safely added. The final resample to `trading_frequency` happens once at the end.

### LBP Ticker Scope
| Universe | Compute set | Output set |
|----------|-------------|------------|
| POSSESSION | risk_free + possession + offensive | risk_free + (possession or offensive) |
| OFFENSIVE | risk_free + possession + offensive | offensive only |
| DEFENSIVE | defensive | defensive |

Risk_free is included in POSSESSION output because the Signal layer uses its lbp_score
as the absolute momentum comparison threshold. It is excluded from OFFENSIVE and DEFENSIVE.

### PERF vs RANK
`IndicatorData` carries a single `lbp_score` column per ticker. Its meaning depends on
`lbp_weighting` (carried in `Model`):
- `PERF`: weighted sum of period returns. Higher = better. Signal uses `idxmax`.
- `RANK`: weighted sum of per-period ranks + tie-breaking. Lower = better. Signal uses `idxmin`.

Tie-breaking lives in `lbp.py` (`_break_ranking_ties`). It is an Indicator layer concern —
part of producing the correct score, not a selection decision.

### Debug Logging
All intermediate DataFrames are logged at `DEBUG` level via `logging.getLogger("tassall.indicators")`.
Enable with `--debug` flag or `logging.basicConfig(level=logging.DEBUG)`.

---

## Analytics Layer

### Files
- src/tassall/analytics/analytics.py — AnalyticsLayer class (entry point)

### Entry Point
AnalyticsLayer.compute(result: BacktestResult, model: Model) -> MetricsResult

Consumes BacktestResult and Model. Produces MetricsResult (45 fields).
Zero side effects. No I/O. Does not mutate upstream contracts.

### Key Formula Decisions
These are binding — do not change without an explicit DECISIONS.md entry:

CAGR: (1 + geometric_mean_period)^periods_per_year - 1
where gm_period = prod(1 + r_i)^(1/N) - 1. This matches PV exactly.
A date-ratio formula (elapsed days / 365.25) does NOT match PV.

Sharpe: mean(excess) / std(excess, ddof=1) × sqrt(ppy)
where excess = period_returns - rf_returns.

Sortino: mean(excess) / sqrt(mean(min(0, excess)²)) × sqrt(ppy)
Denominator divides by N (all periods), not count of negative periods. Matches PV.

Alpha: OLS intercept × ppy (arithmetic annualisation). Matches PV.

R²: OLS regression R². Not corr².

Treynor: mean_period_excess / beta × ppy

### Benchmark
MetricsResult.benchmark_metrics is computed inside AnalyticsLayer.compute()
using the same _compute_metrics() helper with is_benchmark=True.
The Orchestrator does NOT call compute() twice — the benchmark is an Analytics
layer concern.

### Annualisation
Derived from model.trading_frequency via _get_periods_per_year():
ME/MS=12, W*=52, QS/Q=4, D/B=252. Unknown frequencies raise ValueError.

### Guard Conventions
- n < 2 guard on all functions calling np.cov, std(ddof=1), np.corrcoef
- abs(val) < 1e-14 for near-zero float checks (not == 0.0)
- NaN in rf data raises ValueError — do not fill silently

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