# Market Data Layer

**Pipeline position:** First layer — feeds all downstream layers  
**Status:** Built ✓  
**Entry point:** `src/tassall/market_data/market_data.py` — `MarketData` class  
**Output contract:** `PriceData`

---

## Responsibility

Fetch, cache, splice, and validate price data for all tickers in a model.
Produces a single clean `PriceData` object covering the full warmup window.
All backfill chains are resolved here — downstream layers see one spliced series.

---

## Files

```
src/tassall/market_data/
    __init__.py
    market_data.py       ← MarketData class (entry point)
    fetcher.py           ← routes requests to source adapters
    cache.py             ← CSV-based cache management
    splice.py            ← backfill chain resolution
    sources/
        __init__.py
        base_source.py        ← BaseSource; source_frequency class variable
        yfinance_source.py
        fredapi_source.py
        private/              ← gitignored; e.g. portfoliovisualizer_source.py
```

---

## Output Contract

```python
@dataclass
class PriceData:
    prices:             pd.DataFrame        # date × ticker, daily adj_close
    returns:            pd.DataFrame        # date × ticker, daily period returns
    availability:       pd.DataFrame        # date × ticker, bool mask
                                            # False = ticker not eligible this period
    date_range:         tuple[date, date]
    tickers:            list[str]
    source_frequencies: dict[str, str]      # ticker → "D" (daily) or "ME" (monthly)
                                            # populated by MarketData from source registry
```

Notes:
- `availability` is derived from non-NaN prices by default
- Overridden by `valid_from`/`valid_to` in `TickerConfig`
- Backfill chains are resolved here — downstream sees one clean spliced series
- Warmup window is included (not truncated here)
- `source_frequencies` reflects the native frequency of the source adapter for each ticker,
  not the trading frequency of the model. Used by the Orchestrator for compatibility checks.

---

## Source Adapters

Each source adapter extends `BaseSource` and declares:
- `source_name` — auto-derived from class name (e.g. `YFinanceSource` → `"YFinance"`)
- `source_frequency` — `"D"` (daily, default) or `"ME"` (monthly); override in monthly adapters
- `api_key_required` — bool, default `True`
- `COLUMN_MAPPINGS` — raw column name → TASSALL standard name
- `COLUMN_ORDER` — columns in canonical order

Monthly-native adapters (`source_frequency = "ME"`) have their date index snapped to
true calendar month-end by `BaseSource._normalize()` automatically. No adapter needs
to implement this logic itself.

---

## Caching

- One CSV file per ticker per source
- Folder structure: `data/cache/{source_key}/{ticker}.csv`
  (e.g. `data/cache/YF/VFINX.csv`, `data/cache/FRED/DTB3.csv`, `data/cache/PV/CASH.csv`)
- Cache validity determined by file mtime
- `--force-refresh` flag bypasses cache only — never touches `data/custom/`
- OHLCV + Adjusted Close stored per file
- Indicator data is NOT cached (recalculation is fast enough; caching adds complexity)

---

## Ticker Token Syntax (INI files)

```
[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]
```

Examples:
```ini
VFINX                         # source = model default
PV|CASH                       # PortfolioVisualizer source
FRED|DTB3                     # FRED source
YF|TSLA:2012-01-01:2023-12-31 # YF source, both date bounds
TSLA:2012-01-01:              # model default source, valid_from only
VFINX::2005-12-31             # model default source, valid_to only
```

`TickerConfig.source` is always resolved at parse time by `ModelStore`. No fallback
logic exists downstream — the Fetcher routes directly via `registry[config.source]`.

---

## Source Frequency and Compatibility

- `BaseSource.source_frequency` is a class variable: `"D"` (daily, default) or `"ME"` (monthly)
- Monthly-native sources normalize their date index to true calendar month-end in
  `_normalize()` — not last business day, not whatever day the source used
- `PriceData.source_frequencies` carries the per-ticker frequency as populated by
  `MarketData` from the source registry
- The Orchestrator calls `validate_frequency_compatibility(prices, model)` immediately
  after `MarketData.fetch()` and before any downstream layer
- Rule: if any ticker is monthly-native (`"ME"`), the model must use `trading_frequency="ME"`
  and all LBP units must be `"M"` — sub-monthly trading or lookback units are incompatible
  with monthly source data and are rejected with `FrequencyCompatibilityError`
- A `FrequencyCompatibilityError` is caught per-model in the batch loop — one model's
  incompatibility does not abort the run

---

## Future-Proofing

### Backfill Chains
Modeled as recursive `TickerConfig.backfill`.
Resolved entirely within this layer into a single spliced price series.
Splice point = date where primary ticker data begins.
Downstream layers see one clean series with no knowledge of the splice.

### BYOD / BYOT
Both are Market Data layer concerns exclusively. Downstream layers are fully insulated.
Credentials must NOT be stored in INI config files when implemented.
Custom data files live in `data/custom/` — gitignored, never committed.

### Dynamic Universe Selection
A future Universe Selection layer (above Market Data) will support rolling universe
strategies. The orchestrator loop becomes per-period; this layer's interface is unchanged.