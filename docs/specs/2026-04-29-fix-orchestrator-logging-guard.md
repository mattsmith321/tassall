# ORCHESTRATOR_LOGGING_GUARD_BUGFIX.md

**Type:** Bugfix
**File:** `src/tassall/orchestrator.py`

## Problem

Running an ASSET strategy crashes with:

    KeyError: 'next_asset_1'

The logging block in `run_batch()` reads `off_df['next_asset_1']` and
`def_df['next_asset_1']` after checking for `'next_possession'` in the possession
DataFrame — but the guard does not cover those two lines. The offensive and defensive
DataFrames are empty for B&H strategies and have no `next_asset_1` column.

## Fix

Locate the logging guard block in `run_batch()` that reads from `signals` and
`decisions`. The guard condition must cover ALL of the following lines, not just
the possession print:

- `off_df['next_asset_1']`
- `def_df['next_asset_1']`
- `decisions.decisions["overridden"]`

Ensure the entire block — from the first `signals.by_universe["possession"]`
read through the decisions override count line — is inside the guard, with a
simple else branch printing N/A for B&H strategies.

The correct structure is:

```python
if "next_asset_1" in signals.by_universe.get("offensive", pd.DataFrame()).columns:
    poss_df = signals.by_universe["possession"]
    off_df  = signals.by_universe["offensive"]
    def_df  = signals.by_universe["defensive"]
    print(f"[{label}] Signals [possession]: "
          f"offensive={(poss_df['next_possession'] == 'offensive').sum()}, "
          f"defensive={(poss_df['next_possession'] == 'defensive').sum()} periods")
    print(f"[{label}] Signals [offensive]:  "
          f"{off_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")
    print(f"[{label}] Signals [defensive]:  "
          f"{def_df['next_asset_1'].dropna().nunique()} unique asset(s) selected")
    n_overrides = decisions.decisions["overridden"].eq(True).sum()
    print(f"[{label}] Decisions:    "
          f"best_asset={decisions.decisions['final_reason'].eq('best_asset').sum()}, "
          f"overrides={n_overrides} periods")
else:
    print(f"[{label}] Signals:   N/A (buy-and-hold strategy)")
    print(f"[{label}] Decisions: N/A (buy-and-hold strategy)")
```

## Verification

```powershell
python -m tassall.cli run ASSET
```

Expected: runs without error, prints `Signals: N/A` and `Decisions: N/A` lines,
produces a valid summary record with CAGR populated.

```powershell
python -m pytest tests/ -v
```

All tests must still pass.