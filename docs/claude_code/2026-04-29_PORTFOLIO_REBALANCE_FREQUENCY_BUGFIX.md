# PORTFOLIO_REBALANCE_FREQUENCY_BUGFIX.md

**Type:** Bugfix
**File:** `src/tassall/strategies/buy_and_hold.py`

## Problem

Changing `rebalance_frequency` in a `PORTFOLIO` model INI has no effect on
backtest results. A portfolio configured with `rebalance_frequency = YE`
produces identical output to one configured with `rebalance_frequency = ME`.

## Root Cause

`_build_portfolio_allocation()` builds `rebal_index` by resampling a dummy
Series constructed from `index` (the `trading_frequency` index):

```python
rebal_index = (
    pd.Series(index=index, dtype=float)
    .resample(model.rebalance_frequency)
    .last()
    .index
)
```

The problem is that `index` is already at `trading_frequency` granularity
(e.g. monthly month-end dates). Resampling a monthly series to `"YE"` takes
the last month-end date of each year — which is a valid annual date — but
the subsequent `target_weights.reindex(index, method="ffill")` step fills
those annual weights forward onto every monthly date in `index`. So every
monthly row gets the target weights regardless of rebalance frequency.

This means every period is simulated as if a rebalance just occurred —
the portfolio never drifts between rebalances, and changing
`rebalance_frequency` has no effect on the output.

## What "Rebalancing" Means in a Period-Return Simulation

`SimulationLayer` computes:
```
period_return[t] = sum(weight[t][ticker] * asset_return[t][ticker])
```

It uses whatever weights are in row `t` of `AllocationSeries.weights`.
It does **not** model intra-period price drift — it treats each period
independently.

To simulate a portfolio that rebalances annually:
- On rebalance dates: weights = target (e.g. 50/30/20)
- Between rebalance dates: weights drift as assets grow at different rates

To model weight drift correctly, `_build_portfolio_allocation()` must
**compute drifted weights** for periods between rebalances rather than
forward-filling the target weights.

## Correct Algorithm

For each period `t` in the `trading_frequency` index:

1. If `t` is a rebalance date (falls on or after a `rebalance_frequency`
   boundary): reset weights to target.
2. If `t` is between rebalances: compute drifted weights from the prior
   period's weights and each asset's return during period `t`.

```
drifted_weight[t][ticker] = (weight[t-1][ticker] * (1 + return[t][ticker]))
                             / sum(weight[t-1][j] * (1 + return[t][j]) for j in tickers)
```

This requires access to asset returns, which means `_build_portfolio_allocation()`
needs `prices: PriceData` as an additional parameter.

## Fix

### Signature change for `_build_portfolio_allocation()`

```python
def _build_portfolio_allocation(
    tickers: list[str],
    weights_frac: list[float],
    index: pd.DatetimeIndex,
    model: Model,
    prices: PriceData,          # NEW — needed to compute drift
) -> AllocationSeries:
```

Update the call site in `BuyAndHoldPortfolio.run()` to pass `prices`.

### Determine rebalance dates

```python
# Build the set of rebalance-boundary dates at rebalance_frequency.
# These are the dates ON WHICH the portfolio is reset to target weights.
# Use the trading_frequency index as the base — a rebalance occurs on
# the first trading_frequency date that falls within each rebalance period.
rebal_dates = set(
    index.to_series()
    .resample(model.rebalance_frequency)
    .first()   # first trading date of each rebalance period
    .dropna()
    .values
)
```

Using `.first()` rather than `.last()` means the rebalance happens at the
START of each new rebalance period — the first monthly date of each quarter,
year, etc. This matches PV's convention: rebalance at the beginning of the
new period, not the end of the old one.

### Compute period asset returns at trading_frequency

```python
period_prices = prices.prices[tickers].resample(model.trading_frequency).last()
period_returns = period_prices.pct_change(1).reindex(index, method="ffill")
```

### Build weights row-by-row

```python
weights_rows = []
current_weights = weights_frac.copy()   # start at target

for date, ret_row in period_returns.iterrows():
    if date in rebal_dates:
        # Rebalance: reset to target
        current_weights = weights_frac.copy()
    else:
        # Drift: update weights based on asset returns this period
        if ret_row.isna().any():
            # If returns unavailable, hold current weights
            pass
        else:
            grown = [w * (1 + ret_row[t]) for w, t in zip(current_weights, tickers)]
            total = sum(grown)
            current_weights = [g / total for g in grown] if total > 0 else current_weights

    weights_rows.append(current_weights.copy())

weights = pd.DataFrame(weights_rows, index=index, columns=tickers)
```

### Special case: `rebalance_frequency == "none"`

When `model.rebalance_frequency == "none"`, all dates are non-rebalance dates
after the first period. Start at target weights and drift for the entire backtest:

```python
if model.rebalance_frequency.lower() == "none":
    rebal_dates = {index[0]}   # only the first period is a "rebalance"
else:
    rebal_dates = set(
        index.to_series()
        .resample(model.rebalance_frequency)
        .first()
        .dropna()
        .values
    )
```

### Full replacement for `_build_portfolio_allocation()`

```python
def _build_portfolio_allocation(
    tickers: list[str],
    weights_frac: list[float],
    index: pd.DatetimeIndex,
    model: Model,
    prices: PriceData,
) -> AllocationSeries:
    """
    Build an AllocationSeries for a B&H portfolio with periodic rebalancing.

    On rebalance dates (first trading date of each rebalance_frequency period),
    weights are reset to target. Between rebalances, weights drift as assets
    grow at different rates.

    When rebalance_frequency == "none", weights drift from the initial target
    for the entire backtest without ever resetting.

    No shift(1) — B&H has no look-ahead bias concern.

    Parameters
    ----------
    tickers : list[str]
        Ordered ticker strings matching weights_frac.
    weights_frac : list[float]
        Target weight fractions (sum to 1.0).
    index : pd.DatetimeIndex
        Trading frequency index for the full backtest period.
    model : Model
        Hydrated model config. Uses rebalance_frequency and trading_frequency.
    prices : PriceData
        Raw price data. Used to compute per-period asset returns for drift.
    """
    # Determine rebalance dates
    if model.rebalance_frequency.lower() == "none":
        rebal_dates = {index[0]}
    else:
        rebal_dates = set(
            index.to_series()
            .resample(model.rebalance_frequency)
            .first()
            .dropna()
            .values
        )

    # Compute period asset returns at trading_frequency
    period_prices  = prices.prices[tickers].resample(model.trading_frequency).last()
    period_returns = period_prices.pct_change(1).reindex(index, method="ffill")

    # Build weights row-by-row
    weights_rows    = []
    current_weights = weights_frac.copy()

    for date, ret_row in period_returns.iterrows():
        if date in rebal_dates:
            current_weights = weights_frac.copy()
        else:
            if not ret_row.isna().any():
                grown = [w * (1 + ret_row[t]) for w, t in zip(current_weights, tickers)]
                total = sum(grown)
                if total > 0:
                    current_weights = [g / total for g in grown]
        weights_rows.append(current_weights.copy())

    weights = pd.DataFrame(weights_rows, index=index, columns=tickers)

    # possession is always "offensive" for B&H portfolio
    possession = pd.Series("offensive", index=index, dtype=object)

    # chosen_assets: all tickers held simultaneously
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

---

## Tests to Add — `tests/strategies/test_buy_and_hold.py`

Add to `TestPortfolioBehavior`:

```python
def test_annual_rebalance_differs_from_monthly(self):
    """Annual rebalance produces different weights mid-year than monthly."""
    # Use asymmetric prices so assets drift meaningfully
    n = 730  # ~2 years daily
    daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
    # Asset A grows fast, B slow — weights drift significantly over a year
    prices_a = [100.0 * (1.002 ** i) for i in range(n)]  # ~60% annual
    prices_b = [100.0 * (1.0003 ** i) for i in range(n)] # ~11% annual
    prices_df = pd.DataFrame(
        {"A": prices_a, "B": prices_b, "CASH": [100.0] * n},
        index=daily_index,
    )
    prices = PriceData(
        prices=prices_df,
        returns=prices_df.pct_change(1),
        availability=pd.DataFrame(True, index=daily_index, columns=["A","B","CASH"]),
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=["A", "B", "CASH"],
        source_frequencies={"A": "D", "B": "D", "CASH": "D"},
    )

    model_monthly = _make_portfolio_model(
        tickers=["A", "B"], weights=[50, 50],
        trading_frequency="ME", rebalance_frequency="ME",
        start_date=date(2003, 1, 1), end_date=date(2004, 12, 31),
    )
    model_annual = _make_portfolio_model(
        tickers=["A", "B"], weights=[50, 50],
        trading_frequency="ME", rebalance_frequency="YE",
        start_date=date(2003, 1, 1), end_date=date(2004, 12, 31),
    )

    strat = _make_portfolio_strategy()
    result_monthly = strat.run(prices=prices, model=model_monthly)
    result_annual  = strat.run(prices=prices, model=model_annual)

    # Monthly rebalance: weights always at 0.5/0.5
    assert np.allclose(result_monthly.allocations.weights["A"].values, 0.5)

    # Annual rebalance: mid-year weights should drift away from 0.5
    # (asset A grows faster than B, so A weight drifts above 0.5 mid-year)
    mid_year_weights_a = result_annual.allocations.weights["A"].iloc[6]
    assert mid_year_weights_a > 0.5, (
        f"Expected A weight > 0.5 mid-year with annual rebalance, "
        f"got {mid_year_weights_a:.4f}"
    )

