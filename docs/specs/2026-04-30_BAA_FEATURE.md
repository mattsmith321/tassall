# BAA_FEATURE.md

**Type:** Feature
**Scope:** `src/tassall/strategies/`, `configs/reference/`, `configs/test/`, `tests/`
**Prerequisites (must be applied in order before this feature):**
  1. `PER_UNIVERSE_LBP_MODIFICATION.md`
  2. `POSSESSION_BREADTH_MODIFICATION.md`

---

## Context

Read `AGENTS.md` before touching any files.

BAA (Bold Asset Allocation) is a Wouter Keller strategy using:
- **Possession/canary universe**: 2 assets (VWO, BND) scored by 13612W momentum.
  Go offensive only if ≥ 1 of 2 canaries has positive 13612W score (BREADTH mode,
  threshold=1).
- **Offensive universe**: 5 assets scored by 13612W momentum. Hold top 1 by score.
- **Defensive universe**: depends on variant (see BAA-B vs BAA-A below).

Both BAA variants (Balanced and Aggressive) share the same strategy class and differ
only in their INI configs.

### BAA-Balanced (BAA-B)
- Offensive: SPY, IWM, EFA, EEM, AGG (top 1)
- Defensive: IEF, BIL (top 1 by 13612W)
- Possession/canary: VWO, BND (≥1 positive)

### BAA-Aggressive (BAA-A)
- Offensive: QQQ, IWM, EFA, EEM, SPY (top 1)
- Defensive: IEF, BIL (top 1 by 13612W)
- Possession/canary: VWO, BND (≥1 positive)

Reference: Wouter Keller, "Bold Asset Allocation" (2022), SSRN.
Verification target: BestFolio.app BAA-B and BAA-A results.

---

## Design

### Strategy class: `BoldAssetAllocation`

Extends `TAABaseStrategy`. Delegates `compute_signals()` and `compute_decisions()`
to the injected layers — same pattern as `ExtendedDualMomentum`.

The entire BAA algorithm is expressed through the INI config:
- Per-universe LBP overrides (13612W for all universes)
- `possession_mode = BREADTH`
- `possession_breadth_threshold = 1`
- Standard `num_assets = 1` offensive selection

No new strategy-specific code is needed beyond registering the class. The strategy
class body is effectively identical to `ExtendedDualMomentum` — both are thin
wrappers that delegate to the pipeline. Their separation exists because they are
distinct published strategies with different configs, not because they have
different code logic.

### 13612W scoring expressed as LBP config

`12*r1 + 4*r3 + 2*r6 + 1*r12` normalized to sum to 100:
- 12/19 = 63.16% → 63
- 4/19  = 21.05% → 21
- 2/19  = 10.53% → 11
- 1/19  =  5.26% → 5
- Sum = 100 ✅

INI fields:
```ini
lbp_lengths: 1 3 6 12
lbp_units:   M M M M
lbp_weights: 63 21 11 5
lbp_weighting: PERF
```

This applies to all three universes for BAA. No per-universe overrides needed
since all three use the same 13612W formula.

### Warmup periods

`max(lbp_lengths) = 12` → `warmup_periods = 12`. Correct for 13612W.

---

## What to Build

### 1. `src/tassall/strategies/bold_asset_allocation.py` *(new file)*

```python
"""
bold_asset_allocation.py — Bold Asset Allocation (BAA) strategy.

BAA uses 13612W momentum scoring for all universes and BREADTH mode
possession (canary) checking. Both BAA-Balanced and BAA-Aggressive
use this strategy class — they differ only in their INI configs.

Registry key: "BAA"

Reference: Wouter Keller, "Bold Asset Allocation" (2022), SSRN.
"""
from __future__ import annotations

from tassall.contracts import DecisionData, IndicatorData, Model, SignalData
from tassall.strategies.base_strategy import TAABaseStrategy


class BoldAssetAllocation(TAABaseStrategy):
    """
    Bold Asset Allocation strategy (BAA).

    Identical pipeline to ExtendedDualMomentum — both delegate signal
    and decision computation to the injected layers. The behavioral
    difference between BAA and XDM is entirely in the INI config:
      - BAA uses 13612W scoring (possession_mode=BREADTH, threshold=1)
      - XDM uses 12M scoring (possession_mode=ABSOLUTE)

    Strategy vs Model: this class is the algorithm. BAA-Balanced and
    BAA-Aggressive are two Model configs pointing at this class.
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

### 2. `src/tassall/strategies/__init__.py` — add to registry

```python
from tassall.strategies.bold_asset_allocation import BoldAssetAllocation

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM":  ExtendedDualMomentum,
    "ASSET": BuyAndHoldAsset,
    "PORTFOLIO": BuyAndHoldPortfolio,
    "BAA":  BoldAssetAllocation,
}
```

### 3. `configs/reference/BAA-B-YF.ini` *(new file)*

```ini
[BAA-B-YF]
description: Bold Asset Allocation — Balanced (BAA-B)
link: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3886988
strategy: BAA
source: YF

