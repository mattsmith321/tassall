# Kickoff: Backfill Chain — Phase 4a
## Source Ticker Provenance Threading

---

## Objective

Thread the per-row source ticker (i.e. which underlying ticker contributed each
price row in a backfill chain) from the in-memory spliced DataFrame through
`PriceData` into `BacktestResult`, so the Presentation layer can show the
SPY→VFINX transition in Excel output. Also surface this data in `--dump-excel`
for immediate verification.

---

## Background and Key Clarification

After Phase 1+2, the backfill chain works correctly end-to-end at runtime.
When `SPY>VFINX` is configured:

- `Fetcher.fetch(spy_config)` fetches SPY, recursively fetches VFINX, calls
  `splice()`, and returns a single combined DataFrame with rows from both tickers.
- The combined DataFrame retains the `ticker` column from the cache CSV schema:
  VFINX rows carry `ticker="VFINX"`, SPY rows carry `ticker="SPY"`.
- `MarketData._build_price_matrix()` extracts only `adj_close` from this
  DataFrame and discards everything else, including the `ticker` column.
- The cache files themselves are NOT the source of provenance — each source
  ticker (`SPY.csv`, `VFINX.csv`) only ever contains its own rows. The splice
  is reconstructed in memory on every run from the two component cache files.
  **The ticker column to extract is in the in-memory spliced DataFrame, not
  in any individual cache file.**

The goal of this phase is to capture that `ticker` column from the spliced
DataFrame before it is discarded in `_build_price_matrix()` and carry it
forward as `PriceData.source_tickers`.

---

## What Changes

### 1. `src/tassall/contracts.py` — add field to `PriceData`

Add one optional field:

```python
@dataclass
class PriceData:
    prices:             pd.DataFrame
    returns:            pd.DataFrame
    availability:       pd.DataFrame
    date_range:         tuple[date, date]
    tickers:            list[str]
    source_frequencies: dict[str, str]
    coverage_gaps:      list[CoverageGap] = field(default_factory=list)
    source_tickers:     pd.DataFrame | None = None
    # date × canonical_ticker DataFrame, values = actual source ticker per row.
    # Same index and columns as prices.
    # None if no backfill chains were used for any ticker in this run
    # (i.e. all source tickers are identical to their canonical ticker).
    # Non-None only when at least one ticker has a backfill chain that
    # contributes rows with a different ticker symbol.
```

`None` is the correct default. Most models don't use backfill chains and there
is no value in allocating a redundant matrix of identical strings.

### 2. `src/tassall/market_data/market_data.py` — extract provenance in `_build_price_matrix()`

`_build_price_matrix()` currently builds only `adj_close_series`. It needs to
also build a parallel `source_ticker_series` dict from the `ticker` column of
each raw DataFrame.

**Modify `_build_price_matrix()` signature and return value:**

```python
def _build_price_matrix(
    self,
    raw_by_ticker: dict[str, pd.DataFrame],
    window_start,
    window_end,
) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """
    Returns (prices, source_tickers).
    source_tickers is None if no backfill was detected
    (all ticker columns equal their canonical key).
    """
```

Inside the loop over `raw_by_ticker.items()`:

```python
for ticker, df in raw_by_ticker.items():
    # existing adj_close extraction ...
    adj_close_series[ticker] = series

    # New: extract ticker column for provenance
    if "ticker" in df.columns:
        ticker_col = df["ticker"].reindex(series.index)
        source_ticker_series[ticker] = ticker_col
```

After building the `prices` DataFrame, build `source_tickers`:

```python
# Build source_tickers only if any ticker has backfill provenance
# (i.e. the ticker column ever differs from the canonical ticker key)
source_tickers_df = None
if source_ticker_series:
    st = pd.DataFrame(source_ticker_series)
    st = st.reindex(prices.index)  # align to combined price index

    # Apply same foreign-row ffill as prices
    for ticker, native_idx in native_indices.items():
        if ticker not in st.columns:
            continue
        foreign_mask = ~st.index.isin(native_idx)
        if foreign_mask.any():
            st.loc[foreign_mask, ticker] = st[ticker].ffill()[foreign_mask]

    # Only keep if at least one ticker has rows from a different source ticker
    has_backfill = any(
        (st[col] != col).any()
        for col in st.columns
        if col in st.columns
    )
    if has_backfill:
        source_tickers_df = st
```

**Modify `fetch()` to receive the tuple and populate `PriceData.source_tickers`:**

