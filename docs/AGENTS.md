# AGENTS.md — Agent Orientation for TASSALL

This file is the first thing an agent should read before touching any code or files
in this repository. It provides the context, conventions, and guardrails needed to
work effectively without breaking established decisions.

---

## What This Project Is

TASSALL (Tactical ASSet ALLocation) is a Python backtesting engine for Tactical Asset
Allocation strategies, specifically Dual Momentum variants. It is a single application,
not a library. The full architectural reference is in `docs/ARCHITECTURE.md` — read it.

---

## Critical Terminology

These two terms are not interchangeable. Getting them wrong in code, comments, or
documentation causes real confusion.

| Term | Definition |
|------|------------|
| **Strategy** | The algorithm: rules, indicators, ranking logic. Code. Stable. |
| **Model** | A parameterized instance of a strategy: specific tickers, lookbacks, thresholds. Config. Variable. |

**Strategy is the class. Model is the constructor arguments.**

The `Model.strategy` field holds a registry key (e.g. `"XDM"`), not a class name.
The registry in `src/tassall/strategies/__init__.py` maps keys to classes.

---

## Build Status

| Layer | Status | Files |
|-------|--------|-------|
| Market Data | ✅ Complete | `market_data/`, `sources/` |
| Model Store | ✅ Complete | `model_store/model_store.py` |
| Indicator | ✅ Complete | `indicators/indicators.py`, `indicators/lbp.py` |
| Signal | ✅ Complete | `signals/signals.py` |
| Decision | ✅ Complete (pass-through) | `decisions/decisions.py` |
| Allocation | ✅ Complete | `allocation/allocation.py` |
| Simulation | ✅ Complete — PV-verified | `simulation/simulation.py` |
| Analytics | ✅ Complete — PV-verified | `analytics/analytics.py` |
| Buy & Hold Asset | ✅ Complete | `strategies/buy_and_hold.py` |
| Buy & Hold Portfolio | ✅ Complete | `strategies/buy_and_hold.py` |
| BAA Strategy | ✅ Complete | `strategies/bold_asset_allocation.py` |
| Presentation | 🔲 Stub only | `presentation/` |

---

## Project Structure

```
tassall/
├── docs/               ← all documentation (you are here)
├── src/tassall/        ← the Python package
│   ├── contracts.py    ← ALL typed dataclasses — the only place they live
│   ├── orchestrator.py
│   ├── strategies/     ← strategy registry + concrete strategy classes
│   ├── market_data/
│   │   ├── market_data.py
│   │   ├── fetcher.py
│   │   ├── cache.py
│   │   ├── splice.py
│   │   └── sources/
│   │       ├── base_source.py     ← source_frequency lives here
│   │       ├── yfinance_source.py
│   │       ├── fredapi_source.py
│   │       └── private/           ← gitignored
│   ├── model_store/
│   ├── indicators/
│   │   ├── indicators.py          ← IndicatorLayer entry point
│   │   └── lbp.py                 ← LBP implementation
│   ├── signals/
│   ├── decisions/
│   ├── allocation/
│   ├── simulation/
│   ├── analytics/
│   └── presentation/
├── tests/              ← mirrors src/tassall/ structure
│   ├── conftest.py
│   ├── test_contracts.py
│   ├── test_orchestrator.py
│   ├── market_data/
│   ├── indicators/
│   │   ├── test_lbp.py
│   │   └── test_indicators.py
│   └── analytics/
│       └── test_analytics.py
├── configs/
│   ├── reference/      ← committed; canonical published models, multi-section files
│   │   ├── assets.ini         ← one [SECTION] per tracked instrument
│   │   ├── portfolios.ini     ← one [SECTION] per static portfolio
│   │   ├── tdm-variants.ini   ← TDM-ETF, TDM-PV, TDM-VMF, etc.
│   │   ├── adm-variants.ini   ← ADM-ETF, ADM-PV, ADM-VMF, adm-cash
│   │   ├── baa-variants.ini   ← BAA-Aggressive, BAA-Balanced
│   │   └── <standalone>.ini   ← single-model files not part of a family
│   └── private/        ← gitignored; one file per model; never read, never write, never reference
├── data/
│   ├── cache/          ← gitignored; fetched market data CSVs
│   └── custom/         ← gitignored; user-supplied data
└── outputs/            ← gitignored; backtest results and exports
```