possession_tickers: VWO BND
offensive_tickers:  SPY IWM EFA EEM AGG
defensive_tickers:  IEF BIL

possession_mode: BREADTH
possession_breadth_threshold: 1

; 13612W scoring for all universes
lbp_lengths:   1 3 6 12
lbp_units:     M M M M
lbp_weights:   63 21 11 5
lbp_weighting: PERF

num_assets: 1
trading_frequency: ME

risk_free_ticker: BIL
benchmark_ticker: SPY

start_date: 2008-01-01
end_date: 2026-03-31
start_balance: 10000
```

Note on start date: BAA requires EEM data (available from 2003) and
IWM (available from 2000). 2008 is used as the reference start to
align with common community backtests for comparison against BestFolio.

### 4. `configs/reference/BAA-A-YF.ini` *(new file)*

```ini
[BAA-A-YF]
description: Bold Asset Allocation — Aggressive (BAA-A)
link: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3886988
strategy: BAA
source: YF

possession_tickers: VWO BND
offensive_tickers:  QQQ IWM EFA EEM SPY
defensive_tickers:  IEF BIL

possession_mode: BREADTH
possession_breadth_threshold: 1

; 13612W scoring for all universes
lbp_lengths:   1 3 6 12
lbp_units:     M M M M
lbp_weights:   63 21 11 5
lbp_weighting: PERF

num_assets: 1
trading_frequency: ME

risk_free_ticker: BIL
benchmark_ticker: SPY

start_date: 2008-01-01
end_date: 2026-03-31
start_balance: 10000
```

### 5. `configs/test/BAA-TEST.ini` *(new file)*

```ini
[BAA-TEST]
description: Bold Asset Allocation — test fixture
strategy: BAA
source: YF

possession_tickers: VWO BND
offensive_tickers:  SPY IWM EFA EEM AGG
defensive_tickers:  IEF BIL

possession_mode: BREADTH
possession_breadth_threshold: 1

lbp_lengths:   1 3 6 12
lbp_units:     M M M M
lbp_weights:   63 21 11 5
lbp_weighting: PERF

num_assets: 1
trading_frequency: ME

risk_free_ticker: BIL
benchmark_ticker: SPY

start_date: 2010-01-01
end_date: 2022-12-31
start_balance: 10000
```

### 6. `tests/fixtures.py` — add `BAA_TEST`

```python
BAA_TEST: Model = load_test_model("BAA-TEST")

__all__ = [
    "load_test_model",
    "TDM_TEST",
    "VFINX_TEST",
    "PORTFOLIO_TEST",
    "BAA_TEST",
]
```

### 7. `tests/strategies/test_baa.py` *(new file)*

```python
"""
test_baa.py — Unit tests for BoldAssetAllocation strategy.

Tests use synthetic price data only — no live data fetched.

## Test classes

  TestBAARegistry      — BAA key registered, class correct
  TestBAAStructure     — run() return type, result shape, contracts
  TestBAABreadthSignal — canary logic drives offensive/defensive correctly
  TestBAAVsXDM         — BAA with BREADTH gives different results than
                         equivalent ABSOLUTE config (validates mode matters)
"""
```

**`TestBAARegistry`:**
- `"BAA"` in `STRATEGY_REGISTRY`
- Maps to `BoldAssetAllocation`

**`TestBAAStructure`** (use synthetic prices, 8 tickers):
- `run()` returns `BacktestResult`
- `result.portfolio_value` non-empty
- `result.allocations.weights` has exactly one column (num_assets=1)
- `result.allocations.possession` contains only "offensive" / "defensive" values

**`TestBAABreadthSignal`:**
- Both canaries negative → all periods defensive → weights always on defensive asset
- Both canaries positive → all periods offensive → weights always on offensive asset
- Mixed canary signals → alternating possession matches canary count

```python
def test_all_negative_canaries_all_defensive(self):
    """When both canaries always negative, portfolio always holds defensive asset."""
    model = _make_baa_model()
    prices = _make_baa_prices_with_canary_direction("negative")
    result = _make_baa_strategy().run(prices=prices, model=model)
    assert (result.allocations.possession == "defensive").all()

def test_all_positive_canaries_all_offensive(self):
    """When both canaries always positive, portfolio always holds offensive asset."""
    model = _make_baa_model()
    prices = _make_baa_prices_with_canary_direction("positive")
    result = _make_baa_strategy().run(prices=prices, model=model)
    assert (result.allocations.possession == "offensive").all()
