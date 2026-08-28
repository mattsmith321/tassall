# PORTFOLIO_REBALANCE_TIMING_BUGFIX.md

**Type:** Bugfix
**File:** `src/tassall/strategies/buy_and_hold.py`
**Prerequisite:** `2026-04-29-fix-portfolio-rebalance-frequency.md` must already be applied.

---

## Problem

Portfolio backtest results match PV exactly for monthly rebalancing but diverge
for all lower frequencies:

| Frequency | PV Final | Tassall Final |
|---|---|---|
| Monthly (ME) | $71,651 | $71,651 ✅ |
| Quarterly (QE) | $73,245 | $79,937 ❌ |
| Semi-annually (6ME) | $72,428 | $81,901 ❌ |
| Annually (YE) | $74,091 | $85,031 ❌ |
| None | $75,425 | $87,635 ❌ |

Tassall is consistently higher than PV for all non-monthly frequencies.
The divergence grows as rebalance frequency decreases.

Monthly matches exactly, which confirms the drift calculation is correct.
The bug is in **when rebalances are triggered**, not in the drift math.

---

## Root Cause: Rebalance Timing Convention Mismatch

The current implementation uses `.first()` to find rebalance dates:

```python
rebal_dates = set(
    index.to_series()
    .resample(model.rebalance_frequency)
    .first()
    .dropna()
    .values
)
```

For `rebalance_frequency = "YE"` with a monthly trading index, `.first()`
returns the **first month-end of each year** (January 31). This means:

- Tassall rebalances on: Jan 31, Feb 28 (of next year)... → resets at start of year
- PV rebalances on: Dec 31 → resets at **end** of year

The difference: Tassall holds winners for ~11 more months before resetting than
PV does. This allows winning assets to run longer before rebalancing back to
target, producing higher final balances.

The correct convention — confirmed by the monthly match — is that rebalancing
happens at **period end**, not period start. For annual rebalancing, that means
the last month-end of each calendar year (December 31). For quarterly, the last
month-end of each quarter (March, June, September, December).

---

## Fix: Use `.last()` Instead of `.first()`

```python
# WRONG — rebalances at start of each rebalance period
rebal_dates = set(
    index.to_series()
    .resample(model.rebalance_frequency)
    .first()
    .dropna()
    .values
)

# CORRECT — rebalances at end of each rebalance period (matches PV)
rebal_dates = set(
    index.to_series()
    .resample(model.rebalance_frequency)
    .last()
    .dropna()
    .values
)
```

This produces:
- `YE` → December month-end each year ✅
- `QE` → March, June, September, December month-ends ✅
- `6ME` → June, December month-ends ✅
- `ME` → every month-end (unchanged — still matches) ✅

The first period must always start at target weights regardless. The current
implementation handles this correctly because `index[0]` will always be in
`rebal_dates` when using `.last()` on the first rebalance period — January is
the last (and only) month-end in the first partial period when `start_date` is
January 1.

**However:** if `start_date` falls mid-period (e.g. start_date = February 1
with annual rebalancing), `index[0]` (February 28) may not be in `rebal_dates`
(which would contain December 31 only). To guarantee the first period always
starts at target weights, add `index[0]` unconditionally:

```python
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
    rebal_dates.add(index[0])   # always start at target weights
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Verify all frequencies match PV
# Config: PORTFOLIO-PV (VFINX/VGTSX/VBMFX 50/30/20, 1998-01-01 to 2026-03-31)

tassall PORTFOLIO-PV
# Expected final balance: ~$71,651 (ME — already matched)

tassall PORTFOLIO-PV --set rebalance_frequency=QE
# Expected final balance: ~$73,245

tassall PORTFOLIO-PV --set rebalance_frequency=6ME
# Expected final balance: ~$72,428

tassall PORTFOLIO-PV --set rebalance_frequency=YE
# Expected final balance: ~$74,091

tassall PORTFOLIO-PV --set rebalance_frequency=none
# Expected final balance: ~$75,425
```

All five must match PV within rounding tolerance (~$10).

---

## Update Existing Tests

The drift tests added by `2026-04-29-fix-portfolio-rebalance-frequency.md` assert
directional behavior (annual drift > monthly drift). These assertions remain
valid after this fix since the direction of drift is unchanged — only the
timing of the rebalance point shifts. No test logic changes are needed,
but verify all Portfolio tests still pass after the fix.

The `test_annual_rebalance_differs_from_monthly` test asserts that mid-year
weights drift above 0.5 for annual rebalancing. With `.last()`, the rebalance
happens at December year-end rather than January — mid-year weights (iloc[6])
will still have drifted away from 0.5. The assertion remains valid.

---

## Hard Constraints

- **Only `_build_portfolio_allocation()` changes** — one-line fix to `.first()`
  → `.last()` plus the `index[0]` guard
- **`BuyAndHoldAsset` is unchanged**
- **`SimulationLayer` is unchanged**
- **Monthly rebalancing must still match exactly** — verify before and after

## Files to Modify

- `src/tassall/strategies/buy_and_hold.py` — change `.first()` to `.last()`
  in rebalance date calculation; add `rebal_dates.add(index[0])` guard

## Files to Leave Alone

- Everything else
