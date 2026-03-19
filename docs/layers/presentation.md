# Presentation Layer

**Pipeline position:** Final — consumes `BacktestResult` + `MetricsResult`, produces output  
**Status:** Phase 1 (Excel + CLI) — in progress | Phase 2 (Web UI) — deferred  
**Entry points:**
- `src/tassall/presentation/cli.py` — CLI entry point
- `src/tassall/presentation/excel.py` — Excel renderer
- `src/tassall/presentation/web/` — deferred sub-package

---

## Responsibility

Render backtest results for human consumption. **Zero computation.** If something
must be calculated to render it, it belongs in the Analytics layer.

This layer is intentionally split into separate concerns with clean internal boundaries:
- `excel.py` — renders `MetricsResult` / `BacktestResult` → `.xlsx` file. No knowledge of CLI or web.
- `cli.py` — thin CLI wrapper; orchestrates a run and delegates to `excel.py` or stdout.
- `web/` — deferred REST API + browser client (see Phase 2 below).

---

## Files

```
src/tassall/presentation/
    __init__.py
    cli.py           ← CLI entry point; thin, delegates to excel.py or stdout
    excel.py         ← Excel renderer; no knowledge of CLI or web
    web/             ← deferred sub-package
        __init__.py
        api.py       ← REST endpoints (deferred)
        server.py    ← startup/config (deferred)
```

---

## Hard Rules

- **Zero computation.** Presentation never computes metrics, returns, or ratios.
  All values come from `MetricsResult` or `BacktestResult`.
- **Never receives `Model`.** `MetricsResult.parameters` is the dict snapshot.
- **`excel.py` has no import dependency on `cli.py` or `web/`.**
  Both CLI and the future web API call the same Excel renderer.

---

## Phase 1 — Excel Output + CLI

### Excel Renderer (`excel.py`)

Input: `MetricsResult`, `BacktestResult`  
Output: `.xlsx` file in `outputs/`

Planned sheets:
- **Summary** — key metrics from `MetricsResult` in formatted table
- **Annual Returns** — year-by-year return table (portfolio vs benchmark)
- **Allocations** — `AllocationSeries.chosen_assets` + `possession` per period
- **Portfolio Value** — `BacktestResult.portfolio_value` series
- **Drawdown** — drawdown series derived from portfolio value
- **Benchmark** — benchmark portfolio value and metrics

Debug sheets (enabled via `--dump-excel`):
- Prices, Returns, Indicators, Signals, Decisions, Weights (already produced by Orchestrator)

### CLI (`cli.py`)

Thin wrapper around the Orchestrator. Responsibilities:
- Parse CLI arguments
- Invoke `Orchestrator.run()`
- Pass `BacktestResult` + `MetricsResult` to `excel.py` if `--generate-excel`
- Print summary metrics to stdout

CLI flags relevant to Presentation:
- `--generate-excel` — produce Excel output file
- `--dump-excel` — produce debug Excel sheets (existing flag)
- `--output-dir` — override default `outputs/` directory

---

## Phase 2 — Web UI (Deferred)

The web client is a materially different sub-system from Excel/CLI. It implies:
- A server process (FastAPI or similar)
- Model CRUD (create, edit, delete INI-backed models)
- Async run management (submit a backtest, poll for completion)
- Result storage and retrieval
- Browser-based result review
- Excel download from the browser

**Architectural note:** Phase 2 treats the rest of TASSALL as a library. It may
live in a separate repo. This decision will be made when Phase 2 is scoped.

Phase 2 will get its own kickoff document. The `web/` sub-package directory is
reserved but not yet built.