def test_no_rebalance_weights_drift_monotonically(self):
    """With rebalance_frequency='none', weights drift throughout."""
    n = 730
    daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
    prices_a = [100.0 * (1.001 ** i) for i in range(n)]
    prices_b = [100.0] * n   # B flat, A grows
    prices_df = pd.DataFrame(
        {"A": prices_a, "B": prices_b, "CASH": [100.0] * n},
        index=daily_index,
    )
    prices = PriceData(
        prices=prices_df,
        returns=prices_df.pct_change(1),
        availability=pd.DataFrame(True, index=daily_index, columns=["A","B","CASH"]),
        date_range=(daily_index[0].date(), daily_index[-1].date()),
        tickers=["A", "B", "CASH"],
        source_frequencies={"A": "D", "B": "D", "CASH": "D"},
    )
    model = _make_portfolio_model(
        tickers=["A", "B"], weights=[50, 50],
        trading_frequency="ME", rebalance_frequency="none",
        start_date=date(2003, 1, 1), end_date=date(2004, 12, 31),
    )
    result = _make_portfolio_strategy().run(prices=prices, model=model)

    # A weight should increase monotonically since A grows and B is flat
    weights_a = result.allocations.weights["A"].values
    assert weights_a[-1] > weights_a[0], (
        f"Expected A weight to grow with no rebalancing, "
        f"got start={weights_a[0]:.4f}, end={weights_a[-1]:.4f}"
    )

def test_weights_sum_to_one_all_periods(self):
    """Weights must sum to 1.0 for every period regardless of rebalance frequency."""
    for rebal_freq in ["ME", "QE", "YE", "none"]:
        model = _make_portfolio_model(
            tickers=["A", "B"], weights=[60, 40],
            trading_frequency="ME", rebalance_frequency=rebal_freq,
            start_date=date(2003, 1, 1), end_date=date(2005, 12, 31),
        )
        n = 1100
        daily_index = pd.date_range(start="2003-01-01", periods=n, freq="D")
        prices_df = pd.DataFrame(
            {"A": [100.0 * (1.001**i) for i in range(n)],
             "B": [100.0 * (1.0005**i) for i in range(n)],
             "CASH": [100.0] * n},
            index=daily_index,
        )
        prices = PriceData(
            prices=prices_df,
            returns=prices_df.pct_change(1),
            availability=pd.DataFrame(True, index=daily_index,
                                      columns=["A","B","CASH"]),
            date_range=(daily_index[0].date(), daily_index[-1].date()),
            tickers=["A","B","CASH"],
            source_frequencies={"A":"D","B":"D","CASH":"D"},
        )
        result = _make_portfolio_strategy().run(prices=prices, model=model)
        row_sums = result.allocations.weights.sum(axis=1)
        assert np.allclose(row_sums.values, 1.0, atol=1e-10), (
            f"Weights don't sum to 1.0 for rebalance_frequency={rebal_freq!r}"
        )
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Annual vs monthly rebalance produces different CAGR
# (annual rebalance of a drifting portfolio has different return than monthly)
tassall PORTFOLIO-PV --set rebalance_frequency=ME
# Note the CAGR

tassall PORTFOLIO-PV --set rebalance_frequency=YE
# CAGR should differ — annual rebalance of VTSMX/VGTSX/VBMFX drifts
# meaningfully over a year given different return profiles

# 3. No rebalancing
tassall PORTFOLIO-PV --set rebalance_frequency=none
# Should differ from both ME and YE
```

---

## Hard Constraints

- **`SimulationLayer` is unchanged** — the fix is entirely in `buy_and_hold.py`
- **`BuyAndHoldAsset` is unchanged** — it has no rebalancing concept
- **`AllocationSeries.weights` must still sum to 1.0 every row** — the drift
  calculation must renormalize after each period
- **No shift(1)** — B&H has no look-ahead bias concern; this is not changed
- **`rebalance_frequency = "none"` must be handled** without crashing Pandas
  resample (Pandas has no `"none"` alias — detect it with a string check before
  calling resample)

## Files to Modify

- `src/tassall/strategies/buy_and_hold.py` — replace `_build_portfolio_allocation()`
  with the drift-aware implementation; update call site in `BuyAndHoldPortfolio.run()`
  to pass `prices`
- `tests/strategies/test_buy_and_hold.py` — add drift/rebalance tests to
  `TestPortfolioBehavior`

## Files to Leave Alone

- `src/tassall/simulation/simulation.py`
- `src/tassall/contracts.py`
- All other files
