# TASSALL — Indicator Layer Session Handoff
# Next session: Indicator Layer implementation

---

## Session State

All work through the end of this session is committed and pushed to `origin/main`.
Test count: **114 passing, 0 failing**.

The market data layer is complete and stable. The indicator layer is next in the
stack. No indicator code exists yet — this is a greenfield implementation.

---

## What Was Built This Session

### SOURCE|TICKER prefix syntax (major architectural change)

Ticker tokens in INI files now support an optional source prefix separated by `|`:

```
[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]
```

Examples:
```ini
VFINX                           # source = model default
PV|CASH                         # PortfolioVisualizer source
FRED|DTB3                       # FRED source
YF|TSLA:2012-01-01:2023-12-31   # YF source, both date bounds
TSLA:2012-01-01:                # model default source, valid_from only
VFINX::2005-12-31               # model default source, valid_to only
```

`|` was chosen over `:` to avoid ambiguity with the date bound segments.

### TickerConfig.data_source → TickerConfig.source

`TickerConfig.source` is now always a populated string — never `None`.
Resolution happens entirely in `ModelStore._parse_ticker()` at load time.
No fallback logic exists downstream. The Fetcher just does `registry[config.source]`.

### Registry key shortening

| Old key | New key | Source |
|---------|---------|--------|
| `"YFinance"` | `"YF"` | `YFinanceDataSource` |
| `"FRED"` | `"FRED"` | `FredApiDataSource` (unchanged) |
| `"PortfolioVisualizer"` | `"PV"` | `PortfolioVisualizerDataSource` (private) |

### Fetcher simplified

`default_source` removed from `Fetcher.__init__()`. The Fetcher no longer
needs to know about a model-level default — every `TickerConfig` arrives
pre-resolved from the model store.

### Cache directory structure

Cache paths use the short registry key:
```
data/cache/YF/VFINX.csv
data/cache/PV/CASH.csv
data/cache/FRED/DTB3.csv
```

If you have existing cache files under `data/cache/YFinance/`, rename that
directory to `data/cache/YF/` before the next normal (non-force-refresh) run.

### Logging

`cli.py` now calls `logging.basicConfig()` inside `main()` with:
- Default level: `INFO`
- `--debug` flag or `TASSALL_DEBUG=1` env var drops to `DEBUG`
- Format: `HH:MM:SS LEVEL    module.path — message`

### PortfolioVisualizer private source

`src/tassall/market_data/data_sources/private/portfoliovisualizer_data_source.py`
reads monthly return Excel exports from `data/custom/PortfolioVisualizer/{ticker}.xlsx`.
Registered as `"PV"` in the private `__init__.py`. Gitignored.

> Superseded by `2026-07-21-refactor-app-config.md`: the adapter is tracked and its configurable default data path is `data/custom/PV/`; only user data is gitignored.

### Class naming convention confirmed

- `YFinanceDataSource` — matches product name casing
- `FredApiDataSource` — matches `fredapi` library name, `FRED` registry key
- `PortfolioVisualizerDataSource` — full product name

---

## Current File Structure

```
src/tassall/
├── contracts.py                        ← updated: TickerConfig.source, Model.data_source="YF"
├── orchestrator.py                     ← uses build_registry() + build_fetcher()
├── strategies/
│   ├── __init__.py                     ← STRATEGY_REGISTRY: {"XDM": ExtendedDualMomentum}
│   └── ...
├── market_data/
│   ├── __init__.py                     ← build_registry(), build_fetcher(); keys: YF, FRED, PV
│   ├── market_data.py                  ← MarketData.fetch(model) → PriceData
│   ├── fetcher.py                      ← no default_source; TickerConfig.source drives routing
│   ├── cache.py                        ← CacheUtil static methods
│   ├── splice.py                       ← splice(primary, backfill) → DataFrame
│   └── data_sources/
│       ├── __init__.py                 ← empty
│       ├── base_data_source.py
│       ├── yfinance_data_source.py     ← registry key: "YF"
│       ├── fred_data_source.py         ← registry key: "FRED"
│       └── private/                    ← gitignored
│           ├── __init__.py             ← register_private_sources(registry)
│           └── portfoliovisualizer_data_source.py  ← registry key: "PV"
├── model_store/
│   └── model_store.py                  ← _parse_ticker uses | for source, : for dates
├── indicators/                         ← NEXT — empty, not yet implemented
│   ├── __init__.py
│   ├── indicators.py
│   ├── lbp.py
│   └── drawdown.py
└── presentation/
    └── cli.py                          ← logging.basicConfig inside main()

configs/
├── defaults.ini                        ← data_source: YF, risk_free_ticker: PV|CASH
└── reference/
    └── tdm.ini                         ← tickers bare (no prefix = uses YF default)
```

