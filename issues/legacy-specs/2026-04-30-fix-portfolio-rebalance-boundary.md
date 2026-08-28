# PORTFOLIO_REBALANCE_BOUNDARY_BUGFIX.md

**Type:** Bugfix
**File:** `src/tassall/strategies/buy_and_hold.py`
**Prerequisite:** `2026-04-30-fix-portfolio-return-alignment.md` must already be applied.

---

## Problem

Monthly returns match PV to 10 digits of precision for the first 11 months of
annual rebalancing, then diverge at month 12 (December) and remain offset
through the following year:

| Period | PV | Tassall |
|---|---|---|
| 1998-11 | 0.0477439597 | 0.0477439597 ✅ |
| 1998-12 | 0.0405675422 | 0.0395689348 ❌ |
| 1999-01 | 0.0207265144 | 0.0210583436 ❌ |

---

## Root Cause

The current implementation uses `.last()` to detect rebalance dates:

```python
rebal_dates = set(
    index.to_series()
    .resample(model.rebalance_frequency)
    .last()    # ← December 31 for annual rebalancing
    .dropna()
    .values
)
rebal_dates.add(index[0])
```

For annual rebalancing this produces December 31 as the rebalance date.
With the append-before-update pattern, a rebalance date resets
`current_weights` to target *before* appending — so December uses target
weights and January uses drifted weights from December.

PV does the opposite: December uses drifted weights (11 months of drift
accumulated) and January resets to target. This means PV's rebalance
boundary is at the **start of the new year** (January), not the **end of
the old year** (December).

The `.first()` vs `.last()` choice interacts directly with the
append-before-update pattern:

- `.last()` → December is rebalance date → December gets target weights
- `.first()` → January is rebalance date → January gets target weights ✅

The previous timing bugfix changed `.first()` to `.last()` based on the
reasoning that PV rebalances at "period end." That reasoning was correct for
a prepend-then-update pattern but wrong for the append-before-update pattern
that the return alignment bugfix introduced. The two fixes must work together:
append-before-update + `.first()` = correct PV behavior.

---

## Fix

Change `.last()` back to `.first()` in the rebalance date detection:

```python
if model.rebalance_frequency.lower() == "none":
    rebal_dates = {index[0]}
else:
    rebal_dates = set(
        index.to_series()
        .resample(model.rebalance_frequency)
        .first()    # ← first trading date of each new rebalance period
        .dropna()
        .values
    )
    rebal_dates.add(index[0])  # always start at target weights
```

For annual rebalancing (`YE`) with monthly trading (`ME`), `.first()` on a
monthly series resampled to year produces **January 31** each year. With
append-before-update, January 31 resets to target before appending — so
January uses target weights. December uses 11 months of accumulated drift.
This matches PV exactly.

For monthly rebalancing (`ME`), every month-end date is both a `.first()` and
`.last()` of its rebalance period — the result is unchanged. Monthly still
matches.

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Monthly returns must match PV to full precision for annual rebalancing
tassall PORTFOLIO-PV --set rebalance_frequency=YE --dump-excel

# Expected first 24 months (PV reference):
# 1998-01: 0.0173100168  1998-02: 0.0564664929  1998-03: 0.0362488800
# 1998-04: 0.0077220194  1998-05: -0.0116864192 1998-06: 0.0214295350
# 1998-07: -0.0018410576 1998-08: -0.1121218800 1998-09: 0.0298799869
# 1998-10: 0.0706456474  1998-11: 0.0477439597  1998-12: 0.0405675422
# 1999-01: 0.0207265144  1999-02: -0.0257418384 1999-03: 0.0359653366
# 1999-04: 0.0355077444  1999-05: -0.0289504050 1999-06: 0.0405409550
# 1999-07: -0.0102995752 1999-08: -0.0016700646 1999-09: -0.0090857184
# 1999-10: 0.0438885137  1999-11: 0.0229840761  1999-12: 0.0590891594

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

## Hard Constraints

- **One line change only** — `.last()` → `.first()` in rebalance date detection
- **`rebal_dates.add(index[0])` guard stays** — ensures first period always
  starts at target weights regardless of start_date alignment
- **`BuyAndHoldAsset` is unchanged**
- **`SimulationLayer` is unchanged**
- **Monthly rebalancing must still match PV exactly**

## Files to Modify

- `src/tassall/strategies/buy_and_hold.py` — change `.last()` to `.first()`
  in rebalance date detection inside `_build_portfolio_allocation()`

## Files to Leave Alone

- Everything else
