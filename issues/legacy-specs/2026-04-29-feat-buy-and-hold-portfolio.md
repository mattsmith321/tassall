# BUY_AND_HOLD_PORTFOLIO_FEATURE.md

**Type:** Feature
**Scope:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`,
`src/tassall/strategies/buy_and_hold.py`, `configs/reference/`, `configs/test/`,
`tests/`
**Goal:** Implement the `PORTFOLIO` strategy — a multi-ticker buy-and-hold that
holds fixed target weights across N assets and rebalances periodically back to
those targets.

---

## Context

Read `AGENTS.md` before touching any files. Full architectural reference in
`docs/ARCHITECTURE.md`. Decision log in `docs/DECISIONS.md`.

`BuyAndHoldAsset` is complete and verified. `BuyAndHoldPortfolio` is the natural
next step — it completes the B&H family, produces the portfolio comparison rows
for the summary table, and forces the model config question into the open with
concrete requirements.

---

## Design Decisions

### New `Model` fields required

`Model` currently has no per-ticker weight concept. Portfolio needs two new fields:

**`portfolio_weights: list[int]`**
Integer percentages that sum to 100. Parallel list to `offensive_tickers` —
position N in `portfolio_weights` corresponds to position N in `offensive_tickers`.
INI key: `portfolio_weights`.
Validated: count must equal `len(offensive_tickers)`, sum must equal 100.
Default: empty list `[]` — absent for non-Portfolio strategies.

**`rebalance_frequency: str`**
How often to rebalance back to target weights. Pandas offset alias.
INI key: `rebalance_frequency`.
Examples: `"ME"` (monthly), `"QE"` (quarterly), `"YE"` (annually).
Default: `"ME"` — same as `trading_frequency` default.
Note: `rebalance_frequency` may differ from `trading_frequency`. A portfolio
that tracks monthly but only rebalances annually is valid.

These fields are **additive** — they are added to `Model` with defaults that
make them invisible to non-Portfolio strategies. No existing strategy is affected.

### Why not inline weights in the ticker token?

Extending `TickerConfig` with a `weight` field would be cleaner semantically
but mutates a shared contract in ways that leak Portfolio-specific concerns into
every layer that touches `TickerConfig`. The parallel-list approach follows the
existing `lbp_lengths` / `lbp_units` / `lbp_weights` pattern and requires zero
changes to `TickerConfig` or any downstream layer.

### `offensive_tickers` doubles as portfolio assets

For `PORTFOLIO` strategy models, `offensive_tickers` lists the portfolio's
constituent assets. `defensive_tickers` and `possession_tickers` are absent /
empty. This is semantically imperfect but functionally correct — it avoids
adding a `portfolio_tickers` field that would be redundant with `offensive_tickers`
for the current use case. This field naming tension is explicitly noted for the
future model config cleanup.

### `BuyAndHoldPortfolio` bypasses all layers except `SimulationLayer`

`AllocationLayer._build_weights()` computes equal weights across filled slots —
it has no concept of target weights. `BuyAndHoldPortfolio` must therefore bypass
`AllocationLayer` entirely and build `AllocationSeries.weights` directly with the
specified `portfolio_weights` fractions, exactly as `BuyAndHoldAsset` does.

### Rebalancing mechanics

A portfolio rebalances by resetting weights to target at each `rebalance_frequency`
date. Between rebalance dates, weights drift as assets grow at different rates.
However, `SimulationLayer` computes portfolio returns from weights dot-producted
with period returns — it does not model intra-period weight drift. This means:

**The simplest correct approach:** set the constant target weights on every
`rebalance_frequency` date. `SimulationLayer` treats each period independently
using the weights for that period, which is exactly equivalent to "reset to
target at period end" for period-return-based simulation.

**Concretely:** `AllocationSeries.weights` has target weights on
`rebalance_frequency` dates and carries those weights forward (ffill) to
`trading_frequency` dates between rebalances. Since we are doing period-return
simulation (not daily compounding of intra-period drift), this is correct.

For monthly rebalancing where `rebalance_frequency == trading_frequency`, every
row has the target weights — identical to `BuyAndHoldAsset` but with N columns.

### No `shift(1)` for portfolio

As with `BuyAndHoldAsset`, there is no look-ahead bias concern for a fixed-weight
B&H portfolio. The weights are constant and known in advance. No `shift(1)`.

---

## What to Build

### 1. `src/tassall/contracts.py` — add two fields to `Model`

Add to the `Model` dataclass after `num_assets`:

```python
# Portfolio parameters (PORTFOLIO strategy only — empty for all other strategies)
portfolio_weights:    list[int] = field(default_factory=list)
rebalance_frequency:  str       = "ME"
```

Import `field` from `dataclasses` is already present. No other changes to
`contracts.py`.

### 2. `src/tassall/model_store/model_store.py` — parse new fields

In `_hydrate()`, after the `num_assets` line, add:

```python
portfolio_weights   = self._parse_int_list(raw, "portfolio_weights", model_name)
rebalance_frequency = raw.get("rebalance_frequency", "ME").strip()
```

After all fields are parsed, add validation for Portfolio models:

```python
if strategy == "PORTFOLIO":
    if not portfolio_weights:
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' is required for "
            f"PORTFOLIO strategy"
        )
    if len(portfolio_weights) != len(offensive_tickers_parsed):
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' has "
            f"{len(portfolio_weights)} values but 'offensive_tickers' has "
            f"{len(offensive_tickers_parsed)} — counts must match"
        )
    if sum(portfolio_weights) != 100:
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' must sum to 100, "
            f"got {sum(portfolio_weights)}"
        )
