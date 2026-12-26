# TASSALL

[![tests](https://github.com/mattsmith321/tassall/actions/workflows/tests.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/tests.yml)
[![secret-scan](https://github.com/mattsmith321/tassall/actions/workflows/secret-scan.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/secret-scan.yml)
[![complexity](https://github.com/mattsmith321/tassall/actions/workflows/complexity.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/complexity.yml)
[![lint](https://github.com/mattsmith321/tassall/actions/workflows/lint.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/lint.yml)
[![audit](https://github.com/mattsmith321/tassall/actions/workflows/audit.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/audit.yml)
[![typecheck](https://github.com/mattsmith321/tassall/actions/workflows/typecheck.yml/badge.svg)](https://github.com/mattsmith321/tassall/actions/workflows/typecheck.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![code style: ruff](https://img.shields.io/badge/code%20style-ruff-D7FF64.svg)](https://github.com/astral-sh/ruff)

**T**actical **ASS**et **ALL**ocation — a Python backtesting engine for
Tactical Asset Allocation strategies, specifically Dual Momentum variants.

TASSALL is a single CLI-driven application (not a library). Strategies are
code; models are INI-configured parameterizations of a strategy. A run
takes a model through a layered pipeline — market data → indicators →
signals → decisions → allocation → simulation → analytics — and renders
the results as Excel workbooks.

## Quick Start

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e .[dev]

tassall TDM --excel-results
```

See [docs/USAGE.md](docs/USAGE.md) for targets, flags, overrides, sweeps,
and required API keys.

## Example Output

`tassall --publish` builds a static report site from the example models. A
committed copy is in [examples/site/](examples/site/): clone the repository
and open `examples/site/index.html` in a browser. See
[examples/README.md](examples/README.md).

## Documentation

| Document | Contents |
|----------|----------|
| [docs/USAGE.md](docs/USAGE.md) | Running backtests: CLI targets, flags, `--set` / `--sweep`, env vars |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Big picture: layer stack, contracts, cross-layer invariants, orchestration |
| [docs/layers/](docs/layers/) | Per-layer deep dives (one document per pipeline layer) |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Architectural decision log with rationale |
| [docs/AGENTS.md](docs/AGENTS.md) | Build status and guardrails for AI coding agents |
| [docs/CHEATSHEET.md](docs/CHEATSHEET.md) | Personal PowerShell / tooling command reference |

## License

[MIT](LICENSE). TASSALL is a research and backtesting tool. Nothing in this
repository is investment advice, and a backtest says nothing certain about
future returns.
