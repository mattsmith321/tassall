# PORTFOLIO_RETURN_ALIGNMENT_BUGFIX.md

**Type:** Bugfix
**File:** `src/tassall/strategies/buy_and_hold.py`
**Prerequisite:** `2026-04-29-fix-portfolio-rebalance-timing.md` must already be applied.

---

## Problem

Portfolio monthly returns diverge from PV starting from month 1, even before
any drift has occurred. Example (annual rebalancing, 1998-2026):

| Month | PV Return | Tassall Return |
|---|---|---|
| 1998-01 | 0.017310 | 0.017383 |
| 1998-02 | 0.056466 | 0.057244 |
| ... | ... | ... |

Monthly rebalancing matches PV exactly. The bug affects all non-monthly
frequencies, beginning from the very first period.

---

## Root Cause

`_build_portfolio_allocation()` computes drifted weights by calling:

```python
period_prices  = prices.prices[tickers].resample(model.trading_frequency).last()
period_returns = period_prices.pct_change(1).reindex(index, method="ffill")
```

Then iterates over `period_returns` to compute drift. The `index` here is
`_build_trading_index(prices, model)` — the full price-derived trading index
including any pre-start-date data.

`SimulationLayer._compute_asset_returns()` also computes returns from the same
prices but aligns them to `live_weights.index` — the post-truncation index
starting at `model.start_date`.

The drift weights output by `_build_portfolio_allocation()` are computed using
`pct_change(1)` returns which compare period T to period T-1. When the weights
DataFrame is subsequently passed to `SimulationLayer`, the Simulation layer
computes its own independent `pct_change(1)` returns from prices and dots them
against the weights.

**The two `pct_change(1)` computations are on the same prices but the weights
themselves encode the prior period's drift state.** This double-application of
drift information is the bug. Specifically:

For monthly rebalancing: weights are always reset to target → no drift state
encoded → no double-application → correct.

For annual rebalancing: the drift weights for month 2 encode that month 1's
returns already moved the weights. `SimulationLayer` then applies month 2's
returns to those drifted weights. This is correct — **but** the drift weights
were computed using `period_prices.pct_change(1)` on the full index, while
`SimulationLayer._compute_asset_returns()` reindexes to `live_weights.index`
using `ffill`. If the trading index and the live_weights index don't align
exactly (e.g. there is a warmup period, or the first period's base price differs
slightly due to date alignment), the weights encode drift computed from slightly
different base prices than the simulation uses for the return calculation.

**Concrete example:** `_build_portfolio_allocation()` computes the January 1998
return as `price[Jan31] / price[Dec31 1997] - 1`. But `SimulationLayer` computes
the January 1998 return from `_compute_asset_returns` which uses `pct_change(1)`
on the `ME`-resampled price series — which may pick a different December 1997
reference price depending on whether December 1997 is in `live_weights.index`.

For **monthly rebalancing**, weights are always reset to target at the start of
each period, so the drift state is discarded and the two computations agree.
For **non-monthly rebalancing**, the drifted weights encode accumulated drift
computed from a slightly different price base than `SimulationLayer` uses.

---

## Fix: Don't Compute Drift in `_build_portfolio_allocation()`

The correct architecture is:

- `_build_portfolio_allocation()` sets target weights on rebalance dates and
  **leaves non-rebalance rows as NaN** (or a sentinel)
- `SimulationLayer` (or a wrapper) computes the actual drifted weights using
  the same price series it uses for return calculation — guaranteeing consistency

However, `SimulationLayer` is a shared layer that cannot have Portfolio-specific
logic added to it.

**The correct fix** is simpler: `_build_portfolio_allocation()` should produce
**target weights on every row** (same as the original broken implementation),
and the period return calculation must account for drift differently.

### The Real Issue: Period Return Formula

PV computes portfolio return for a non-rebalance period as:

```
period_return[t] = (sum(w[t-1][i] * price[t][i]) / sum(w[t-1][i] * price[t-1][i])) - 1
```

Where `w[t-1][i]` are the **drifted weights from the prior period end** — i.e.
the weights after drift has already occurred in period t-1.

Tassall's `SimulationLayer._compute_period_returns()` computes:

```
period_return[t] = sum(weight[t][i] * asset_return[t][i])
```

Where `weight[t][i]` is the weight *at period t* and `asset_return[t][i]` is
`price[t]/price[t-1] - 1`.

These are mathematically identical when weights are constant (monthly rebalancing).
For drifted weights, they diverge because the drifted weight at period t is
computed independently in `_build_portfolio_allocation()` using a different
price reference than `SimulationLayer` uses.

### The Correct Fix: Pre-compute All Period Returns in `BuyAndHoldPortfolio`

Since `SimulationLayer` cannot be modified, `BuyAndHoldPortfolio` must produce
weights that, when dotted against `SimulationLayer`'s independently-computed
asset returns, give the correct portfolio return.

For a rebalanced portfolio, this means the weights in `AllocationSeries.weights`
at period `t` must be the **beginning-of-period weights** — i.e. the weights
as they stand at the *start* of period t, after any rebalancing that occurred
at the end of period t-1.

The beginning-of-period weights for period t are the **drifted weights at the
end of period t-1** (for non-rebalance periods) or the **target weights**
(for rebalance periods).

The correct computation therefore requires that drift at period t-1 is computed
using the **same prices** that `SimulationLayer` will use for period t-1's
return — i.e. `price[t-1]/price[t-2] - 1` from the `ME`-resampled prices.

The way to guarantee this is to compute drift using the **exact same
`pct_change(1)` on the `ME`-resampled price series** that `SimulationLayer`
uses, and then use those returns to update weights — but shifted by one period
so that `weights[t]` reflects drift through period t-1.

### Implementation