```

Add `portfolio_weights` and `rebalance_frequency` to the `Model(...)` constructor
call at the end of `_hydrate()`.

Note: `offensive_tickers_parsed` is the already-parsed `list[TickerConfig]` for
offensive tickers. Use `len()` of that list for the count check.

### 3. `src/tassall/strategies/buy_and_hold.py` — implement `BuyAndHoldPortfolio`

Add the class after `BuyAndHoldAsset`. Full implementation guidance:

```python
class BuyAndHoldPortfolio(BaseStrategy):
    """
    Buy & Hold — Fixed-Weight Portfolio strategy (PORTFOLIO).

    Holds N assets at fixed target weights (model.portfolio_weights) and
    rebalances to those targets at model.rebalance_frequency intervals.

    Config convention:
        offensive_tickers = VTSMX VGTSX VBMFX
        portfolio_weights = 50 30 20
        rebalance_frequency = ME

    Bypasses Indicator, Signal, Decision, and Allocation layers entirely.
    Calls SimulationLayer.run() directly with target-weight allocation.

    Note on field naming: offensive_tickers doubles as the portfolio asset
    list for PORTFOLIO models. This naming tension is tracked for the future
    model config cleanup.
    """
```

The `run()` method follows the same structure as `BuyAndHoldAsset.run()`:

1. Extract tickers and weights from model:
   ```python
   tickers = [tc.ticker for tc in model.offensive_tickers]
   weights_pct = model.portfolio_weights   # list[int], sums to 100
   weights_frac = [w / 100.0 for w in weights_pct]
   ```

2. Build the trading index (same as Asset):
   ```python
   index = _build_trading_index(prices, model)
   ```

3. Build `AllocationSeries` with target weights:
   ```python
   allocation = _build_portfolio_allocation(tickers, weights_frac, index, model)
   ```

4. Build stub contracts (same pattern as Asset):
   ```python
   indicator_data = _build_indicator_stub(model)
   signal_data    = _build_signal_stub(index, model)
   decision_data  = _build_portfolio_decision_stub(tickers, index, model)
   ```

5. Call `self.simulation_layer.run(...)` — identical to Asset.

Add `_build_portfolio_allocation()` as a module-level helper:

```python
def _build_portfolio_allocation(
    tickers: list[str],
    weights_frac: list[float],
    index: pd.DatetimeIndex,
    model: Model,
) -> AllocationSeries:
    """
    Build a constant-weight AllocationSeries for a B&H portfolio.

    Weights are set to target on every rebalance_frequency date and
    carried forward (ffill) to trading_frequency dates between rebalances.
    For monthly rebalancing with monthly trading, every row is target weights.

    No shift(1) — B&H has no look-ahead bias concern.
    """
    # Build rebalance-date index at rebalance_frequency
    rebal_index = (
        pd.Series(index=index, dtype=float)
        .resample(model.rebalance_frequency)
        .last()
        .index
    )

    # Build target weights at rebalance dates
    target_weights = pd.DataFrame(
        {ticker: frac for ticker, frac in zip(tickers, weights_frac)},
        index=rebal_index,
    )

    # Reindex to full trading_frequency index and forward-fill between rebalances
    weights = target_weights.reindex(index, method="ffill")

    # possession is always "offensive" for B&H portfolio (no defensive concept)
    possession = pd.Series("offensive", index=index, dtype=object)

    # chosen_assets: one column per ticker (all held simultaneously)
    chosen_assets = pd.DataFrame(
        {f"final_asset_{i+1}": ticker for i, ticker in enumerate(tickers)},
        index=index,
    )

    signal_period = pd.Series(index, index=index)

    return AllocationSeries(
        weights=weights,
        possession=possession,
        chosen_assets=chosen_assets,
        signal_period=signal_period,
    )