```python
prices, source_tickers = self._build_price_matrix(raw_by_ticker, window_start, window_end)
# ... rest of fetch() unchanged ...
return PriceData(
    prices=prices,
    returns=returns,
    availability=availability,
    date_range=(actual_start, actual_end),
    tickers=tickers,
    source_frequencies=source_frequencies,
    coverage_gaps=coverage_gaps,
    source_tickers=source_tickers,   # new
)
```

### 3. `src/tassall/orchestrator.py` — add `source_tickers` sheet to `_dump_debug_excel()`

`_dump_debug_excel()` currently dumps `prices.prices`, `prices.returns`, and
`prices.availability`. Add `source_tickers` to the Market Data section:

```python
# Market Data layer
sheets["prices"]       = prices.prices
sheets["returns"]      = prices.returns
sheets["availability"] = prices.availability.astype(int)
if prices.source_tickers is not None:
    sheets["source_tickers"] = prices.source_tickers
```

The `if` guard means the sheet is absent for models without backfill chains —
clean, no noise for the common case.

No changes needed to `_dump_debug_excel()`'s signature — it already receives
`prices: PriceData` and can access `prices.source_tickers` directly.

---

## What Does NOT Change

- `contracts.py` — `BacktestResult` already carries `price_data: PriceData`
  through to the Presentation layer untouched. No further threading needed.
  Phase 4b (Excel output) will access `result.price_data.source_tickers` directly.
- `fetcher.py` — already correctly returns the spliced DataFrame with its
  `ticker` column intact. No changes needed.
- `splice.py` — already produces a DataFrame with the correct `ticker` column
  per row. No changes needed.
- All strategy classes, Simulation, Analytics — pure pass-through of `price_data`.
- All existing tests — `source_tickers=None` is the default; existing
  `PriceData` construction in tests is unaffected.

---

## Tests To Write

### `tests/market_data/test_market_data.py` — additions

```
TestSourceTickerProvenance (new test class)

  test_source_tickers_none_when_no_backfill
      Fetch a single ticker with no backfill chain.
      prices.source_tickers is None.

  test_source_tickers_populated_when_backfill_present
      Mock raw_by_ticker with a spliced DataFrame containing ticker="VFINX"
      rows before splice point and ticker="SPY" rows after.
      prices.source_tickers is not None.
      prices.source_tickers["SPY"] has "VFINX" for early rows and "SPY" for later rows.

  test_source_tickers_matches_prices_index
      prices.source_tickers.index equals prices.prices.index.

  test_source_tickers_columns_match_prices_columns
      prices.source_tickers.columns equals prices.prices.columns.

  test_source_tickers_none_when_all_tickers_match_canonical
      All rows in the ticker column match the canonical key.
      prices.source_tickers is None (no actual backfill detected).
```

### Smoke test — `--dump-excel` verification

After implementation, run:

```powershell
tassall ASSET-YF --sweep "offensive_tickers=SPY" --dump-excel --force-refresh
```

Open the debug Excel and verify:
- A `source_tickers` sheet is present
- The `SPY` column shows `VFINX` for dates before 1993-01-29
- The `SPY` column shows `SPY` for dates from 1993-01-29 onward
- Other ticker columns (DTB3, VFINX) show their own ticker throughout
  (no backfill — these are fetched standalone)

---

## Definition of Done

- [ ] `PriceData.source_tickers` field added to `contracts.py`
- [ ] `_build_price_matrix()` returns `(prices, source_tickers)` tuple
- [ ] `MarketData.fetch()` populates `PriceData.source_tickers`
- [ ] `source_tickers` is `None` for models with no backfill chains
- [ ] `_dump_debug_excel()` emits `source_tickers` sheet when non-None
- [ ] All `TestSourceTickerProvenance` tests pass
- [ ] Full test suite passes (`python -m pytest`)
- [ ] Manual `--dump-excel` smoke test confirms SPY→VFINX transition visible

---

## Windows PowerShell Test Commands

```powershell
# Run market_data tests only
python -m pytest tests/market_data/ -v

# Run full suite
python -m pytest

# Smoke test with debug Excel
tassall ASSET-YF --sweep "offensive_tickers=SPY" --dump-excel --force-refresh
```

---

## Commit Message (suggested)

```
feat: thread source ticker provenance through PriceData (Phase 4a)

- Add PriceData.source_tickers: date × ticker DataFrame tracking which
  underlying ticker contributed each row in a backfill chain
- Populated by MarketData._build_price_matrix() from the ticker column
  of the in-memory spliced DataFrame (not from cache files)
- None when no backfill chains are active (common case, no overhead)
- Expose in --dump-excel as source_tickers sheet for verification
- No changes to Fetcher, splice, strategies, Simulation, or Analytics
- Prerequisite for Phase 4b Excel Ticker column
```
