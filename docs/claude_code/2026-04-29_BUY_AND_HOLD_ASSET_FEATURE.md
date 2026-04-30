# BUY_AND_HOLD_ASSET_FEATURE.md

**Type:** Feature
**Scope:** `src/tassall/strategies/`, `configs/test/`, `tests/`
**Goal:** Implement the `ASSET` strategy — a single-ticker buy-and-hold that holds
100% in one asset for the full backtest period with no rebalancing. Produces a
`BacktestResult` / `MetricsResult` through the same pipeline contracts as TAA
strategies so it can be compared side-by-side in the summary output.

---

## Context

Read `AGENTS.md` before touching any files. Full architectural reference in
`docs/ARCHITECTURE.md`. Decision log in `docs/DECISIONS.md`.

The `strategy.run()` refactor is complete. `BaseStrategy` is the root ABC with a
single `run(prices, model) -> BacktestResult` method. `TAABaseStrategy` extends it
for full-pipeline TAA strategies. This feature adds `BuyAndHoldAsset` as a second
concrete strategy that extends `BaseStrategy` directly — it bypasses Indicator,
Signal, Decision, and Allocation layers entirely.

**Why this is the right next step:** B&H Asset is the simplest possible strategy.
It validates the `strategy.run()` pattern for non-TAA strategies, produces the
comparison baseline rows for the summary table, and requires no new contracts,
no new layer logic, and no changes to Analytics or Presentation.

---

## Design Decisions

### `BuyAndHoldAsset` extends `BaseStrategy` directly

It does not extend `TAABaseStrategy` — it has no indicators, no signals, no
decisions, no allocation shift. It constructs `BacktestResult` directly by calling
only `SimulationLayer.run()`.

### Single ticker from `offensive_tickers[0]`

The asset to hold is `model.offensive_tickers[0].ticker`. This field is already
required by `Model` and always present. No new `Model` fields are needed.

The INI convention for an ASSET model:
```ini
strategy = ASSET
offensive_tickers = VFINX    ; the single asset to hold
```

`defensive_tickers`, `possession_tickers`, and all LBP fields are not used by
this strategy. They should be absent from ASSET INI files. `ModelStore` will apply
defaults for missing optional fields — this is fine.

### `warmup_periods = 0` for ASSET models

ASSET models have no indicator warmup. Set `lbp_lengths = 0` in the INI so
`ModelStore` derives `warmup_periods = 0`. This means `MarketData.fetch()` fetches
exactly `[start_date, end_date]` with no warmup extension.

Wait — `ModelStore` derives `warmup_periods = max(lbp_lengths)`. If `lbp_lengths`
is absent from the INI, `ModelStore` will raise a parse error (it's a required
field). Check `model_store.py` to determine if `lbp_lengths` is required or
optional. **If required:** set `lbp_lengths = 0` in the INI and accept that
`warmup_periods = 0`. **If optional with a default:** omit it. Claude Code must
read `model_store.py` lines 130–175 to determine which applies before writing the
INI.

### `AllocationSeries` stub — constant 100% weight

`BuyAndHoldAsset.run()` builds a minimal `AllocationSeries` directly:

```python
index = <trading_frequency resampled index from prices>
ticker = model.offensive_tickers[0].ticker
weights = pd.DataFrame({ticker: 1.0}, index=index)
possession = pd.Series("offensive", index=index)
chosen_assets = pd.DataFrame({"final_asset_1": ticker}, index=index)
signal_period = pd.Series(index, index=index)

allocation = AllocationSeries(
    weights=weights,
    possession=possession,
    chosen_assets=chosen_assets,
    signal_period=signal_period,
)
```

No `shift(1)` is applied here — B&H has no look-ahead bias concern because there
is no signal to act on. The weights are constant from day one.

### Stub contracts for `indicator_data`, `signal_data`, `decision_data`

`BacktestResult` requires these three fields. `BuyAndHoldAsset` populates them
with minimal empty stubs — the same pattern already established in `test_analytics.py`:

```python
indicator_data = IndicatorData(by_universe={}, trading_frequency=model.trading_frequency)

signal_data = SignalData(
    by_universe={
        "possession": pd.DataFrame({"next_possession": pd.Series(dtype=object)},
                                    index=index),
        "offensive":  pd.DataFrame(index=index),
        "defensive":  pd.DataFrame(index=index),
    },
    trading_frequency=model.trading_frequency,
)

decision_data = DecisionData(
    decisions=pd.DataFrame(index=index),
    final_assets=pd.DataFrame({"final_asset_1": ticker}, index=index),
    final_possession=pd.Series("offensive", index=index),
    trading_frequency=model.trading_frequency,
)
```

