# Kickoff: Backfill Chain — Phase 4b
## Excel Ticker Column

---

## Objective

Add a `Ticker` column to the Monthly Returns table on all hub tabs (Model,
Offensive, Defensive, and individual asset tabs). This makes backfill splice
transitions visible directly in the Excel output without needing the debug file.

---

## Prerequisite

Phase 4a must be complete. `result.price_data.source_tickers` must be populated
for models with backfill chains before this phase will show anything useful.
The `None` guard means the column is silently omitted for models with no
backfill chains — zero regression for existing models.

---

## Behaviour by Tab

### Model, Offensive, Defensive tabs
`col_key` is `COL_KEY_MODEL`, `COL_KEY_OFFENSIVE`, or `COL_KEY_DEFENSIVE`.
These are universe-level views — multiple assets are held over the backtest.
The Ticker column shows the **canonical ticker** of whatever asset was held
that period — taken from `allocations.chosen_assets["final_asset_1"]`.
It never shows the backfill source ticker (e.g. always `SPY`, never `VFINX`).
This is intentional: the universe tabs report which asset was chosen, not
which underlying data source contributed that month's price.

### Asset tabs
`col_key` is a bare ticker string (e.g. `"SPY"`).
The Ticker column shows the **actual source ticker** per row from
`result.price_data.source_tickers[col_key]`, reindexed to the monthly period
index. For SPY backfilled by VFINX, rows before 1993-01-29 show `"VFINX"` and
rows from 1993-01-29 onward show `"SPY"`.

### When `source_tickers` is None
`result.price_data.source_tickers` is `None` for models with no backfill chains.
In this case the Ticker column is **omitted entirely** on all tabs. Layout,
column widths, CF offsets, and chart column references all remain unchanged.
This is the backward-compatible path — all existing models without backfill
produce identical output to before this change.

---

## Column Layout Change

Current monthly table layout (0-based column indices):
```
0: Date
1: Return              ← CF sign + winner highlight
2: Cumulative Return   ← CF sign
3: Compound Return     ← CF sign
4: Balance
5: Drawdown            ← CF sign
```

New layout when Ticker column is present:
```
0: Date
1: Ticker              ← new, string column, no CF
2: Return              ← CF sign + winner highlight  (shifted from 1)
3: Cumulative Return   ← CF sign                     (shifted from 2)
4: Compound Return     ← CF sign                     (shifted from 3)
5: Balance                                            (shifted from 4)
6: Drawdown            ← CF sign                     (shifted from 5)
```

**Everything that references a column index in the monthly table must be
updated when Ticker is present.** This includes:
- `_MONTHLY_COLS` list (or the write logic — see below)
- `_MONTHLY_TABLE_COLS` constant (6 → 7)
- `_CHART_START_COL` constant (7 → 8)
- The sign CF loop column indices `(1, 2, 3, 5)` → `(2, 3, 4, 6)`
- The winner highlight range `"B{r}:B{r}"` → `"C{r}:C{r}"`
- The chart `dcol` values for all 4 charts (shifted +1)
- `_write_hub_charts` `chart_defs` column references (shifted +1)

---

## Implementation Plan

### 1. `build_monthly_hub_table()` — add `ticker_series` parameter

```python
def build_monthly_hub_table(
    col_key: str,
    result: BacktestResult,
    ticker_series: pd.Series | None = None,
) -> pd.DataFrame | None:
```

`ticker_series` is a date-indexed Series of ticker strings for the Ticker
column. When non-None, insert it as the first data column (after Date in the
index).

The returned DataFrame gains a `"Ticker"` column as the first column when
`ticker_series` is not None:

```python
idx = period_ret.index

data = {}
if ticker_series is not None:
    data["Ticker"] = ticker_series.reindex(idx).values

data["Return"]            = period_ret.values
data["Cumulative Return"] = cum_ret.values
data["Compound Return"]   = compound_ret.values
data["Balance"]           = port_val.reindex(idx).values
data["Drawdown"]          = drawdown.reindex(idx).values

return pd.DataFrame(data, index=idx)
```

### 2. `_resolve_ticker_series()` — new helper function

A small pure function that encapsulates the two-path logic for deriving the
Ticker series from `result`, given a `col_key`. Keeps `write_hub_sheet` clean.

```python
def _resolve_ticker_series(
    col_key: str,
    result: BacktestResult,
) -> pd.Series | None:
    """
    Derive the Ticker column series for the Monthly Returns table.

    Returns None if source_tickers is not available (no backfill chains).

    For Model/Offensive/Defensive tabs (col_key is a universe key):
        Returns the canonical held asset per period from allocations —
        always the configured ticker name, never the backfill source.

    For asset tabs (col_key is a bare ticker string):
        Returns the actual source ticker per row from source_tickers,
        revealing the backfill splice transition (e.g. VFINX → SPY).
    """
    source_tickers = (
        result.price_data.source_tickers
        if result.price_data is not None
        else None
    )

    universe_keys = {COL_KEY_MODEL, COL_KEY_OFFENSIVE, COL_KEY_DEFENSIVE}

    if col_key in universe_keys:
        # Universe tab: canonical held asset from allocations.
        # Only include if source_tickers is non-None (backfill is active somewhere).
        if source_tickers is None:
            return None
        chosen = result.allocations.chosen_assets
        if "final_asset_1" not in chosen.columns:
            return None
        return chosen["final_asset_1"]

    else:
        # Asset tab: actual source ticker from provenance matrix.
        if source_tickers is None:
            return None
        if col_key not in source_tickers.columns:
            return None
        return source_tickers[col_key]
```