```

Add `_build_portfolio_decision_stub()`:

```python
def _build_portfolio_decision_stub(
    tickers: list[str],
    index: pd.DatetimeIndex,
    model: Model,
) -> DecisionData:
    """Minimal DecisionData stub for B&H portfolio — all assets held always."""
    final_assets = pd.DataFrame(
        {f"final_asset_{i+1}": ticker for i, ticker in enumerate(tickers)},
        index=index,
    )
    return DecisionData(
        decisions=pd.DataFrame(index=index),
        final_assets=final_assets,
        final_possession=pd.Series("offensive", index=index, dtype=object),
        trading_frequency=model.trading_frequency,
    )
```

Note: `_build_indicator_stub()` and `_build_signal_stub()` from `BuyAndHoldAsset`
are reused unchanged.

### 4. `src/tassall/strategies/__init__.py` — add to registry

```python
from tassall.strategies.buy_and_hold import BuyAndHoldAsset, BuyAndHoldPortfolio

STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM":       ExtendedDualMomentum,
    "ASSET":     BuyAndHoldAsset,
    "PORTFOLIO": BuyAndHoldPortfolio,
}
```

### 5. `configs/reference/` — create portfolio INI files

**`configs/reference/PORTFOLIO-PV.ini`** — Bogleheads Three Fund (60/30/20):

```ini
[PORTFOLIO-PV]
description: Bogleheads Three Fund Portfolio (US/Intl/Bonds 50/30/20)
strategy: PORTFOLIO
source: PV

offensive_tickers:  VTSMX VGTSX VBMFX
portfolio_weights:  50 30 20
rebalance_frequency: ME

defensive_tickers:
possession_tickers:

risk_free_ticker: CASH
benchmark_ticker: VFINX

num_assets: 3
trading_frequency: ME

start_date: 1998-01-01
end_date: 2026-03-31
start_balance: 10000
```

**`configs/reference/PORTFOLIO-YF.ini`** — same portfolio, YF source:

```ini
[PORTFOLIO-YF]
description: Bogleheads Three Fund Portfolio (US/Intl/Bonds 50/30/20)
strategy: PORTFOLIO
source: YF

offensive_tickers:  VTI VXUS BND
portfolio_weights:  50 30 20
rebalance_frequency: ME

defensive_tickers:
possession_tickers:

risk_free_ticker: BIL
benchmark_ticker: VTI

num_assets: 3
trading_frequency: ME

start_date: 2010-01-01
end_date: 2026-03-31
start_balance: 10000
```

### 6. `configs/test/PORTFOLIO-TEST.ini` — test fixture

```ini
[PORTFOLIO-TEST]
description: Three-fund portfolio — test fixture
strategy: PORTFOLIO
source: PV