### `SimulationLayer.run()` called with these stubs

`BuyAndHoldAsset.run()` calls `self.simulation_layer.run()` with the stub
`AllocationSeries` and stub contracts. `SimulationLayer` must handle these without
crashing. Verify that `SimulationLayer.run()` does not read from
`signal_data.by_universe` or `decision_data.decisions` in any way that would fail
on empty DataFrames. If it does, that is a bug to fix in `simulation.py` (not in
the B&H strategy).

### Orchestrator progress logging guard

The Orchestrator's logging block (after `strategy.run()`) reads:
```python
signals.by_universe["possession"]["next_possession"]
signals.by_universe["offensive"]["next_asset_1"]
signals.by_universe["defensive"]["next_asset_1"]
decisions.decisions["overridden"]
```

For B&H, `signals.by_universe["possession"]` has `next_possession` column but with
empty/`"offensive"` values, and `"offensive"` / `"defensive"` DataFrames are empty
(no `next_asset_1` column). This will raise `KeyError`.

**Fix:** Wrap the TAA-specific logging lines in a guard:

```python
# TAA-specific logging — skipped for strategies without full signal pipeline
if "next_possession" in signals.by_universe.get("possession", pd.DataFrame()).columns:
    poss_df = signals.by_universe["possession"]
    off_df  = signals.by_universe["offensive"]
    def_df  = signals.by_universe["defensive"]
    print(f"[{label}] Signals [possession]: ...")
    print(f"[{label}] Signals [offensive]:  ...")
    print(f"[{label}] Signals [defensive]:  ...")
    n_overrides = decisions.decisions["overridden"].eq(True).sum()
    print(f"[{label}] Decisions: ...")
else:
    print(f"[{label}] Signals:   N/A (buy-and-hold strategy)")
    print(f"[{label}] Decisions: N/A (buy-and-hold strategy)")
```

Similarly guard the indicator logging:
```python
if indicators.by_universe:
    for universe, df in indicators.by_universe.items():
        n_valid = df.dropna().shape[0] if not df.empty else 0
        print(f"[{label}] Indicators [{universe}]: ...")
else:
    print(f"[{label}] Indicators: N/A (buy-and-hold strategy)")
```

### Constructor signature for `BuyAndHoldAsset`

`_build_strategy()` in the Orchestrator passes all five layers as keyword arguments.
`BuyAndHoldAsset` only needs `simulation_layer` but must accept (and ignore) the
others to be compatible with the existing `_build_strategy()` call:

```python
class BuyAndHoldAsset(BaseStrategy):
    def __init__(
        self,
        simulation_layer: SimulationLayer,
        indicator_layer=None,   # accepted but unused
        signal_layer=None,      # accepted but unused
        decision_layer=None,    # accepted but unused
        allocation_layer=None,  # accepted but unused
    ) -> None:
        self.simulation_layer = simulation_layer
```

---

## What to Build

### 1. `src/tassall/strategies/buy_and_hold.py` *(new file)*

Implement `BuyAndHoldAsset` as described above. Full implementation:

