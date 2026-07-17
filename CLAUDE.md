# CLAUDE.md — Tassall Agent Context

Read this file completely before touching any code. Everything here reflects
deliberate architectural decisions made across multiple design sessions.
Violating these rules silently is worse than stopping to ask.

The full decision log is in `docs/DECISIONS.md`. The full architecture reference
is in `docs/ARCHITECTURE.md`. The build status and agent guardrails are in
`docs/AGENTS.md`. When in doubt, read those files — they are authoritative.

---

## What This Project Is

TASSALL (Tactical ASSet ALLocation) is a Python backtesting engine for Tactical
Asset Allocation strategies, specifically Dual Momentum variants.

It is a **single application**, not a library. It is **not a web service yet** —
the current focus is a working CLI-driven backtest pipeline.

`fin-ds` (a prior market data library) was absorbed directly as an internal
package: `tassall/market_data/`. Do not treat it as an external dependency.

---

## Critical Terminology — Not Interchangeable

| Term | Definition |
|------|------------|
| **Strategy** | The algorithm: rules, indicators, ranking logic. Code. Stable. |
| **Model** | A parameterized instance of a strategy: tickers, lookbacks, thresholds. Config. Variable. |

**Strategy is the class. Model is the constructor arguments.**

`Model.strategy` holds a registry key (e.g. `"XDM"`), not a class name.
The registry in `src/tassall/strategies/__init__.py` maps keys to classes.

---

## Build Status

| Layer | Status |
|-------|--------|
| Market Data | ✅ Complete |
| Model Store | ✅ Complete |
| Indicator | ✅ Complete |
| Signal | ✅ Complete  |
| Decision | 🔲 Stub only |
| Allocation | 🔲 Stub only |
| Simulation | 🔲 Stub only |
| Analytics | 🔲 Stub only |
| Presentation | 🔲 Stub only |

---

## Project Layout

```
tassall/
├── docs/
│   ├── ARCHITECTURE.md     ← authoritative architecture reference
│   ├── DECISIONS.md        ← all architectural decisions with rationale
│   └── AGENTS.md           ← this file's companion; agent guardrails
├── src/tassall/
│   ├── contracts.py        ← ALL dataclasses live here and only here
│   ├── orchestrator.py
│   ├── strategies/
│   │   ├── __init__.py     ← STRATEGY_REGISTRY lives here
│   │   ├── base_strategy.py
│   │   └── dual_momentum.py
│   ├── market_data/
│   │   ├── market_data.py
│   │   ├── fetcher.py
│   │   ├── cache.py
│   │   ├── splice.py
│   │   └── sources/
│   │       ├── base_source.py      ← source_frequency class variable
│   │       ├── yfinance_source.py
│   │       ├── fredapi_source.py
│   │       └── private/            ← gitignored, never touch
│   ├── model_store/
│   │   └── model_store.py
│   ├── indicators/
│   │   ├── indicators.py           ← IndicatorLayer entry point
│   │   └── lbp.py                  ← LBP implementation
│   ├── signals/signals.py
│   ├── decisions/
│   │   ├── decisions.py
│   │   └── reasons.py              ← DecisionReason enum
│   ├── allocation/allocation.py
│   ├── simulation/simulation.py
│   ├── analytics/analytics.py
│   └── presentation/
│       ├── cli.py
│       ├── excel.py
│       └── web.py
├── tests/                  ← mirrors src/tassall/ structure
│   ├── conftest.py         ← shared fixtures (basic_model etc.)
│   └── indicators/
│       ├── test_lbp.py
│       └── test_indicators.py
├── configs/
│   ├── defaults.ini
│   ├── backfills.ini
│   ├── reference/          ← committed; multi-section files, e.g. assets.ini,
│   │                          portfolios.ini, tdm-variants.ini, adm-variants.ini,
│   │                          baa-variants.ini, plus standalone single-model files
│   ├── private/            ← gitignored, one file per model, never read or reference
│   └── test/               ← committed test-only configs, excluded from default
│                              ModelStore resolution scope
├── data/
│   ├── cache/              ← gitignored (YF/, FRED/, PV/ subfolders)
│   └── custom/             ← gitignored
└── outputs/                ← gitignored
```