offensive_tickers:  VTSMX VGTSX VBMFX
portfolio_weights:  50 30 20
rebalance_frequency: ME

defensive_tickers:
possession_tickers:

risk_free_ticker: CASH
benchmark_ticker: VFINX

num_assets: 3
trading_frequency: ME

start_date: 2003-01-01
end_date: 2022-12-31
start_balance: 10000
```

### 7. `tests/fixtures.py` — add `PORTFOLIO_TEST`

```python
PORTFOLIO_TEST: Model = load_test_model("PORTFOLIO-TEST")

__all__ = [
    "load_test_model",
    "TDM_TEST",
    "VFINX_TEST",
    "PORTFOLIO_TEST",
]
```

### 8. `tests/strategies/test_buy_and_hold.py` — add Portfolio tests

Add `TestPortfolioRegistry`, `TestPortfolioStructure`, `TestPortfolioBehavior`
classes following the same patterns as the Asset test classes.

**`TestPortfolioRegistry`:**
- `PORTFOLIO` is in `STRATEGY_REGISTRY`
- Maps to `BuyAndHoldPortfolio`

**`TestPortfolioStructure`** (use synthetic prices, 3 tickers):
- `run()` returns `BacktestResult`
- `result.allocations.weights` has exactly 3 columns (one per ticker)
- Weight values match target fractions (0.5, 0.3, 0.2)
- Weights sum to 1.0 per row
- No NaN weights (no warmup row)
- `result.allocations.possession` all `"offensive"`
- `result.indicator_data.by_universe == {}`

**`TestPortfolioBehavior`:**

```python
def test_flat_prices_portfolio_stays_at_start_balance(self):
    """Equal flat prices → portfolio stays at start_balance."""
    ...

def test_equal_weight_flat_equivalent_to_any_weight(self):
    """With identical flat prices, weights don't affect outcome."""
    ...

def test_weights_sum_to_one_every_period(self):
    """portfolio_weights sum check — each row sums to 1.0."""
    ...

def test_monthly_rebalance_resets_weights_each_period(self):
    """With ME rebalance_frequency, every row has target weights."""
    model = _make_portfolio_model(rebalance_frequency="ME")
    ...
    assert np.allclose(result.allocations.weights.iloc[0].values, [0.5, 0.3, 0.2])
    assert np.allclose(result.allocations.weights.iloc[-1].values, [0.5, 0.3, 0.2])

def test_quarterly_rebalance_carries_weights_forward(self):
    """With QE rebalance_frequency, target weights on quarter-end dates,
    carried forward to monthly dates between rebalances."""
    model = _make_portfolio_model(
        trading_frequency="ME",
        rebalance_frequency="QE",
    )
    prices = _make_prices(["A", "B", "CASH"], start="2003-01-01", periods=400)
    result = _make_portfolio_strategy().run(prices=prices, model=model)
    # All rows must have valid (non-NaN) weights
    assert not result.allocations.weights.isna().any().any()
    # All rows must sum to 1.0
    row_sums = result.allocations.weights.sum(axis=1)
    assert np.allclose(row_sums.values, 1.0)

def test_unused_layers_accepted(self):
    strategy = BuyAndHoldPortfolio(
        simulation_layer=SimulationLayer(),
        indicator_layer=object(),
        signal_layer=object(),
        decision_layer=object(),
        allocation_layer=object(),
    )
    assert strategy.simulation_layer is not None