---

## Naming Conventions

These are non-negotiable. Do not introduce exceptions.

- All Python files and folders: `snake_case`
- The entry point file for each layer package is named after its folder:
  `indicators/indicators.py`, `signals/signals.py`, `decisions/decisions.py`, etc.
- Dataclasses: `PascalCase` (e.g. `PriceData`, `Model`)
- Variables, functions, method names: `snake_case`
- Constants and registry keys: `UPPER_CASE` (e.g. `STRATEGY_REGISTRY`, `"XDM"`)
- Do NOT use `camelCase` anywhere — this is Python, not C# or JavaScript

---

## Hard Rules

### contracts.py
- ALL typed dataclasses live in `src/tassall/contracts.py` and nowhere else
- Every layer imports from `tassall.contracts`
- Do not define dataclasses inside layer packages
- Do not split contracts.py into multiple files without an explicit architectural decision

### Layer Boundaries
- Each layer consumes the contract from the layer above and produces the contract below
- No layer skips a contract or reaches across layer boundaries
- The Presentation layer does zero computation — if something needs calculating to render, it belongs in Analytics
- shift(1) is applied in the Allocation layer and only there
- Warmup truncation happens in the Simulation layer and only there

### Analytics Layer
- Entry point: `AnalyticsLayer.compute(result: BacktestResult, model: Model) -> MetricsResult`
- `MetricsResult` has 45 fields — all metrics are computed here, none in Presentation
- CAGR = annualised geometric mean of period returns: `(1 + gm_period)^ppy - 1`
  This matches PV exactly. Do NOT use elapsed calendar days for CAGR.
- Sharpe uses `ddof=1` (sample std) on excess returns, annualised by `sqrt(ppy)`
- Sortino denominator uses `mean(min(0, r_i)^2)` over all N periods (not just negative periods)
- Alpha = OLS intercept × ppy (arithmetic annualisation, not geometric)
- R² = OLS regression R², not `corr²`
- Treynor = `mean_period_excess / beta × ppy`
- `n < 2` guards on all functions that call `np.cov`, `std(ddof=1)`, or `np.corrcoef`
- `abs(std) < 1e-14` guard (not `== 0.0`) for near-zero std checks
- `market_correlation` is Pearson corr vs the model benchmark — it will not match
  PV's "Stock Market Correlation" when the model benchmark is not a broad market index
- TDM golden values are encoded as hardcoded constants in `tests/analytics/test_analytics.py`
  in the `TestPVVerification` class — do not change these without a deliberate re-baseline

### Presentation Layer
- Zero computation — if something must be calculated to render it, belongs in Analytics
- Never receives `Model` — use `metrics.parameters` dict only
- Entry point: `ExcelPresenter.render(result, metrics, output_dir)`
- `xlsxwriter` only — do not introduce `openpyxl`
- Debug Excel (`--dump-excel`) is a separate raw audit tool in the Orchestrator,
  not part of the Presentation layer

### Frequency Compatibility
- `BaseSource.source_frequency` must be declared on every source adapter: `"D"` (daily)
  or `"ME"` (monthly). The base class default is `"D"` — only override when the source
  is natively monthly.
- Monthly-native sources must NOT manually normalize dates to month-end in `_fetch_raw()` —
  `BaseSource._normalize()` does this automatically when `source_frequency == "ME"`.
- `MarketData.__init__` requires `registry` to be passed so it can populate
  `PriceData.source_frequencies`. The Orchestrator always passes `self._registry`.
- `Orchestrator.validate_frequency_compatibility(prices, model)` must be called
  immediately after `market_data.fetch()` in the run loop, before any other layer.
  Do not move it or remove it.

