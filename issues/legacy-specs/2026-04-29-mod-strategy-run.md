# STRATEGY_RUN_MODIFICATION.md

**Type:** Modification
**Scope:** `src/tassall/strategies/`, `src/tassall/orchestrator.py`
**Goal:** Refactor `BaseStrategy` and `Orchestrator.run_batch()` so each strategy class
owns its pipeline slice via a `run()` method. The Orchestrator delegates to
`strategy.run()` instead of calling each layer explicitly inline.

**This is a pure refactoring. No new strategies. No new features. No behavior change.
All existing tests must pass before and after. PV-verified metrics must be identical.**

---

## Context

Read `AGENTS.md` before touching any files. Full architectural reference in
`docs/ARCHITECTURE.md`. Decision log in `docs/DECISIONS.md`.

Currently `Orchestrator.run_batch()` calls all pipeline layers explicitly in sequence:

```python
indicators = self.indicator_layer.compute(prices, config)
signals    = self.signal_layer.compute(indicators, config)
decisions  = self.decision_layer.compute(signals, config)
allocation = self.allocation_layer.compute(decisions, config)
result     = self.simulation_layer.run(allocation, prices, ...)
```

This works for XDM but will not scale. Buy & Hold strategies don't need Indicator,
Signal, or Decision layers. BAA needs different indicator scoring. Multi-sleeve
strategies need to run sub-pipelines. The Orchestrator cannot grow an if-branch for
every strategy family.

**The fix:** Move the pipeline call sequence into the strategy class itself. The
Orchestrator calls `strategy.run()` and receives a `BacktestResult`. Each strategy
owns exactly the layers it needs. The Orchestrator becomes a pure wiring layer.

---

## Architecture Decision: Layer Injection via Constructor

Strategy classes receive layer instances via their constructor, injected by the
Orchestrator. This keeps strategies testable (layers can be mocked) and keeps
layer instantiation in one place (the Orchestrator).

```python
# Orchestrator constructs layers once, injects into strategy
strategy = strategy_class(
    indicator_layer=self.indicator_layer,
    signal_layer=self.signal_layer,
    decision_layer=self.decision_layer,
    allocation_layer=self.allocation_layer,
    simulation_layer=self.simulation_layer,
)
result = strategy.run(prices=prices, model=config)
```

Strategies that don't need a layer simply don't use it. They are not required to
accept layers they don't need — see `BaseStrategy` design below.

---

## What Changes

### 1. `src/tassall/strategies/base_strategy.py`

Replace the current `BaseStrategy` with this design:

```python
from abc import ABC, abstractmethod
from tassall.contracts import Model, PriceData, BacktestResult


class BaseStrategy(ABC):
    """
    Abstract base class for all TASSALL strategies.

    A strategy defines the algorithm and owns its pipeline slice.
    The Orchestrator calls strategy.run() and receives a BacktestResult.

    Layer injection: subclasses declare which layers they need as constructor
    parameters. The Orchestrator passes all available layers; each strategy
    accepts only what it uses.

    Strategy vs Model: strategy = the algorithm (this class).
    Model = parameterized instance (INI config). Never conflate the two.
    """

    @abstractmethod
    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """
        Execute the full pipeline for this strategy and return a BacktestResult.

        Implementations call only the layers they need. The result must be a
        fully populated BacktestResult as defined in contracts.py — identical
        contract regardless of strategy family.
        """
        raise NotImplementedError
```

**Remove** `compute_signals()` and `compute_decisions()` from `BaseStrategy`.
These were placeholders that are now superseded by `run()`. They move to a
`TAABaseStrategy` intermediate class (see below).

### 2. New intermediate ABC: `TAABaseStrategy`

Add this class to `base_strategy.py` below `BaseStrategy`. It is the base for
all TAA strategies that use the full Indicator → Signal → Decision → Allocation →
Simulation pipeline:

```python
from tassall.indicators.indicators import IndicatorLayer
from tassall.signals.signals import SignalLayer
from tassall.decisions.decisions import DecisionLayer
from tassall.allocation.allocation import AllocationLayer
from tassall.simulation.simulation import SimulationLayer


class TAABaseStrategy(BaseStrategy):
    """
    Base class for TAA strategies using the full pipeline:
    Indicator → Signal → Decision → Allocation → Simulation.

    Subclasses override compute_signals() and compute_decisions() to
    implement strategy-specific logic. The run() method wires them together.
    """

    def __init__(
        self,
        indicator_layer: IndicatorLayer,
        signal_layer: SignalLayer,
        decision_layer: DecisionLayer,
        allocation_layer: AllocationLayer,
        simulation_layer: SimulationLayer,
    ) -> None:
        self.indicator_layer = indicator_layer
        self.signal_layer    = signal_layer
        self.decision_layer  = decision_layer
        self.allocation_layer = allocation_layer
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """Execute the full TAA pipeline."""
        indicators = self.indicator_layer.compute(prices, model)
        signals    = self.compute_signals(indicators, model)
        decisions  = self.compute_decisions(signals, model)
        allocation = self.allocation_layer.compute(decisions, model)
        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicators,
            signals=signals,
            decisions=decisions,
            model=model,
        )

    @abstractmethod
    def compute_signals(
        self, indicators: "IndicatorData", model: Model
    ) -> "SignalData":
        raise NotImplementedError

    @abstractmethod
    def compute_decisions(
        self, signals: "SignalData", model: Model
    ) -> "DecisionData":
        raise NotImplementedError
```

### 3. `src/tassall/strategies/dual_momentum.py`

Update `ExtendedDualMomentum` to extend `TAABaseStrategy` instead of `BaseStrategy`,
and implement `compute_signals()` and `compute_decisions()` by delegating to the
injected layers:

```python
from tassall.strategies.base_strategy import TAABaseStrategy
from tassall.contracts import Model, IndicatorData, SignalData, DecisionData


class ExtendedDualMomentum(TAABaseStrategy):
    """Extended Dual Momentum strategy (XDM).

    Implements relative and absolute momentum across offensive,
    defensive, and possession universes using the full TAA pipeline.
    Signal and Decision logic is delegated to the injected layers.
    """

    def compute_signals(
        self, indicators: IndicatorData, model: Model
    ) -> SignalData:
        return self.signal_layer.compute(indicators, model)

    def compute_decisions(
        self, signals: SignalData, model: Model
    ) -> DecisionData:
        return self.decision_layer.compute(signals, model)
```

### 4. `src/tassall/orchestrator.py`

**In `__init__`:** No changes to layer construction. Add strategy instantiation
logic: after constructing all layers, define a helper that builds a strategy instance
given a strategy class. Do not pre-instantiate strategies — instantiate per-run so
future stateful strategies work correctly.

**In `run_batch()`:** Replace the explicit layer call sequence with `strategy.run()`.

Current code (lines ~184–199):
```python
indicators = self.indicator_layer.compute(prices, config)
signals    = self.signal_layer.compute(indicators, config)
decisions  = self.decision_layer.compute(signals, config)
allocation = self.allocation_layer.compute(decisions, config)
result     = self.simulation_layer.run(
    allocation=allocation,
    prices=prices,
    indicators=indicators,
    signals=signals,
    decisions=decisions,
    model=config,
)
```

Replace with:
```python
strategy = self._build_strategy(strategy_class)
result   = strategy.run(prices=prices, model=config)
```

Add `_build_strategy()` as a private method on `Orchestrator`:

```python
def _build_strategy(self, strategy_class: type) -> "BaseStrategy":
    """
    Instantiate a strategy with injected layer references.

    All layers are passed; each strategy constructor accepts only what it needs.
    TAA strategies (TAABaseStrategy subclasses) accept all five pipeline layers.
    Future B&H strategies will accept only simulation_layer.
    """
    return strategy_class(
        indicator_layer=self.indicator_layer,
        signal_layer=self.signal_layer,
        decision_layer=self.decision_layer,
        allocation_layer=self.allocation_layer,
        simulation_layer=self.simulation_layer,
    )
```

**The progress logging block** (lines ~208–243) currently reads directly from
`indicators`, `signals`, `decisions`, `allocation` local variables. After the
refactor these are no longer local variables in `run_batch()` — they live inside
`strategy.run()`. Extract them from `result` instead, which carries all layer
outputs as `result.allocations`, `result.signal_data`, `result.decision_data`,
`result.indicator_data`, `result.price_data`. Update the logging block accordingly:

```python
# Progress logging — read from result (all layer outputs carried forward)
indicators = result.indicator_data
signals    = result.signal_data
decisions  = result.decision_data
allocation = result.allocations
```

This is a read-only reassignment for logging purposes only. The rest of the logging
block is unchanged.

**The `_dump_debug_excel()` call** also takes `indicators`, `signals`, `decisions`,
`allocation` as arguments — these are now sourced from `result` via the same
reassignment above. No change to the `_dump_debug_excel()` function signature.

**Remove the now-unused imports** from `orchestrator.py`:
- `from tassall.indicators.indicators import IndicatorLayer` — still needed (layer instantiation in `__init__`)
- `from tassall.signals.signals import SignalLayer` — still needed
- `from tassall.decisions.decisions import DecisionLayer` — still needed
- `from tassall.allocation.allocation import AllocationLayer` — still needed
- `from tassall.simulation.simulation import SimulationLayer` — still needed

All layer imports remain. No imports are removed from `orchestrator.py`.

---

## What Does NOT Change

- Layer implementations: `IndicatorLayer`, `SignalLayer`, `DecisionLayer`,
  `AllocationLayer`, `SimulationLayer`, `AnalyticsLayer` — **untouched**
- `contracts.py` — **untouched**
- `BacktestResult` contract — identical output, identical field population
- `_dump_debug_excel()` function — **untouched** (signature unchanged)
- `validate_frequency_compatibility()` — **untouched**, called in same place
- Coverage gap logging — **untouched**
- Analytics, Excel, summary record logic — **untouched**
- All test files — **no changes required** (see note below)

---

## Test Strategy

**No test file changes should be needed.** The existing test suite covers layer
behavior directly — those tests don't go through the Orchestrator. The Orchestrator
tests in `test_orchestrator.py` mock the market data layer and test frequency
compatibility — those mocks remain valid after the refactor.

After completing the changes, run the full suite:

```powershell
python -m pytest tests/ -v
```

All tests must pass. If any test fails, diagnose before moving on — do not suppress
or skip failures.

### Optional smoke test

If a PV data cache is available locally, run TDM end-to-end and confirm metrics
are unchanged:

```powershell
python -m tassall.cli run TDM
```

Expected: CAGR, Sharpe, Sortino, MaxDD match prior run output. If no cache is
available, skip this step — the unit tests are sufficient to confirm correctness
of the refactor.

---

## Hard Constraints

- **Zero changes to any layer implementation** (`indicators/`, `signals/`,
  `decisions/`, `allocation/`, `simulation/`, `analytics/`)
- **Zero changes to `contracts.py`**
- **Zero changes to test files** unless a test is directly testing `BaseStrategy`
  abstract methods and needs updating to reflect the new ABC structure
- **`TAABaseStrategy.run()` must call layers in identical order** to the current
  Orchestrator sequence — do not reorder
- **Do not add `indicator_data` to `BacktestResult`** — this is explicitly deferred
  per `AGENTS.md`; `result.indicator_data` already exists per the current contract,
  use it as-is
- **One INI file per model** — do not touch configs
- **Strategy registry keys are unchanged** — `"XDM"` remains `"XDM"`

---

## Files to Modify

- `src/tassall/strategies/base_strategy.py` — replace `BaseStrategy`, add `TAABaseStrategy`
- `src/tassall/strategies/dual_momentum.py` — extend `TAABaseStrategy`, implement delegates
- `src/tassall/orchestrator.py` — replace inline layer calls with `strategy.run()`,
  add `_build_strategy()`, update progress logging to read from `result`

## Files to Leave Alone

- Everything in `src/tassall/` except the three files above
- All test files
- All configs
- `AGENTS.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`

---

## Post-Completion: Update AGENTS.md

After tests pass, add the following to the `## Key Architectural Decisions` summary
section in `AGENTS.md`:

```
- `strategy.run()` owns the pipeline — the Orchestrator calls `strategy.run(prices, model)`
  and receives `BacktestResult`; it does not call individual layers directly
- `TAABaseStrategy` is the base for full-pipeline TAA strategies; `BaseStrategy` is the
  root ABC for all strategy families including future B&H
- Layers are injected into strategy constructors by the Orchestrator — do not instantiate
  layers inside strategy classes
```