```

**`TestBAAVsXDM`:**
```python
def test_breadth_mode_differs_from_absolute_on_same_config(self):
    """BAA with BREADTH mode produces different possession than ABSOLUTE mode
    on the same prices, validating that possession_mode is actually used."""
    prices = _make_baa_prices_mixed_canary()

    model_breadth  = _make_baa_model(possession_mode="BREADTH")
    model_absolute = _make_baa_model(possession_mode="ABSOLUTE")

    strat = _make_baa_strategy()
    result_breadth  = strat.run(prices=prices, model=model_breadth)
    result_absolute = strat.run(prices=prices, model=model_absolute)

    # At least some periods should differ in possession
    poss_b = result_breadth.allocations.possession
    poss_a = result_absolute.allocations.possession
    assert not (poss_b == poss_a).all(), (
        "BREADTH and ABSOLUTE modes produced identical possession — "
        "possession_mode is not being applied"
    )
```

### 8. `tests/test_model_store.py` — add `TestBAATestLoad`

```python
class TestBAATestLoad:
    def test_loads_without_error(self):
        from tests.fixtures import BAA_TEST
        assert isinstance(BAA_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import BAA_TEST
        assert BAA_TEST.name == "BAA-TEST"
        assert BAA_TEST.strategy == "BAA"

    def test_possession_mode(self):
        from tests.fixtures import BAA_TEST
        assert BAA_TEST.possession_mode == "BREADTH"
        assert BAA_TEST.possession_breadth_threshold == 1

    def test_13612w_scoring(self):
        from tests.fixtures import BAA_TEST
        assert BAA_TEST.lbp_lengths == [1, 3, 6, 12]
        assert BAA_TEST.lbp_weights == [63, 21, 11, 5]

    def test_canary_tickers(self):
        from tests.fixtures import BAA_TEST
        tickers = [t.ticker for t in BAA_TEST.possession_tickers]
        assert tickers == ["VWO", "BND"]

    def test_warmup_periods(self):
        from tests.fixtures import BAA_TEST
        assert BAA_TEST.warmup_periods == 12
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. BAA registered
python -c "from tassall.strategies import STRATEGY_REGISTRY; print(list(STRATEGY_REGISTRY.keys()))"
# Expected: ['XDM', 'ASSET', 'PORTFOLIO', 'BAA']

# 3. BAA-TEST fixture loads
python -c "
from tests.fixtures import BAA_TEST
print(BAA_TEST.name, BAA_TEST.strategy)
print(BAA_TEST.possession_mode, BAA_TEST.possession_breadth_threshold)
print(BAA_TEST.lbp_lengths, BAA_TEST.lbp_weights)
"
# Expected:
# BAA-TEST BAA
# BREADTH 1
# [1, 3, 6, 12] [63, 21, 11, 5]

# 4. TDM unchanged (regression check)
tassall TDM
# Expected: same metrics as before

# 5. BAA-B smoke test (requires YF data cache)
tassall BAA-B-YF
# Expected: runs without error; CAGR and Max Drawdown plausible
# Cross-reference against BestFolio BAA-Balanced for ballpark validation

# 6. BAA-A smoke test
tassall BAA-A-YF
# Expected: runs without error; higher CAGR than BAA-B, higher drawdown
```

---

## Hard Constraints

- **`BoldAssetAllocation` is a thin wrapper** — do not add BAA-specific logic
  to the strategy class; all behavior flows from the INI config + pipeline
- **`ExtendedDualMomentum` is unchanged** — BAA shares the same code pattern
  but is a separate registered class
- **No new layer implementations** — this feature adds zero new layer code;
  all new behavior came from the two prerequisite modifications
- **Registry key `"BAA"` is the stable external contract** — do not rename
- **BAA-Balanced and BAA-Aggressive are INI configs, not subclasses** — the
  distinction between them is purely configuration

## Files to Create

- `src/tassall/strategies/bold_asset_allocation.py`
- `configs/reference/BAA-B-YF.ini`
- `configs/reference/BAA-A-YF.ini`
- `configs/test/BAA-TEST.ini`
- `tests/strategies/test_baa.py`

## Files to Modify

- `src/tassall/strategies/__init__.py` — add `BAA` to registry
- `tests/fixtures.py` — add `BAA_TEST`
- `tests/test_model_store.py` — add `TestBAATestLoad`
- `AGENTS.md` — update Build Status, add BAA to strategy registry docs

## Files to Leave Alone

- All layer implementations
- All existing strategy files
- All existing configs
- `contracts.py` (already updated by prerequisites)

## Post-Completion: Update `AGENTS.md`

Add to Build Status:
```
| BAA Strategy | ✅ Complete | `strategies/bold_asset_allocation.py` |
```

Add to Strategy Registry section:
```
Current registry:
  "XDM"       → ExtendedDualMomentum    (Traditional/Accelerating Dual Momentum)
  "ASSET"     → BuyAndHoldAsset         (Single-asset buy and hold)
  "PORTFOLIO" → BuyAndHoldPortfolio     (Fixed-weight multi-asset portfolio)
  "BAA"       → BoldAssetAllocation     (Bold Asset Allocation — B and A variants)
```