### Indicator Layer
- `IndicatorData.by_universe` DataFrames are always indexed at `trading_frequency` dates.
  The Indicator layer is solely responsible for this alignment — downstream layers never resample.
- `_compute_period_perf()` always returns a DataFrame with the same index as input prices.
  Never resample inside this function. The final resample happens once in `compute_lbp()`.
- LBP units: `"M"` (monthly) and `"D"` (daily) only. `"W"` (weekly) is not a supported unit.
- `lbp_weights` in INI files are integers that sum to 100 (percent). They are divided by 100
  inside `compute_lbp()` before use as fractions.
- `basic_model` in `conftest.py` uses `lbp_units=["M"]` and `lbp_weights=[100]` — not
  `"months"` or `1`. If you see legacy values, update them.
- All TAA strategy INI configs MUST include `indicators: LBP` — absence causes
  `IndicatorData.by_universe` to contain flat empty DataFrames, which crashes
  `_extract_scores()` in the Signal layer with `TypeError: Index must be a MultiIndex`.
  B&H strategy configs (ASSET, PORTFOLIO) do NOT need `indicators` — they bypass
  the Indicator layer entirely.

### Signal Layer
- Consumes: `IndicatorData`, `Model` → Produces: `SignalData`
- Entry point: `SignalLayer.compute(indicators, model)` in `signals/signals.py`
- **Gate 1 (Possession):** `possession_tickers` if non-empty, else `offensive_tickers`.
  - `ABSOLUTE` mode (default — XDM/TDM/ADM): PERF: any `asset_score > rf_score` → offensive.
    RANK: any `asset_score < rf_score` → offensive. All fail → defensive. Strict inequality.
  - `BREADTH` mode (BAA/VAA): count assets with `score > 0`; if count >=
    `possession_breadth_threshold` → offensive, else defensive. rf score is NOT used.
    NaN scores do not count as positive. Default threshold = 1 (BAA-Balanced style).
- **Gate 2 is Decision layer's responsibility** — Signal does NOT filter offensive assets by rf.
- OFFENSIVE/DEFENSIVE: rank-ordered top-N by `lbp_score`. PERF: highest wins. RANK: lowest wins.
- `num_assets` slots filled in order; unfilled slots are NaN (not an error).
- NaN scores = ticker unavailable = excluded from ranking before `idxmax`/`idxmin`.
- All-NaN rows produce NaN selections with a WARNING logged; full index always preserved.
- No shifting in this layer — all output represents end-of-period recommendations for NEXT period.
- `SignalData` carries selections only — no scores, no `decision_log`.
- `DecisionReason` is entirely the Decision layer's concern — Signal produces none.
- Debug logging via `logging.getLogger("tassall.signals")`.

### Model Store — Multi-Section Resolution
- `ModelStore` resolves models by scanning every `*.ini` file under
  `configs/reference/` and `configs/private/` (skipping `defaults.ini`,
  `backfills.ini`, and `configs/test/` entirely) and indexing every
  non-DEFAULT `[SECTION]` it finds — not by matching filename to model name.
- Each file is parsed with its own `configparser.ConfigParser()` instance
  (`.read([DEFAULTS_PATH, that_file])`) — never share one parser instance
  across files; a file's own `[DEFAULT]` section must never leak into
  another file's sections.
- Target grammar (case-insensitive): `NAME` (bare section name — matches in
  more than one file are not an error, every match runs), `file.ini` (every
  section in that file), `file.ini:SECTION` (always exactly one match).
- `ModelStore.load(name, config_dir=None)` is a thin wrapper over
  `resolve()` — zero or multiple matches raise `ModelError` pointing at the
  explicit forms. Callers needing multi-match behavior (the CLI) call
  `resolve()` + `load_section()` directly instead.
- `--sweep` requires the CLI's resolved target set to contain exactly one
  model — enforced as a single check after resolving all positional args,
  regardless of *why* there were multiple targets (ambiguous bare name,
  filename expansion, or `--all`).
