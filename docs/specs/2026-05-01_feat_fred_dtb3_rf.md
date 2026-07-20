# Kickoff: Replace PV CASH with FRED DTB3 as Risk-Free Ticker

## Context

TASSALL currently uses `PV|CASH` as the risk-free ticker — a manually downloaded
PortfolioVisualizer Excel export. This task replaces it with `FRED|DTB3`
(3-Month Treasury Bill: Secondary Market Rate, daily, discount basis), which is:

- The same source PV itself uses (confirmed via their FAQ: "3-month Treasury Bills,
  FRED Data, 1972+")
- Freely available, programmatically fetchable, and reproducible
- The de facto standard in academic and practitioner TAA research

DTB3 is a daily series quoting an annualized discount-basis rate in percent
(e.g. `1.33` = 1.33% per year). It must be converted to a cumulative
total-return index so it is structurally identical to equity tickers in the
`adj_close` pipeline.

---

## Conversion Logic (DTB3 Only)

Three-step conversion per observation, then cumulative index:

```
1. Percent → decimal:        d = rate / 100
2. Discount → add-on rate:   add_on = d / (1 - d × 91 / 360)
3. Add-on → daily HPR:       daily_hpr = (1 + add_on)^(1/365) - 1
4. Cumulative index:         adj_close = cumprod(1 + daily_hpr)  # starts at 1.0
```

`pct_change()` on this cumulative index recovers the daily HPR, consistent
with how all equity tickers work in the pipeline.

**Gap handling:** DTB3 has occasional missing values (`.` entries in raw FRED
data arrive as `NaN`). Forward-fill before conversion. The previous day's rate
is the correct carry assumption for a held bill.

---

## Files to Modify

### 1. `src/tassall/market_data/sources/fredapi_source.py`

Replace the `_fetch_raw()` method body with the following logic:

- For ticker `DTB3`:
  1. Fetch the raw series via `self._client.get_series(ticker, observation_start=_FRED_START)`
  2. Forward-fill `NaN` values before any conversion (handles `.` entries in raw FRED data)
  3. Apply the three-step discount → daily HPR conversion above
  4. Build a cumulative total-return index: `cum_index = (1 + daily_hpr).cumprod()`
  5. Resample to daily (`"D"`), forward-fill, then drop weekends (`dayofweek < 5`)
  6. Store `cum_index` in both `close` and `adj_close` columns
  7. Set `open`, `high`, `low` to `NaN`; set `volume` to `0`

- For any ticker **other than `DTB3`**: raise `NotImplementedError` with the message:
  ```
  FredApiSource only supports DTB3. Add an explicit conversion for '{ticker}' before use.
  ```
  This forces an intentional conversion decision for each new FRED series rather
  than silently applying a wrong formula.

Update the class docstring and `_fetch_raw()` docstring to document:
- The DTB3 discount-to-HPR-to-cumulative-index conversion methodology
- Why a cumulative index is used (structural consistency with equity `adj_close`)
- The FRED series ID, units (percent), and discount basis quoting convention
- The 91-day bill / 360-day year / 365-day compounding conventions used

### 2. `configs/defaults.ini`

Change:
```
risk_free_ticker: CASH
```
to:
```
risk_free_ticker: FRED|DTB3
```

### 3. `src/tassall/contracts.py`

Change the `risk_free_ticker` default factory from:
```python
risk_free_ticker: TickerConfig = field(
    default_factory=lambda: TickerConfig(ticker="CASH", source="PV")
)
```
to:
```python
risk_free_ticker: TickerConfig = field(
    default_factory=lambda: TickerConfig(ticker="DTB3", source="FRED")
)
```

### 4. `configs/reference/tdm.ini` and `configs/reference/adm.ini`

Check each file. If either contains an explicit `risk_free_ticker` line, update
it to `FRED|DTB3`. If neither contains it (i.e. they inherit from defaults),
make no change.

---

## Files to Leave Untouched

- All test files — flag failures for human review, do not silently fix them
- All other source files
- All other INI files
- `src/tassall/market_data/sources/base_source.py`

---

## Verification

After all edits, run:
```powershell
python -m pytest tests/ -x -q
```

Report results. If any test previously used `PV|CASH` as the RF ticker in a
fixture or assertion, flag it explicitly rather than silently patching it —
those need human review to confirm the fixture intent is preserved.

---

## Watch Point for Agent

`_normalize()` currently handles index standardization. Since `_fetch_raw()`
will return a fully-built DataFrame after this change, confirm that `_normalize()`
does not re-sort or re-index in a way that corrupts the cumulative index order.
The cumulative index must remain in ascending date order throughout.