```python
"""
buy_and_hold.py — Buy & Hold strategy implementations.

BuyAndHoldAsset: single-ticker, 100% weight, no rebalancing.
  Registry key: "ASSET"
  Config: offensive_tickers = <single ticker>

BuyAndHoldPortfolio: multi-ticker fixed weights, periodic rebalance.
  Registry key: "PORTFOLIO"
  Status: deferred — not implemented in this feature.
"""
from __future__ import annotations

import logging

import pandas as pd

from tassall.contracts import (
    AllocationSeries,
    BacktestResult,
    DecisionData,
    IndicatorData,
    Model,
    PriceData,
    SignalData,
)
from tassall.simulation.simulation import SimulationLayer
from tassall.strategies.base_strategy import BaseStrategy

logger = logging.getLogger("tassall.strategies.buy_and_hold")


class BuyAndHoldAsset(BaseStrategy):
    """
    Buy & Hold — Single Asset strategy (ASSET).

    Holds 100% in a single asset (model.offensive_tickers[0]) for the
    full backtest period with no rebalancing, no indicators, no signals.

    Bypasses Indicator, Signal, Decision, and Allocation layers entirely.
    Calls SimulationLayer.run() directly with a constant-weight allocation.
    """

    def __init__(
        self,
        simulation_layer: SimulationLayer,
        indicator_layer=None,   # accepted but unused — required by _build_strategy()
        signal_layer=None,      # accepted but unused
        decision_layer=None,    # accepted but unused
        allocation_layer=None,  # accepted but unused
    ) -> None:
        self.simulation_layer = simulation_layer

    def run(self, prices: PriceData, model: Model) -> BacktestResult:
        """
        Execute a buy-and-hold backtest for a single asset.

        Builds a constant-weight AllocationSeries and minimal stub contracts
        for indicator_data, signal_data, and decision_data, then delegates
        to SimulationLayer.run() to produce a standard BacktestResult.
        """
        ticker = model.offensive_tickers[0].ticker
        logger.debug("BuyAndHoldAsset.run(): ticker=%s, model=%s", ticker, model.name)

        # Build the rebalance-frequency index from prices
        index = _build_trading_index(prices, model)

        # Constant 100% allocation — no shift(1), no warmup row
        allocation = _build_allocation(ticker, index)

        # Minimal stub contracts — required by BacktestResult but unused by B&H
        indicator_data = _build_indicator_stub(model)
        signal_data    = _build_signal_stub(index, model)
        decision_data  = _build_decision_stub(ticker, index, model)

        return self.simulation_layer.run(
            allocation=allocation,
            prices=prices,
            indicators=indicator_data,
            signals=signal_data,
            decisions=decision_data,
            model=model,
        )
```

Implement the helper functions `_build_trading_index`, `_build_allocation`,
`_build_indicator_stub`, `_build_signal_stub`, `_build_decision_stub` as
module-level functions following the same pattern as other layer files.

`_build_trading_index`: resample the prices index to `model.trading_frequency`.
Use `prices.prices.resample(model.trading_frequency).last().index` — this matches
what `SimulationLayer` does internally for the weights alignment step.

### 2. `src/tassall/strategies/__init__.py`

Add `BuyAndHoldAsset` to the registry:

```python
from tassall.strategies.buy_and_hold import BuyAndHoldAsset

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM":   ExtendedDualMomentum,
    "ASSET": BuyAndHoldAsset,
}
```

### 3. `src/tassall/orchestrator.py`

Add the logging guards described in the Design Decisions section above. Only the
progress logging block changes — no other orchestrator logic changes.

### 4. `configs/test/VFINX-TEST.ini` *(new file)*

A test config for a single-asset B&H backtest using VFINX:

```ini
[VFINX-TEST]
description: Vanguard 500 Index Fund — buy and hold test fixture
strategy: ASSET
source: PV

offensive_tickers: VFINX
defensive_tickers:
possession_tickers:

# No LBP — set lbp_lengths appropriately so warmup_periods = 0
# (see Design Decisions section — check model_store.py first)

risk_free_ticker: CASH
benchmark_ticker: VFINX

num_assets: 1
trading_frequency: ME

start_date: 2003-01-01
end_date: 2022-12-31
start_balance: 10000
```

**Before writing the INI:** Read `model_store.py` to determine whether `lbp_lengths`
is a required field. Set it accordingly so `warmup_periods = 0`.

### 5. `tests/fixtures.py`

Add `VFINX_TEST`:

```python
VFINX_TEST: Model = load_test_model("VFINX-TEST")

__all__ = [
    "load_test_model",
    "TDM_TEST",
    "VFINX_TEST",
]
```

### 6. `tests/strategies/test_buy_and_hold.py` *(new file)*

Create `tests/strategies/` directory. Write unit tests covering:

**Structure tests:**
- `BuyAndHoldAsset` is in `STRATEGY_REGISTRY` under key `"ASSET"`
- `run()` returns a `BacktestResult` instance
- `result.portfolio_value` is a non-empty Series
- `result.period_returns` has the same index as `portfolio_value`
- `result.allocations.weights` has exactly one column (the asset ticker)
- `result.allocations.weights` values are all 1.0 (no NaN — no warmup row)
- `result.allocations.possession` values are all `"offensive"`
- `result.indicator_data.by_universe` is empty dict `{}`
- `result.signal_data` and `result.decision_data` are present (not None)

