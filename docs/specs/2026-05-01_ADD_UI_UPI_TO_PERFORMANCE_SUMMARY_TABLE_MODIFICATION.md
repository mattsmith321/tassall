# Add Ulcer Index and UPI to the Hub-Tab Performance Summary Table

## Context

The previous implementation added UI and UPI to `RunSummaryRecord` and the CLI
`=== Run Summary ===` block. Those changes are complete and correct. The Metrics
tab in the Excel output already has both rows.

**This spec targets one remaining surface: the Performance Summary *table* that
appears at the top of every hub-spoke tab (the Strategy tab, Benchmark tab, and
any universe/asset tabs).** That table is distinct from the Metrics tab and is
built by `_build_summary_table()` in `excel.py`.

## Affected File

`src/tassall/presentation/excel/excel.py` — four locations, all within this
one file.

---

## Change 1 — `_SUMMARY_COLS` (line ~119)

This list defines the columns of the Performance Summary table, in order.
Append `"Ulcer Index"` and `"UPI"` after `"Market Correlation"`:

**Before:**
```python
_SUMMARY_COLS = [
    "Name", "Start Date", "End Date", "Initial Balance", "Final Balance",
    "CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown",
    "Sharpe", "Sortino", "Market Correlation",
]
```

**After:**
```python
_SUMMARY_COLS = [
    "Name", "Start Date", "End Date", "Initial Balance", "Final Balance",
    "CAGR", "Std Dev", "Best Year", "Worst Year", "Max Drawdown",
    "Sharpe", "Sortino", "Market Correlation", "Ulcer Index", "UPI",
]
```

---

## Change 2 — `_SUMMARY_RATIO_COLS` (line ~127)

This frozenset controls which columns receive `styles["ratio"]` numeric
formatting (2 decimal places, no percent sign). Add both new columns:

**Before:**
```python
_SUMMARY_RATIO_COLS = frozenset({"Sharpe", "Sortino"})
```

**After:**
```python
_SUMMARY_RATIO_COLS = frozenset({"Sharpe", "Sortino", "Ulcer Index", "UPI"})
```

Do NOT add them to `_SUMMARY_PCT_COLS`. UI and UPI are decimal ratios
(e.g. `0.08`, `1.23`), not percentages.

---

## Change 3 — `build_summary_row()` (line ~430)

This function builds the dict that maps column names to values for one row of
the Performance Summary table. Add the two new keys at the end, after
`"Market Correlation"`:

**Before:**
```python
    return {
        ...
        "Market Correlation": m.market_correlation,
    }
```

**After:**
```python
    return {
        ...
        "Market Correlation": m.market_correlation,
        "Ulcer Index":        m.ulcer_index,
        "UPI":                m.ulcer_performance_index,
    }
```

---

## Change 4 — No changes needed elsewhere in `excel.py`

`_build_summary_table()` drives cell rendering via `enumerate(_SUMMARY_COLS)`
and the format-set membership checks. Because `"Ulcer Index"` and `"UPI"` are
now in `_SUMMARY_RATIO_COLS`, they will automatically receive `styles["ratio"]`
formatting through the existing `elif col_name in _SUMMARY_RATIO_COLS` branch.
No changes to `_build_summary_table()` itself are required.

---

## Verification

Run the full test suite:
```powershell
python -m pytest tests/ -x -q
```

Then generate Excel output and open the file:
```powershell
python -m tassall TDM --generate-excel
```

Open the output `.xlsx` and confirm:
- The Performance Summary table on every hub-spoke tab has two new rightmost
  columns: `Ulcer Index` and `UPI`
- Both columns display as decimal numbers (e.g. `0.08`, `1.23`), not as
  percentages
- The Metrics tab is unchanged (it already had these rows)