### 3. `_write_monthly_section()` — conditional column shifting

`_write_monthly_section` receives `monthly_df` which may or may not have a
`"Ticker"` column as its first column. The presence of `"Ticker"` in
`monthly_df.columns` drives all conditional logic — no new parameter needed.

```python
has_ticker = "Ticker" in monthly_df.columns
ticker_shift = 1 if has_ticker else 0

# Column indices (0-based, after Date col 0):
col_ticker     = 1                        # only if has_ticker
col_return     = 1 + ticker_shift         # 1 or 2
col_cum_ret    = 2 + ticker_shift         # 2 or 3
col_comp_ret   = 3 + ticker_shift         # 3 or 4
col_balance    = 4 + ticker_shift         # 4 or 5
col_drawdown   = 5 + ticker_shift         # 5 or 6
```

Build the column header list dynamically:
```python
col_headers = (
    ["Date", "Ticker"] + ["Return", "Cumulative Return", "Compound Return",
                           "Balance", "Drawdown"]
    if has_ticker else _MONTHLY_COLS
)
```

Write the Ticker cell when present:
```python
if has_ticker:
    ticker_val = row.get("Ticker", "")
    ws.write_string(excel_row, col_ticker,
                    ticker_val if isinstance(ticker_val, str) else "",
                    styles["default"])
```

Update the named table column count:
```python
_add_table(ws, hdr_row, 0, last_data_row, len(col_headers) - 1, col_headers)
```

Update sign CF loop:
```python
for col_idx in (col_return, col_cum_ret, col_comp_ret, col_drawdown):
    col_range = f"{_xl_col(col_idx)}{hdr_row + 2}:{_xl_col(col_idx)}{last_data_row + 1}"
    _apply_sign_cf(ws, col_range, styles)
```

Update winner highlight range:
```python
return_col_letter = _xl_col(col_return)   # "B" or "C"
return_range = f"{return_col_letter}{hdr_row + 2}:{return_col_letter}{last_data_row + 1}"
```

### 4. `_write_hub_charts()` — conditional column shifting

`_write_hub_charts` currently uses hardcoded `chart_defs` with column indices
`(2, 3, 4, 5)` for (Cumulative Return, Compound Return, Balance, Drawdown).
Add a `ticker_shift: int` parameter (0 or 1):

```python
def _write_hub_charts(wb, ws, sheet_name, col_key, bm_ticker,
                      monthly_hdr_row, n_periods,
                      has_bm_tab, styles,
                      ticker_shift: int = 0) -> None:
```

Apply the shift in `chart_defs`:
```python
chart_defs = [
    (2 + ticker_shift, "Cumulative Return", "0%",     "Cumulative Return"),
    (3 + ticker_shift, "Compound Return",   "0%",     "Compound Return"),
    (4 + ticker_shift, "Balance",           "$#,##0", "Portfolio Value ($)"),
    (5 + ticker_shift, "Drawdown",          "0%",     "Drawdown"),
]
```

And update `_CHART_START_COL` usage:
```python
chart_start_col = _CHART_START_COL + ticker_shift   # 7 or 8
ws.insert_chart(chart_row, chart_start_col, chart)
```

### 5. `write_hub_sheet()` — wire it all together

Add the two calls and pass `ticker_shift` to charts:

```python
# Resolve ticker series for this tab
ticker_series = _resolve_ticker_series(col_key, result)
ticker_shift  = 1 if ticker_series is not None else 0

# Build monthly table (pass ticker_series)
monthly_df = build_monthly_hub_table(col_key, result, ticker_series=ticker_series)

# ... existing n_periods / winner formula logic unchanged ...

n_periods = _write_monthly_section(ws, monthly_df, monthly_start, styles,
                                    winner_cf_formula=winner_formula)

# Pass ticker_shift to charts
if n_periods > 0:
    _write_hub_charts(wb, ws, sheet_name, col_key, bm_ticker,
                      monthly_hdr_row, n_periods, has_bm_series, styles,
                      ticker_shift=ticker_shift)
```

Update column width block to handle the shifted layout:
```python
ws.set_column(0, 0, 20)                          # Name / Year / Date
if ticker_shift:
    ws.set_column(1, 1, 10)                      # Ticker (new)
ws.set_column(1 + ticker_shift, 1 + ticker_shift, 14)   # Return
ws.set_column(2 + ticker_shift, 2 + ticker_shift, 18)   # Cumulative Return
ws.set_column(3 + ticker_shift, 3 + ticker_shift, 16)   # Compound Return
ws.set_column(4 + ticker_shift, 4 + ticker_shift, 14)   # Balance
ws.set_column(5 + ticker_shift, 5 + ticker_shift, 14)   # Drawdown
ws.set_column(6 + ticker_shift, 12 + ticker_shift, 14)  # Std Dev .. Market Correlation
```