```

Add a `_make_portfolio_model()` helper to the test file:

```python
def _make_portfolio_model(
    tickers: list[str] = None,
    weights: list[int] = None,
    trading_frequency: str = "ME",
    rebalance_frequency: str = "ME",
    start_date: date = date(2003, 1, 1),
    end_date: date = date(2003, 12, 31),
    start_balance: float = 10_000.0,
) -> Model:
    tickers = tickers or ["A", "B", "CASH"]
    weights = weights or [50, 30, 20]
    return Model(
        name="PORTFOLIO-TEST",
        description="test",
        strategy="PORTFOLIO",
        start_date=start_date,
        end_date=end_date,
        start_balance=start_balance,
        trading_frequency=trading_frequency,
        rebalance_frequency=rebalance_frequency,
        offensive_tickers=[TickerConfig(t, source="PV") for t in tickers],
        defensive_tickers=[],
        risk_free_ticker=TickerConfig("CASH", source="PV"),
        benchmark_ticker=TickerConfig("A", source="PV"),
        num_assets=len(tickers),
        portfolio_weights=weights,
    )
```

### 9. `tests/test_model_store.py` — add `TestPortfolioTestLoad` and error cases

```python
class TestPortfolioTestLoad:
    def test_loads_without_error(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert isinstance(PORTFOLIO_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert PORTFOLIO_TEST.name == "PORTFOLIO-TEST"
        assert PORTFOLIO_TEST.strategy == "PORTFOLIO"

    def test_portfolio_weights(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert PORTFOLIO_TEST.portfolio_weights == [50, 30, 20]

    def test_weights_count_matches_tickers(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert len(PORTFOLIO_TEST.portfolio_weights) == \
               len(PORTFOLIO_TEST.offensive_tickers)

    def test_weights_sum_to_100(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert sum(PORTFOLIO_TEST.portfolio_weights) == 100

    def test_rebalance_frequency(self):
        from tests.fixtures import PORTFOLIO_TEST
        assert PORTFOLIO_TEST.rebalance_frequency == "ME"
```

Add to `TestErrorCases`:

```python
def test_portfolio_missing_weights_raises(self, tmp_path):
    ini = tmp_path / "bad.ini"
    ini.write_text(
        "[BAD]\n"
        "description: Missing portfolio weights\n"
        "strategy: PORTFOLIO\n"
        "offensive_tickers: VTSMX VGTSX VBMFX\n"
        # portfolio_weights absent
    )
    with pytest.raises(ModelError, match="portfolio_weights"):
        make_model_store().load("BAD", tmp_path)

def test_portfolio_weight_count_mismatch_raises(self, tmp_path):
    ini = tmp_path / "bad.ini"
    ini.write_text(
        "[BAD]\n"
        "description: Weight count mismatch\n"
        "strategy: PORTFOLIO\n"
        "offensive_tickers: VTSMX VGTSX VBMFX\n"
        "portfolio_weights: 50 50\n"   # 2 weights, 3 tickers
    )
    with pytest.raises(ModelError, match="counts must match"):
        make_model_store().load("BAD", tmp_path)

def test_portfolio_weight_sum_not_100_raises(self, tmp_path):
    ini = tmp_path / "bad.ini"
    ini.write_text(
        "[BAD]\n"
        "description: Weights don't sum to 100\n"
        "strategy: PORTFOLIO\n"
        "offensive_tickers: VTSMX VGTSX VBMFX\n"
        "portfolio_weights: 50 30 19\n"   # sums to 99
    )
    with pytest.raises(ModelError, match="sum to 100"):
        make_model_store().load("BAD", tmp_path)
```

---

## What Does NOT Change

- `TickerConfig` — no new fields, no grammar changes
- All layer implementations — `IndicatorLayer`, `SignalLayer`, `DecisionLayer`,
  `AllocationLayer`, `SimulationLayer`, `AnalyticsLayer` — untouched
- `BuyAndHoldAsset` — untouched
- `TAABaseStrategy`, `ExtendedDualMomentum` — untouched
- `configs/reference/TDM.ini`, `ADM.ini`, `ASSET-*.ini` — untouched
- All existing tests — untouched (new fields have defaults; no existing `Model`
  construction breaks)

---

## Verification Steps

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Confirm PORTFOLIO is registered
python -c "from tassall.strategies import STRATEGY_REGISTRY; print(list(STRATEGY_REGISTRY.keys()))"
# Expected: ['XDM', 'ASSET', 'PORTFOLIO']

# 3. Confirm PORTFOLIO-TEST fixture loads
python -c "
from tests.fixtures import PORTFOLIO_TEST
print(PORTFOLIO_TEST.name, PORTFOLIO_TEST.strategy)
print(PORTFOLIO_TEST.portfolio_weights)
print([t.ticker for t in PORTFOLIO_TEST.offensive_tickers])
"
# Expected:
# PORTFOLIO-TEST PORTFOLIO
# [50, 30, 20]
# ['VTSMX', 'VGTSX', 'VBMFX']

# 4. Smoke test with live data (only if PV cache is available)
tassall PORTFOLIO-PV
# Expected: runs without error, CAGR plausible (~7-8% for 60/30/20 1998-2026)

# 5. Sweep across multiple portfolios
tassall PORTFOLIO-PV --sweep "offensive_tickers=VTSMX VFINX"
# Expected: 2 runs; note that portfolio_weights stay at [50,30,20] which means
# count mismatch validation fires — this is EXPECTED and correct behavior.
# Single-asset sweeps need ASSET-PV, not PORTFOLIO-PV.
# Document this in the smoke test output.
```

---

## Hard Constraints

- **Zero changes to any layer implementation**
- **`TickerConfig` is unchanged** — no `weight` field added
- **`portfolio_weights` defaults to `[]`** — non-Portfolio `Model` objects are
  unaffected by the new field
- **`PORTFOLIO` registry key is the stable external contract** — do not rename
- **`offensive_tickers` doubles as portfolio asset list** — naming tension is
  explicitly noted in code comments but not resolved in this feature; resolution
  is deferred to the model config cleanup
- **Do not add `warmup_periods` logic for Portfolio** — `portfolio_weights` is
  not an indicator parameter; `warmup_periods` remains derived from `lbp_lengths`
  and stays 0 for Portfolio models (same as Asset)
- **Validation order in `_hydrate()`**: parse all fields first, then validate
  Portfolio-specific constraints — do not interleave validation with parsing

---

## Post-Completion: Update `AGENTS.md`

Add to Build Status:
```
| Buy & Hold Portfolio | ✅ Complete | `strategies/buy_and_hold.py` |
```

Add to Key Architectural Decisions:
```
- `BuyAndHoldPortfolio` uses `offensive_tickers` as the portfolio asset list
  and `portfolio_weights` (list[int], sums to 100) for target weights — naming
  tension with TAA use of offensive_tickers is tracked for future model config
  cleanup
- `rebalance_frequency` is a new Model field (default "ME") used only by
  PORTFOLIO strategy; TAA strategies use `trading_frequency` for rebalancing
- `AllocationLayer` is bypassed by all B&H strategies — it computes equal
  weights only and has no target-weight concept
- `portfolio_weights` and `rebalance_frequency` are added to `Model` with
  defaults; no existing strategy or test is affected
```

## Files to Create

- `configs/reference/PORTFOLIO-PV.ini`
- `configs/reference/PORTFOLIO-YF.ini`
- `configs/test/PORTFOLIO-TEST.ini`

## Files to Modify

- `src/tassall/contracts.py` — add `portfolio_weights` and `rebalance_frequency`
  to `Model`
- `src/tassall/model_store/model_store.py` — parse and validate new fields
- `src/tassall/strategies/buy_and_hold.py` — implement `BuyAndHoldPortfolio`
- `src/tassall/strategies/__init__.py` — add `PORTFOLIO` to registry
- `tests/fixtures.py` — add `PORTFOLIO_TEST`
- `tests/test_model_store.py` — add `TestPortfolioTestLoad` and error cases
- `tests/strategies/test_buy_and_hold.py` — add Portfolio test classes
- `AGENTS.md` — update Build Status and Key Architectural Decisions

## Files to Leave Alone

- Everything in `src/tassall/` except the four files listed above
- `configs/reference/TDM.ini`, `ADM.ini`, `ASSET-*.ini`
- All existing test files except the three listed above