---

## Indicator Layer — What the Next Session Needs to Design and Build

### Contract (from contracts.py)

```python
@dataclass
class IndicatorData:
    by_universe:       dict[str, pd.DataFrame]
    # Each DataFrame: date × (ticker, indicator_name) MultiIndex columns
    # Includes warmup window — NOT truncated here
    trading_frequency: str    # carried forward from Model
```

Input: `PriceData` + `Model`
Output: `IndicatorData`

### Key design questions to resolve before writing code

**1. Resampling**

`PriceData.prices` is daily. `Model.trading_frequency` is e.g. `"ME"` (month-end).
Resampling to trading frequency happens in the Indicator layer — NOT in MarketData.
Decision: how to resample. For price-based LBP, take the last price of each period
(`resample("ME").last()`). The warmup window must survive the resample.

**2. LBP computation**

LBP = Lookback Period momentum score. Defined by:
- `lbp_lengths`: list of integers, e.g. `[1, 3, 6]`
- `lbp_units`: list of strings, e.g. `["M", "M", "M"]` (M=months, D=days, W=weeks)
- `lbp_weights`: list of integers summing to 100, e.g. `[33, 33, 34]`
- `lbp_weighting`: `"PERF"` (only known value currently)

Each length/unit pair defines a lookback window. The score for each window is
the return over that period. The final LBP score is a weighted sum of the
individual window returns, with weights normalized by the `lbp_weights`.

For `"PERF"` weighting: `score = sum(weight_i * return_i) / 100`

Mixed units are a real case: a model might have `[12, 1]` with units `["M", "D"]`
meaning one 12-month window and one 1-day window. The resampled monthly series
handles monthly windows; daily windows need daily prices. Decide how to handle
this before implementing.

**3. Drawdown as an indicator**

`"DD"` appears in `Model.indicators` alongside `"LBP"`. Asset-level drawdown
is computed here and carried into `IndicatorData` so the Decision layer can
apply `Model.asset_drawdown_threshold` checks.

Drawdown = (current_price - rolling_max) / rolling_max

The rolling max window needs to be defined — is it the full warmup window,
or a fixed lookback? This needs a design decision.

**4. Availability mask**

`PriceData.availability` is a bool DataFrame. Indicator layer must respect it:
do not compute indicators for tickers that are unavailable on a given date.
NaN in indicator output for unavailable tickers is the expected result.

**5. Per-universe LBP parameters**

`Model.lbp(universe)` returns `(lengths, units, weights, weighting)` for a
given universe, applying per-universe overrides over model-level defaults.
The indicator layer calls this per-universe, not once globally.

**6. Risk-free rate**

LBP for the possession check compares offensive assets against the risk-free rate.
The risk-free ticker (`model.risk_free_ticker`, e.g. `PV|CASH`) is in `PriceData`
and needs its LBP score computed alongside the other tickers.

### Layer interface

```python
class IndicatorLayer:
    def compute(self, price_data: PriceData, model: Model) -> IndicatorData:
        ...
```

Called by orchestrator. Entry point file: `indicators/indicators.py`.
Sub-modules: `lbp.py` (LBP score computation), `drawdown.py` (DD computation).

### Files to create

```
src/tassall/indicators/
    __init__.py
    indicators.py       ← IndicatorLayer class (public interface)
    lbp.py              ← compute_lbp(prices, lengths, units, weights, weighting)
    drawdown.py         ← compute_drawdown(prices)

tests/indicators/
    __init__.py
    test_indicators.py
    test_lbp.py
    test_drawdown.py
```

### ARCHITECTURE.md note on indicators

From the architecture doc:
> Asset-level drawdown is a standard indicator computed here.
> Availability mask from PriceData is respected — no indicators computed
> for unavailable tickers.

---

## Decisions Log — Items Added This Session

(These should be recorded in DECISIONS.md if not already done.)

1. **SOURCE|TICKER syntax** — `|` chosen as source/ticker separator to avoid
   conflict with `:` used for date bounds. Rejected `:` (ambiguous with dates)
   and a separate INI key per ticker (too verbose).

2. **TickerConfig.source always resolved** — `None` eliminated. ModelStore
   resolves the default at parse time. No fallback logic downstream.

3. **Short registry keys** — `YF`, `FRED`, `PV` are stable external contracts.
   Treat them as such — do not rename without a migration plan for all INI files.

4. **FredApiDataSource naming** — matches `fredapi` library name. Registry key
   is `"FRED"` (the data product name), class is `FredApiDataSource`.

5. **Resampling belongs in Indicator layer** — MarketData returns daily prices.
   The Indicator layer resamples to `model.trading_frequency`. This was decided
   in the market data session and remains in force.