**Behavior tests:**
- Flat prices → zero period returns, portfolio stays at `start_balance`
- Rising prices → positive CAGR
- Single-period backtest produces one-row result
- Correct ticker used from `model.offensive_tickers[0]`

**Use synthetic price data** (same pattern as `test_simulation.py`) — do not
fetch live data in unit tests.

### 7. `tests/test_model_store.py`

Add `TestVFINXTestLoad` class (same pattern as `TestTDMTestLoad`), asserting:
- `VFINX_TEST.name == "VFINX-TEST"`
- `VFINX_TEST.strategy == "ASSET"`
- `VFINX_TEST.offensive_tickers[0].ticker == "VFINX"`
- `VFINX_TEST.warmup_periods == 0`
- `VFINX_TEST.risk_free_ticker.source == "PV"`

---

## What Does NOT Change

- `contracts.py` — no new dataclasses, no field additions
- `model_store.py` — no changes; `ASSET` models use existing fields
- All existing layer implementations — untouched
- `TAABaseStrategy`, `ExtendedDualMomentum` — untouched
- `test_analytics.py`, `test_simulation.py`, `test_orchestrator.py` — untouched
- `configs/reference/` — untouched

---

## Verification Steps

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Confirm ASSET is registered
python -c "from tassall.strategies import STRATEGY_REGISTRY; print(STRATEGY_REGISTRY.keys())"
# Expected: dict_keys(['XDM', 'ASSET'])

# 3. Confirm VFINX-TEST fixture loads
python -c "from tests.fixtures import VFINX_TEST; print(VFINX_TEST.name, VFINX_TEST.strategy, VFINX_TEST.warmup_periods)"
# Expected: VFINX-TEST ASSET 0

# 4. Smoke test with live data (only if PV cache is available)
python -m tassall.cli run VFINX-TEST --config-dir configs/test
# Expected: runs without error, CAGR is plausible (~8-10% for VFINX 2003-2022)
```

---

## Hard Constraints

- **Zero changes to any layer implementation**
- **Zero changes to `contracts.py`**
- **No `shift(1)` in `BuyAndHoldAsset`** — B&H has no look-ahead bias concern
- **`_build_strategy()` in Orchestrator is unchanged** — `BuyAndHoldAsset.__init__`
  must accept all five layer kwargs to remain compatible
- **`ASSET` registry key is the stable external contract** — do not rename it
- **Do not implement `BuyAndHoldPortfolio` in this feature** — explicitly deferred;
  add a `# PORTFOLIO: deferred` comment placeholder in `buy_and_hold.py` and a
  stub entry in the registry if desired, but no implementation
- **`warmup_periods` must be 0 for ASSET models** — verify via the INI and
  `model_store.py` field handling before writing the config

---

## Files to Create

- `src/tassall/strategies/buy_and_hold.py`
- `configs/test/VFINX-TEST.ini`
- `tests/strategies/__init__.py` *(empty, marks directory as package)*
- `tests/strategies/test_buy_and_hold.py`

## Files to Modify

- `src/tassall/strategies/__init__.py` — add `ASSET` to registry
- `src/tassall/orchestrator.py` — add logging guards for B&H strategies
- `tests/fixtures.py` — add `VFINX_TEST`
- `tests/test_model_store.py` — add `TestVFINXTestLoad`
- `AGENTS.md` — update Build Status table and Key Architectural Decisions

## Files to Leave Alone

- Everything in `src/tassall/` except the two files listed above
- `configs/reference/`
- All existing test files except `tests/fixtures.py` and `tests/test_model_store.py`

---

## Post-Completion: Update AGENTS.md

Add to Build Status table:
```
| Buy & Hold Asset | ✅ Complete | `strategies/buy_and_hold.py` |
```

Add to Key Architectural Decisions:
```
- `BuyAndHoldAsset` extends `BaseStrategy` directly — bypasses Indicator, Signal,
  Decision, and Allocation layers; calls SimulationLayer.run() with constant weights
- B&H stub contracts: `IndicatorData(by_universe={})`, minimal empty SignalData /
  DecisionData — required by BacktestResult contract, unused by Analytics
- No shift(1) in B&H strategies — look-ahead bias prevention is only relevant when
  a signal drives the allocation decision
- Orchestrator logging block is guarded for strategies without a full signal pipeline
```