- The CLI encodes each resolved match into `RunSpec.model_name` as the
  explicit `file.ini:SECTION` token — but that token is a **ModelStore
  lookup key only**. All filesystem- and log-facing identifiers (`run_id`,
  Excel/debug output filenames, per-run `[label]` log lines) are built from
  the hydrated `config.name` after load; the raw token must never reach a
  filename (it contains path separators and a colon — invalid on Windows;
  see the 2026-07-16 qualified-label bugfix). The summary output's `Model`
  column shows the hydrated `Model.name`, or `RunSpec.display_name` when
  set — the CLI sets it to `"NAME (file.ini)"` (short filename via
  `Path.name`, no path fragments) only when the same section name resolves
  in 2+ files. `RunSpec.variant` is a sweep-permutation label only; it is
  never used for file disambiguation.
- `configs/private/` keeps one file per model — the scan includes it, but
  nothing about the file-per-model convention there changes.

### configs/private/
- This folder is gitignored and contains proprietary model configurations
- Never read files from this folder in code that gets committed
- Never reference specific private model names in committed code or docs
- Never attempt to add, commit, or push anything from this folder

### configs/test/
- Committed (not gitignored) — test model INI files used in tests
- Naming convention: `{STRATEGY}-TEST.ini` (e.g. `TDM-TEST.ini`, `ADM-TEST.ini`)
- These are realistic model shapes but NOT real backtest configs:
  - Use the same tickers and source as the reference model (PV source for PV-verified models)
  - Use a shorter, closed date window (e.g. 2003-01-01 to 2022-12-31) to avoid data edge cases
- Load via `tests/fixtures.py` — do not construct Model objects inline when a named
  fixture exists and the test needs a realistic model shape
- Add a new entry here and in `tests/fixtures.py` whenever a new strategy test config
  is created

### tests/fixtures.py
- Single source of truth for named test model constants (`TDM_TEST`, etc.)
- Import pattern: `from tests.fixtures import TDM_TEST`
- Add a new constant here whenever a new `configs/test/` INI file is created
- Do NOT put anonymous/minimal model helpers here — those stay local to each test file
- The pre-loaded constants at module level are intentional — they catch INI parse errors
  at import time rather than mid-test

### data/ and outputs/
- Both are gitignored entirely
- Never attempt to commit files from these folders

### Strategy Registry
- Registry keys (e.g. `"XDM"`) are stable external contracts — do not rename them
- Class names are internal — rename freely
- A config referencing an unregistered key should fail fast with a clear error

Current registry:
```
"XDM"       → ExtendedDualMomentum    (Traditional/Accelerating Dual Momentum)
"ASSET"     → BuyAndHoldAsset         (Single-asset buy and hold)
"PORTFOLIO" → BuyAndHoldPortfolio     (Fixed-weight multi-asset portfolio)
"BAA"       → BoldAssetAllocation     (Bold Asset Allocation — B and A variants)
```

---

## Key Architectural Decisions

See `docs/DECISIONS.md` for the full decision log with rationale.

Summary of decisions an agent must respect:
- `src/` layout (not flat) — do not suggest flattening
- `pyproject.toml` only — no `setup.py`, no `requirements.txt`
- One INI file per model — superseded for `configs/reference/` (2026-07 addendum):
  purpose-scoped multi-section files are now allowed there (`assets.ini`,
  `portfolios.ini`, `tdm-variants.ini`, etc.); `configs/private/` still keeps
  one file per model, unchanged
- Registry dict for strategy resolution — not an enum, not a string switch
- `contracts.py` is a single flat file — do not split or scatter
- `source_frequency` on `BaseSource` — `"D"` default, `"ME"` for monthly sources
- `PriceData.source_frequencies` — populated by `MarketData`, consumed by Orchestrator
- `validate_frequency_compatibility` — Orchestrator static method, called post-fetch
- `IndicatorData` MultiIndex columns: `(ticker, indicator_name)` — do not flatten
- `_compute_period_perf` always returns original-indexed DataFrame — do not resample inside it
- PERF vs RANK: single `lbp_score` column — Signal layer checks `model.lbp_weighting` to sort direction
- Tie-breaking in Indicator layer (RANK mode) — do not move to Signal layer
- `possession_mode` is active — `"ABSOLUTE"` (default, XDM/TDM/ADM) or `"BREADTH"` (BAA/VAA).
  BREADTH compares canary scores against 0 (not rf). `possession_breadth_threshold` (default 1)
  sets minimum positive canaries required for offensive. Both fields parsed by ModelStore.