---

## Naming Conventions — Non-Negotiable

- All Python files and folders: `snake_case`
- Each layer package entry point is named after its folder:
  `indicators/indicators.py`, `signals/signals.py`, etc.
- Dataclasses: `PascalCase`
- Variables, functions, methods: `snake_case`
- Constants and registry keys: `UPPER_CASE` (e.g. `STRATEGY_REGISTRY`, `"XDM"`)
- **No `camelCase` anywhere** — this is Python, not C# or JavaScript

---

## Hard Rules — Do Not Violate Without Explicit Instruction

### contracts.py
- ALL typed dataclasses live in `src/tassall/contracts.py` and **nowhere else**
- Every layer imports from `tassall.contracts`
- Never define dataclasses inside layer packages
- Never split contracts.py into multiple files

### Layer Boundaries
- Each layer consumes the contract from the layer above and produces the one below
- No layer skips a contract or reaches across layer boundaries
- Presentation layer: **zero computation** — if something needs calculating to render, it belongs in Analytics
- `shift(1)` is applied in the **Allocation layer only** — never anywhere else
- Warmup truncation happens in the **Simulation layer only** — never anywhere else

### Indicator Layer (complete — be careful here)
- `IndicatorData.by_universe` DataFrames are always indexed at `trading_frequency` dates
- The Indicator layer owns all resampling — downstream layers (Signal, Decision, Allocation) never resample
- `_compute_period_perf()` always returns a DataFrame with the **same index as input prices** — never resample inside this function
- LBP units: `"M"` (monthly) and `"D"` (daily) only — `"W"` is not a supported unit
- `lbp_weights` in INI files are integers summing to 100 — divided by 100 inside `compute_lbp()` before use
- `conftest.py` `basic_model` fixture uses `lbp_units=["M"]` and `lbp_weights=[100]`

### Source Adapters (market_data/sources/)
- `BaseSource.source_frequency` must be declared on every adapter: `"D"` (daily, default) or `"ME"` (monthly)
- Monthly-source adapters must NOT normalize dates in `_fetch_raw()` — `BaseSource._normalize()` does this automatically
- `MarketData.__init__` requires `registry` to be passed — the Orchestrator always passes `self._registry`

### Orchestrator
- `validate_frequency_compatibility(prices, model)` must be called immediately after `market_data.fetch()`, before any other layer — do not move or remove it

### Strategy Registry
- Registry keys (e.g. `"XDM"`) are **stable external contracts** — never rename them
- Class names are internal — rename freely
- An unregistered key must fail fast with a clear error

### Model Store — Multi-Section Resolution
- `ModelStore` resolves models by scanning `configs/reference/` and
  `configs/private/` and indexing every `[SECTION]` in every `*.ini` file
  (skipping `defaults.ini`, `backfills.ini`, `configs/test/`) — not by
  filename == section name == model name.
- Target grammar: bare `NAME` (ambiguous matches across files all run),
  `file.ini` (every section in it), `file.ini:SECTION` (always unambiguous).
- `--sweep` requires exactly one resolved model — see `docs/AGENTS.md` and
  the `[2026-07]` addendum in `docs/DECISIONS.md` for full detail.

### configs/private/
- Never read, reference, or write files in this folder in committed code
- Still one file per model — the multi-section resolution above only
  changes how `configs/reference/` is organized

### data/ and outputs/
- Both are fully gitignored — never commit files from these folders

---

## Key Invariants

**shift(1) — Look-Ahead Bias Prevention**
`weights[t]` is always and provably driven by `decisions[t-1]`.
The shift is applied once, in the Allocation layer, and nowhere else.

**Warmup Window — Single Truncation Point**
All layers upstream of Simulation operate on the full window including warmup.
Truncation happens once in the Simulation layer when producing `BacktestResult`.

