# TASSALL Development Session Handoff
# Session 1 Complete — Ready for Session 2
# Date: 2026-03-09

---

## What Was Accomplished This Session

Full project scaffold is built, committed, and pushed to GitHub.
Repository: https://github.com/mattsmith321/tassall

Every layer exists as a stub with `raise NotImplementedError`.
The test harness is working. The strategy registry is working.
No implementation work has started yet — that begins next session.

---

## Environment

- Machine: Windows 11
- Python: 3.12.10 (system), venv at `.venv/`
- Editor: VS Code with PowerShell terminal
- Repo location: `C:\Users\matts\Projects\tassall`

### To Resume Work

```powershell
cd C:\Users\matts\Projects\tassall
.venv\Scripts\Activate.ps1
```

Prompt should show `(.venv)` prefix. Always use `python -m pip` — never bare `pip`.

### To Run Tests

```powershell
python -m pytest tests/ -v
```

Currently: 4 passing, 0 failing.

---

## Project Structure (Current State)

```
tassall/
├── .venv/                        ← gitignored
├── .gitignore
├── pyproject.toml
├── docs/
│   ├── ARCHITECTURE.md           ← full layer stack, contracts, terminology
│   ├── AGENTS.md                 ← agent orientation and hard rules
│   └── DECISIONS.md              ← architectural decision log with rationale
├── src/tassall/
│   ├── __init__.py               ← version string only
│   ├── contracts.py              ← ALL typed dataclasses (single source of truth)
│   ├── orchestrator.py           ← full pipeline coordination
│   ├── strategies/
│   │   ├── __init__.py           ← STRATEGY_REGISTRY lives here
│   │   ├── base_strategy.py      ← abstract base class
│   │   └── dual_momentum.py      ← XDM stub, registers itself in registry
│   ├── market_data/              ← stub
│   ├── strategy_store/           ← stub — NEXT TARGET
│   ├── indicators/               ← stub
│   ├── signals/                  ← stub
│   ├── decisions/                ← stub
│   ├── allocation/               ← stub
│   ├── simulation/               ← stub
│   ├── analytics/                ← stub
│   └── presentation/             ← stub (cli, excel, web)
├── configs/
│   ├── defaults.ini              ← does not exist yet, needs to be created
│   ├── reference/                ← does not exist yet, needs to be created
│   │   ├── tdm.ini
│   │   └── adm.ini
│   └── private/                  ← gitignored, proprietary models
├── data/
│   ├── cache/yfinance/           ← gitignored, populated at runtime
│   └── custom/                   ← gitignored, user-supplied data
├── tests/
│   ├── conftest.py               ← basic_model_config fixture
│   └── test_contracts.py         ← 4 passing smoke tests
└── outputs/                      ← gitignored
```

---

## Key Decisions to Remember

**Terminology — non-negotiable:**
- **Strategy** = the algorithm (code, class). Example: `ExtendedDualMomentum`
- **Model** = parameterized instance of a strategy (config, INI file). Example: TDM, ADM
- Strategy is the class. Model is the constructor arguments.

**Always use `python -m pip`** — never bare `pip` on this Windows machine.

**snake_case everywhere** — no camelCase, no PascalCase except class names and dataclasses.

**contracts.py is the only place for dataclasses** — never define them inside layer packages.

**Strategy registry keys are stable external contracts** — `"XDM"` never changes even if
the class is renamed.

---

## Next Session: Strategy Store Layer

The `strategy_store` layer is the first implementation target because nothing else
can run until we can load a `ModelConfig` from an INI file.

### Files to Implement

```
src/tassall/strategy_store/strategy_store.py   ← main target
configs/defaults.ini                            ← create this
configs/reference/tdm.ini                       ← create this
configs/reference/adm.ini                       ← create this
```

### What Needs to Be Built

The `StrategyStoreLayer.load()` method needs to:

1. Read an INI file using Python's `configparser` module (stdlib, no install needed)
2. Merge the `[DEFAULT]` section with the named model section
3. Parse each field into the correct type (strings, ints, dates, lists, TickerConfig objects)
4. Return a fully hydrated `ModelConfig` dataclass

### Known INI Format

```ini
[DEFAULT]
start_balance: 10000.0
data_source: yfinance
timestamp_format: %%Y%%m%%d_%%H%%M%%S

[TDM]
description: Traditional Dual Momentum (TDM)
strategy: XDM
indicators: LBP
possession_tickers:
offensive_tickers: VFINX VGTSX
defensive_tickers: VBMFX
lbp_lengths: 12
lbp_units: M
lbp_weights: 100
lbp_weighting: PERF
start_date: 1988-01-01
end_date: 2024-12-31
risk_free_ticker: VBMFX
benchmark_ticker: VFINX
output_path: outputs/
```

### Parsing Challenges to Discuss

- **Ticker lists** — space-separated strings need to become `list[TickerConfig]`
- **`possession_tickers` empty** — empty string maps to empty list (valid, means derive from offensive)
- **`lbp_lengths`, `lbp_weights`** — space-separated ints need to become `list[int]`
- **`start_date`, `end_date`** — strings need to become `date` objects
- **`TickerConfig` with `valid_from`/`valid_to`** — simple ticker strings become
  `TickerConfig(ticker="VFINX")` with None defaults for now;
  extended syntax TBD for when valid_from/valid_to are needed in config
- **One giant INI file** — needs to be split into one file per model

### Tests to Write

```
tests/strategy_store/
    test_strategy_store.py
```

Key scenarios:
- Load TDM config, verify all fields parse correctly
- Load config with empty `possession_tickers`, verify empty list
- Load config with unknown strategy key, verify clean error
- Load config with missing required field, verify clean error

---

## Outstanding Questions / Future Decisions

- **`TickerConfig` INI syntax** — when a ticker needs `valid_from`/`valid_to` in config,
  what does the INI syntax look like? (e.g. `VFINX:1988-01-01:` or a separate section?)
  Not needed for TDM/ADM but needs a decision before implementing models that use it.

- **`defaults.ini` merge strategy** — does `[DEFAULT]` live in a separate `defaults.ini`
  file merged at load time, or does each model INI carry its own `[DEFAULT]` section?
  `configparser` supports `[DEFAULT]` natively within a single file.

- **`StrategyStoreLayer.save_result()`** — what format do saved results take?
  JSON? CSV? Revisit when Analytics layer is implemented.

---

## Useful Commands Reference

```powershell
# Activate venv
.venv\Scripts\Activate.ps1

# Run all tests
python -m pytest tests/ -v

# Install new dependency (always use python -m pip)
python -m pip install <package>

# Add dependency to pyproject.toml then re-install
python -m pip install -e ".[dev]"

# Check what's installed in venv
python -m pip list

# Git status
git status

# Standard commit and push
git add <files>
git commit -m "message"
git push
```