- DD-as-indicator deferred — `drawdown.py` reserved, do not implement without explicit instruction
- Per-universe LBP overrides are active — `compute_lbp()` calls `model.lbp(universe)`
  which resolves universe-specific lengths/units/weights/weighting falling back to
  model-level defaults. All six per-universe fields are parsed by ModelStore.
  `warmup_periods` is derived from model-level `max(lbp_lengths)` only — if a
  per-universe override has a longer lookback than model-level, warmup may be
  under-computed (known limitation, deferred)
- CAGR = geometric mean annual — do not use elapsed days formula
- Analytics `n < 2` guards — all dispersion/regression functions must guard against single-period input
- `indicator_data` omitted from `BacktestResult` — deferred; do not add without explicit instruction
- `strategy.run()` owns the pipeline — the Orchestrator calls `strategy.run(prices, model)`
  and receives `BacktestResult`; it does not call individual layers directly
- `TAABaseStrategy` is the base for full-pipeline TAA strategies; `BaseStrategy` is the
  root ABC for all strategy families including future B&H
- Layers are injected into strategy constructors by the Orchestrator — do not instantiate
  layers inside strategy classes
- `BuyAndHoldAsset` extends `BaseStrategy` directly — bypasses Indicator, Signal,
  Decision, and Allocation layers; calls SimulationLayer.run() with constant weights
- `BuyAndHoldPortfolio` extends `BaseStrategy` directly — same bypass pattern;
  `weights[t]` = beginning-of-period weights (append-before-update pattern).
  Rebalance dates use `.first()` (first trading date of each new rebalance period),
  which with append-before-update means January resets to target and December carries
  full-year drift — matching PV exactly. `index[0]` always included. Drift uses
  `pct_change(1)` on the same ME-resampled prices as `SimulationLayer` to avoid
  double-counting. `rebalance_frequency = "none"` starts at target and drifts forever.
  Weights always renormalize to sum to 1.0 each period.
- `BuyAndHoldAsset` and `BuyAndHoldPortfolio` read the traded asset list from
  `Model.tickers` (the dedicated ASSET/PORTFOLIO field — INI key `tickers:`),
  NOT from `offensive_tickers`; `portfolio_weights` (list[int], sums to 100)
  provides PORTFOLIO target weights. `Model.tickers` is also part of
  `_resolve_asset_tickers()`'s union in the Simulation layer — omitting it
  was the 2026-07-16 missing-asset-tab bug (`tassall gsg`)
- `rebalance_frequency` is a new Model field (default "ME") used only by PORTFOLIO
  strategy; TAA strategies use `trading_frequency` for rebalancing
- `AllocationLayer` is bypassed by all B&H strategies — it computes equal weights
  only and has no target-weight concept
- `portfolio_weights` and `rebalance_frequency` added to `Model` with defaults;
  no existing strategy or test is affected
- B&H stub contracts: `IndicatorData(by_universe={})`, minimal empty SignalData /
  DecisionData — required by BacktestResult contract, unused by Analytics
- No shift(1) in B&H strategies — look-ahead bias prevention is only relevant when
  a signal drives the allocation decision
- Orchestrator logging block is guarded for strategies without a full signal pipeline

---

## What To Do When Uncertain

1. Read `docs/ARCHITECTURE.md` first
2. Check `docs/DECISIONS.md` for prior decisions on the topic
3. Follow existing patterns in the codebase — consistency over cleverness
4. If a decision genuinely needs revisiting, flag it explicitly rather than
   quietly doing something different