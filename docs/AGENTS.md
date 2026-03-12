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
│   │       ├── base_source.py     ← native_frequency lives here
│   │       ├── yfinance_source.py
│   │       ├── fredapi_source.py
│   │       └── private/           ← gitignored
│   ├── model_store/
│   ├── indicators/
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
│   └── market_data/
├── configs/
│   ├── reference/      ← committed; canonical published model INI files
│   └── private/        ← gitignored; never read, never write, never reference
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

### Frequency Compatibility
- `BaseSource.native_frequency` must be declared on every source adapter: `"D"` (daily)
  or `"ME"` (monthly). The base class default is `"D"` — only override when the source
  is natively monthly.
- Monthly-native sources must NOT manually normalize dates to month-end in `_fetch_raw()` —
  `BaseSource._normalize()` does this automatically when `native_frequency == "ME"`.
- `MarketData.__init__` requires `registry` to be passed so it can populate
  `PriceData.source_frequencies`. The Orchestrator always passes `self._registry`.
- `Orchestrator.validate_frequency_compatibility(prices, model)` must be called
  immediately after `market_data.fetch()` in the run loop, before any other layer.
  Do not move it or remove it.

### configs/private/
- This folder is gitignored and contains proprietary model configurations
- Never read files from this folder in code that gets committed
- Never reference specific private model names in committed code or docs
- Never attempt to add, commit, or push anything from this folder

### data/ and outputs/
- Both are gitignored entirely
- Never attempt to commit files from these folders

### Strategy Registry
- Registry keys (e.g. `"XDM"`) are stable external contracts — do not rename them
- Class names are internal — rename freely
- A config referencing an unregistered key should fail fast with a clear error

---

## Key Architectural Decisions

See `docs/DECISIONS.md` for the full decision log with rationale.

Summary of decisions an agent must respect:
- `src/` layout (not flat) — do not suggest flattening
- `pyproject.toml` only — no `setup.py`, no `requirements.txt`
- One INI file per model — do not consolidate into a single file
- Registry dict for strategy resolution — not an enum, not a string switch
- `contracts.py` is a single flat file — do not split or scatter
- `native_frequency` on `BaseSource` — `"D"` default, `"ME"` for monthly sources
- `PriceData.source_frequencies` — populated by `MarketData`, consumed by Orchestrator
- `validate_frequency_compatibility` — Orchestrator static method, called post-fetch

---

## What To Do When Uncertain

1. Read `docs/ARCHITECTURE.md` first
2. Check `docs/DECISIONS.md` for prior decisions on the topic
3. Follow existing patterns in the codebase — consistency over cleverness
4. If a decision genuinely needs revisiting, flag it explicitly rather than
   quietly doing something different