**Availability Mask**
`PriceData.availability` is a bool DataFrame (date × ticker).
Indicator layer applies it: unavailable (date, ticker) cells become NaN.
Signal layer respects NaN scores: NaN tickers are ineligible for ranking.

**source_frequencies on PriceData**
`PriceData.source_frequencies: dict[str, str]` maps each ticker to its source's
`source_frequency`. Populated by `MarketData.fetch()`. Consumed by the Orchestrator
for compatibility validation.

---

## Ticker Token Syntax (INI files)

```
[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]
```

Examples:
```ini
VFINX                         # model default source
PV|CASH                       # PortfolioVisualizer source
FRED|DTB3                     # FRED source
YF|TSLA:2012-01-01:2023-12-31 # YF with both date bounds
TSLA:2012-01-01:              # model default, valid_from only
```

`TickerConfig.source` is **always resolved at parse time** by `ModelStore`.
No fallback logic exists downstream — the Fetcher routes directly via `registry[config.source]`.
Short registry keys (`YF`, `FRED`, `PV`) are stable external contracts.

---

## IndicatorData Column Structure

`IndicatorData.by_universe` DataFrames use a `pd.MultiIndex` on columns:
- Level 0: `"ticker"` (e.g. `"SPY"`)
- Level 1: `"indicator"` (e.g. `"lbp_score"`)

Access pattern: `df.xs("lbp_score", axis=1, level="indicator")` for all tickers.

PERF mode: higher `lbp_score` = better → Signal uses `idxmax`.
RANK mode: lower `lbp_score` = better → Signal uses `idxmin`.

---

## Signal Layer — Complete

- Consumes: `IndicatorData`, `Model` → Produces: `SignalData`
- Entry point: `SignalLayer.compute(indicators, model)` in `signals/signals.py`
- **Gate 1 (Possession):** `possession_tickers` if non-empty, else `offensive_tickers` (derived).
  PERF: any `asset_score > rf_score` → `"offensive"`. RANK: any `asset_score < rf_score` → `"offensive"`.
  Strict inequality — equal score goes defensive. All-NaN row → NaN + WARNING.
- **Gate 2 is the Decision layer's responsibility.** Signal picks top-N offensive assets purely
  by score with no rf comparison. Decision later checks whether each asset individually beats rf.
- OFFENSIVE/DEFENSIVE: rank-ordered top-N. PERF: highest score wins. RANK: lowest score wins.
- Unfilled slots (fewer non-NaN assets than `num_assets`) are NaN — not an error.
- **No shifting** — all output is end-of-period recommendations for the NEXT period.
- `SignalData` carries selections only: `next_possession`, `next_asset_1..N`. No scores, no audit log.
- `DecisionReason` is entirely the Decision layer's concern — Signal produces none.
- 248 tests passing (`tests/signals/test_signals.py`).

---

## Development Commands (Windows)

```powershell
# Activate venv
.venv\Scripts\Activate.ps1

# Run all tests
python -m pytest tests/ -v

# Install a dependency (always use python -m pip on Windows)
python -m pip install <package>

# Run the orchestrator
python -m tassall.orchestrator --models TDM

# Git
git add -A
git commit -m "message"
git push
```

---

## Testing Conventions

- Shared fixtures in `tests/conftest.py` — never duplicate setup in individual test files
- Use `np.allclose()` for Series/array floating-point comparison — not `pytest.approx`
- When injecting NaN into tests: target by label (`df.loc["2016-06-01", "adj_close"] = nan`), not by position (`iloc`)
- When asserting ffill round-trips: use `monthly_prices.index.intersection(result.index)` to find anchor dates — do NOT use `result.resample("ME").last()`

---

## What Is Deliberately Deferred — Do Not Implement

- **DD as indicator** (`drawdown.py` is reserved) — deferred until explicitly instructed
- **Per-universe LBP parameter overrides** — `Model.lbp(universe)` is wired but all universes currently use model-level defaults; do not activate without explicit instruction
- **Dynamic Universe Selection** — future layer above Market Data; do not add
- **Plugin system** — the registry is the first step; do not extend further without instruction
- **Web UI** — `presentation/web.py` is a stub; do not implement