```python
def _build_portfolio_allocation(
    tickers: list[str],
    weights_frac: list[float],
    index: pd.DatetimeIndex,
    model: Model,
    prices: PriceData,
) -> AllocationSeries:
    # Compute period returns using EXACTLY the same method as SimulationLayer:
    # resample daily prices to trading_frequency, then pct_change(1).
    # This guarantees weight drift is computed from the same price base.
    period_prices  = prices.prices[tickers].resample(model.trading_frequency).last()
    asset_returns  = period_prices.pct_change(1).reindex(index, method="ffill")

    # Determine rebalance dates (period-end convention — matches PV)
    if model.rebalance_frequency.lower() == "none":
        rebal_dates = {index[0]}
    else:
        rebal_dates = set(
            index.to_series()
            .resample(model.rebalance_frequency)
            .last()
            .dropna()
            .values
        )
        rebal_dates.add(index[0])  # always start at target weights

    # Build weights row by row.
    # weights[t] = the weights GOING INTO period t (beginning-of-period).
    # - On a rebalance date: reset to target BEFORE this period's return applies.
    # - Otherwise: drift from weights[t-1] using period t-1's return.
    #
    # Note: weights[t] is dotted against asset_return[t] by SimulationLayer.
    # asset_return[t] = price[t] / price[t-1] - 1.
    # So weights[t] must reflect the state BEFORE period t's return is applied,
    # i.e. the drifted weights at the END of period t-1.
    #
    # Drift update: w[t] = normalize(w[t-1] * (1 + return[t-1]))
    # where return[t-1] is the return ALREADY APPLIED in period t-1.

    weights_rows    = []
    current_weights = weights_frac.copy()   # initial target weights

    for i, (date, ret_row) in enumerate(asset_returns.iterrows()):
        if date in rebal_dates:
            # Rebalance: reset to target (beginning-of-period weights = target)
            current_weights = weights_frac.copy()
        # else: current_weights already reflects drift through prior period

        weights_rows.append(current_weights.copy())

        # Update weights for NEXT period using this period's return
        if not ret_row.isna().any():
            grown = [w * (1 + ret_row[t]) for w, t in zip(current_weights, tickers)]
            total = sum(grown)
            if total > 0:
                current_weights = [g / total for g in grown]
        # If ret_row has NaN: hold current weights unchanged for next period

    weights = pd.DataFrame(weights_rows, index=index, columns=tickers)

    possession    = pd.Series("offensive", index=index, dtype=object)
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

**Key change from the prior implementation:**

The prior implementation updated `current_weights` *before* appending to
`weights_rows` on non-rebalance periods. This meant `weights[t]` reflected
drift through period t (end-of-period weights) rather than drift through
period t-1 (beginning-of-period weights). `SimulationLayer` then applied
period t's returns again on top of already-drifted weights — double-counting
the drift.

The corrected implementation appends `current_weights` *before* applying drift,
then updates `current_weights` at the end of each iteration. This means
`weights[t]` = state at beginning of period t = end of period t-1.

For rebalance periods, the reset happens at the beginning of the period
(before appending), which matches PV's "rebalance at period start" convention
for the weights themselves (even though rebalance dates are detected at period
end boundaries).

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Monthly returns must match PV for annual rebalancing
# Run with --dump-excel to export period returns, then compare first 12 months
# against PV monthly returns for PORTFOLIO-PV with rebalance_frequency=YE:
#
# Expected (PV values):
# 1998-01: 0.017310
# 1998-02: 0.056466
# 1998-03: 0.036249
# 1998-04: 0.007722
# 1998-05: -0.011686
# 1998-06: 0.021430
# 1998-07: -0.001841
# 1998-08: -0.112122
# 1998-09: 0.029880
# 1998-10: 0.070646
# 1998-11: 0.047744
# 1998-12: 0.040568

tassall PORTFOLIO-PV --set rebalance_frequency=YE --dump-excel
# Check period returns in Excel output — must match PV within 0.0001

# 3. Final balance verification across all frequencies
tassall PORTFOLIO-PV
# Expected: ~$71,651

tassall PORTFOLIO-PV --set rebalance_frequency=QE
# Expected: ~$73,245

tassall PORTFOLIO-PV --set rebalance_frequency=6ME
# Expected: ~$72,428

tassall PORTFOLIO-PV --set rebalance_frequency=YE
# Expected: ~$74,091

tassall PORTFOLIO-PV --set rebalance_frequency=none
# Expected: ~$75,425
```

---

## Update Existing Tests

The `test_annual_rebalance_differs_from_monthly` test checks that mid-year
weights drift above 0.5. With the corrected implementation, `weights[t]` is
now beginning-of-period weights. The mid-year weight at `iloc[6]` (July) will
reflect drift accumulated through June — still above 0.5 for a fast-growing
asset A. The assertion remains valid.

The `test_no_rebalance_weights_drift_monotonically` test checks that A's weight
grows over time with no rebalancing. This remains valid.

---

## Hard Constraints

- **`SimulationLayer` is unchanged** — the fix is entirely in `buy_and_hold.py`
- **`BuyAndHoldAsset` is unchanged**
- **Weights must still sum to 1.0 every row** — renormalization after drift is required
- **Monthly rebalancing must still match PV exactly** — verify before declaring done
- **No shift(1)** — the beginning-of-period vs end-of-period weight distinction
  is handled by the append-before-update pattern, not by shifting the weights DataFrame

## Files to Modify

- `src/tassall/strategies/buy_and_hold.py` — replace `_build_portfolio_allocation()`
  with the corrected append-before-update implementation

## Files to Leave Alone

- `src/tassall/simulation/simulation.py`
- `src/tassall/contracts.py`
- All test files (existing tests remain valid — verify they still pass)