### 6. Module-level constants

`_MONTHLY_TABLE_COLS` and `_CHART_START_COL` are currently hardcoded. With the
conditional Ticker column they can no longer be single constants. **Do not
change the constants** — they are used in the no-Ticker path and must remain
correct for that case (backward compatibility). The shifted values are computed
inline using `ticker_shift` as shown above.

---

## What Does NOT Change

- `write_asset_sheet()` — calls `write_hub_sheet` which handles everything
- `write_possession_sheet()` — Possession tab is explicitly excluded
- `_write_annual_section()` — Annual table has no Ticker column
- `_write_summary_section()` — Summary table unchanged
- All existing tests that don't use backfill chains — `source_tickers` is
  `None`, `ticker_series` is `None`, `ticker_shift` is 0, layout identical

---

## Tests To Write

### `tests/presentation/test_excel.py` — additions

```
TestBuildMonthlyHubTableTicker (new class)

  test_no_ticker_series_returns_standard_columns
      ticker_series=None → DataFrame has columns
      [Return, Cumulative Return, Compound Return, Balance, Drawdown]

  test_with_ticker_series_inserts_ticker_column_first
      ticker_series is a non-None Series → DataFrame has columns
      [Ticker, Return, Cumulative Return, Compound Return, Balance, Drawdown]

  test_ticker_values_aligned_to_period_index
      ticker_series values correctly reindexed to monthly period index.
      Pre-splice rows show backfill ticker; post-splice rows show primary.

TestResolveTickerSeries (new class)

  test_returns_none_when_source_tickers_is_none
      result.price_data.source_tickers = None → returns None for any col_key

  test_asset_tab_returns_source_ticker_column
      col_key = "SPY", source_tickers["SPY"] has VFINX/SPY values →
      returns source_tickers["SPY"]

  test_universe_tab_returns_chosen_assets
      col_key = COL_KEY_OFFENSIVE, source_tickers non-None →
      returns allocations.chosen_assets["final_asset_1"]

  test_asset_tab_returns_none_when_col_key_not_in_source_tickers
      col_key = "EFA" but source_tickers has no "EFA" column → returns None
```

### Manual smoke test

```powershell
tassall ASSET-YF --sweep "offensive_tickers=SPY" --generate-excel --force-refresh
```

Open the generated Excel and verify:
- SPY asset tab: Ticker column present, shows `VFINX` for rows before
  1993-01-29, `SPY` from 1993-01-29 onward
- VFINX benchmark tab: Ticker column present (source_tickers non-None),
  shows `VFINX` throughout (no transition)
- DTB3 column not present as an asset tab (benchmark/rf only)
- Model tab: Ticker column present, shows canonical held asset (SPY)
  throughout — never VFINX
- Charts on all tabs: correct data columns (shifted right by 1)
- CF winner highlight: still correctly applied to Return column
- Models without backfill (e.g. `tassall ASSET-YF` without `--sweep`):
  no Ticker column, layout identical to pre-4b output

---

## Definition of Done

- [ ] `build_monthly_hub_table()` accepts `ticker_series` parameter
- [ ] `_resolve_ticker_series()` helper added
- [ ] `_write_monthly_section()` handles Ticker column conditionally
- [ ] `_write_hub_charts()` accepts `ticker_shift` and shifts all `dcol` refs
- [ ] `write_hub_sheet()` wires `_resolve_ticker_series` → `build_monthly_hub_table`
      → `_write_monthly_section` → `_write_hub_charts`
- [ ] All tests pass (`python -m pytest`)
- [ ] Manual smoke test: SPY tab shows VFINX→SPY transition
- [ ] Manual smoke test: models without backfill produce unchanged output

---

## Windows PowerShell Commands

```powershell
# Run presentation tests only
python -m pytest tests/presentation/ -v

# Run full suite
python -m pytest

# Generate Excel with backfill to verify
tassall ASSET-YF --sweep "offensive_tickers=SPY" --generate-excel --force-refresh

# Generate Excel without backfill to verify backward compat
tassall ASSET-YF --generate-excel
```

---

## Commit Message (suggested)

```
feat: Ticker column in Monthly Returns table (Phase 4b)

- Add Ticker column between Date and Return when backfill chains are active
- Asset tabs: shows actual source ticker (VFINX → SPY splice transition)
- Model/Offensive/Defensive tabs: shows canonical held asset ticker
- Omitted entirely when source_tickers is None (no backfill — zero regression)
- CF offsets, winner highlight range, and chart dcol refs all shift +1
- New helpers: _resolve_ticker_series(), ticker_series param on
  build_monthly_hub_table(), ticker_shift param on _write_hub_charts()
```
