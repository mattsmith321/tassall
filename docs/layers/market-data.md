# Market Data Layer

**Pipeline position:** Second in the stack, after Model Store — consumes
`Model`, produces `PriceData` for all downstream layers
**Status:** Built ✓
**Entry point:** `src/tassall/market_data/market_data.py` — `MarketData` class
**Output contract:** `PriceData` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-09-07

---

## Responsibility

Fetch, cache, splice, window, and validate price data for every ticker a model
touches. Produces a clean signal-price surface covering the warmup window
through `end_date`, plus an isolated fixed one-session execution tail for
`next_close`. All backfill chains are resolved here — downstream layers see one
spliced series per ticker and never know a splice happened.

`MarketData` is the only class other layers interact with. Nothing above this
layer touches `Fetcher`, `CacheUtil`, `splice()`, or individual sources.

**Not this layer's job:** resampling to `trading_frequency` (Indicator layer),
warmup truncation (Simulation layer), frequency-compatibility enforcement
(Orchestrator, but using data this layer provides — see below).

---

## Files

```
src/tassall/market_data/
    __init__.py          ← build_registry() / build_fetcher() factories
    market_data.py       ← MarketData (entry point) + coverage checking
    fetcher.py           ← Fetcher: cache-aware, chain-resolving retrieval
    cache.py             ← CacheUtil: per-ticker CSV disk cache
    splice.py            ← splice(): ratio-adjusted backfill joining
    sources/
        __init__.py
        base_source.py        ← BaseSource ABC; source_frequency; _normalize()
        yfinance_source.py    ← YF  (no API key)
        tiingo_source.py      ← TIINGO (TIINGO_API_KEY env var)
        fredapi_source.py     ← FRED (FRED_API_KEY env var)
        norgate_source.py     ← ND (optional norgatedata package + local NDU)
        csv_source.py         ← CSV (tracked date,return CSVs in data/CSV/)
                              (PV/LZP user-source adapters live in the optional
                               tassall_user_sources package, outside this repo)
```

---

## Contracts

### Input

Consumes a hydrated `Model` — canonical definition in
`src/tassall/contracts.py`; hydration behavior in `model-store.md`.
Fields this layer reads:

- **Ticker lists** — `tickers` (ASSET/PORTFOLIO), the three TAA universe
  lists, `risk_free_ticker`, `benchmark_ticker`, `inflation_ticker`. Every `TickerConfig` arrives
  fully parsed: `source` is always resolved (never None — the Fetcher just
  does `registry[config.source]`) and `backfill` is a ready-to-traverse
  recursive chain. Token grammar and parsing live in `model-store.md`
  § "Ticker Token Grammar".
- **Window fields** — `start_date`, `end_date`, `warmup_days`,
  `trading_frequency` and `trade_execution` (the derived calendar-day warmup
  span, coverage thresholds, and fixed execution horizon).
- **Calendar fields** - effective TAA LBP units plus
  `off_calendar_sources`, used to decide whether daily- or weekly-unit LBP needs a
  constrained calendar and which source-qualified chain segments cannot define
  it.
- `name` — logging only.

### Output

**`PriceData`** — canonical definition, field docs, and semantics
(availability-before-ffill, warmup inclusion, consumers) live in the class
docstring in `src/tassall/contracts.py`. Supporting type: `CoverageGap`
(same file).

Downstream touchpoints: the Indicator layer applies `availability`; the
Orchestrator validates `source_frequencies` and native execution cadence;
Simulation alone reads the execution frame and provenance; Presentation renders
`source_tickers` (splice provenance) and `coverage_gaps` (date flags);
Analytics reads `observation_bounds` for CPI coverage. Indicator consumes
`trading_calendar` for daily-unit LBP window counting and weekly bucket anchors.

---

## Fetch Pipeline — `MarketData.fetch(model)`

1. **Collect configs** — union of `model.tickers` (ASSET/PORTFOLIO traded
   list), the three TAA universe lists, `risk_free_ticker`,
   `benchmark_ticker`, and `inflation_ticker`. Deduplicated by
   `(ticker, source)` pair.
2. **Fetch each ticker** via `Fetcher` (full available history):
   session cache → disk cache (if fresh) → live fetch from source adapter.
3. **Resolve backfill chains** — `Fetcher` recurses through
   `TickerConfig.backfill` and splices results (see Backfill Chains).
4. **Window** to `[start_date − warmup_days, end_date]`. Model Store derives
   the conservative calendar-day span from the LBP units, so this boundary is
   independent of `trading_frequency`.
   The common start is widened to at least one calendar month before
   `start_date`, without changing `_warmup_start()`, so monthly CPI has a prior
   observation for daily/weekly mid-month starts.
5. **Build the price matrix** (date × ticker, `adj_close`), then forward-fill
   **interior calendar-mismatch NaNs only**: after the outer join, a foreign
   row that exists solely because another source publishes on that date (e.g.
   a FRED holiday) is filled only when it falls between the ticker's first and
   last non-NaN native observations. Leading and trailing foreign rows remain
   NaN as genuine absence of data; native present-but-NaN rows remain untouched.
   The fill span is deliberately not validity-filtered — `valid_from` /
   `valid_to` are enforced by the availability mask in step 6. At the same
   point, separately record each ticker's first/last genuine non-NaN native
   observation surviving those validity bounds in
   `PriceData.observation_bounds`.
6. **Build the availability mask** — captured **before** the general ffill so
   NaNs are still meaningful; then apply `valid_from`/`valid_to` bounds.
7. **Coverage check** (see Coverage Validation) → `coverage_gaps` or raise.
   Also runs **before** the general ffill — genuine NaN runs are the signal
   (the 2026-07-17 ordering bugfix; ffill-then-check made internal-gap
   detection unreachable).
8. **General ffill + daily returns** (`pct_change` of ffilled signal prices).
9. **Build execution surfaces only for `next_close`.** The separate execution
   frame extends exactly through `end_date + 10` calendar days. Before
   foreign-calendar ffill, retain validity-bounded, non-NaN native observations.
   Derive each ticker's terminal-status proof from the full fetched,
   validity-bounded history: the first genuine observation after `end_date`, or
   `None` only when that history is genuinely exhausted. Thus an observation at
   `end_date + 11` remains a sparse-tail proof even though it is outside the
   execution frame. `signal_close` materializes none of these surfaces.
10. Assemble and return `PriceData`. `prices`, `availability`, and `returns`
    always stop at `end_date`, so tail bars cannot affect signals or reporting.

### Composite assembly — `MarketData.fetch_composite(...)`

For a model containing a MODEL-backed PORTFOLIO constituent or benchmark, this
is the single Market Data seam. It filters the pseudo-source before real
fetching, then outer-merges the Orchestrator-provided anchored equity curves.
Synthetic availability is captured only on genuine referenced-model result
labels (the calculation anchor is false), then the combined frame is
forward-filled and returns are recomputed. A partial terminal ME/W observation
labeled after the signal bound is moved to `end_date`; the composite resample
recreates its bucket without extending `prices` past the bound. The real
canonical `trading_calendar` is retained unchanged.

Trailing coverage is emitted once from the combined checked-role set: tickers,
possession, offensive, then defensive, de-duplicated in first-occurrence order.
Benchmark, risk-free, and inflation roles add no coverage row, although a
shared column is still checked once through an independently checked role. Real
internal gaps are still validated before fill; sparse period-spaced synthetic
observations are not misclassified as daily holes. Synthetic
`source_frequencies` uses `ME` for a monthly referenced model and legacy
compatibility bucket `D` otherwise.

### Canonical trading calendar

After the signal price matrix is joined, Market Data retains each ticker's
windowed pre-join native index and emits `PriceData.trading_calendar`.

- Every model attempts to build the clean calendar. Definers are the union of
  the three ranked TAA ticker roles, minus the risk-free and inflation tickers.
  A definer is excluded when any declared segment in its recursive
  `TickerConfig` chain exactly matches a source-qualified
  `off_calendar_sources` token.
- The calendar is the sorted unique union of surviving definers' native dates,
  intersected with `prices.index`. Exclusion is deliberately whole-ticker and
  conservative: a declared segment excludes the ticker even if it contributes
  no row inside the current window.
- If no definer supplies dates, a calendar-safe benchmark supplies the fallback
  native index. This is the normal clean-calendar path for ASSET and PORTFOLIO,
  which have no ranked TAA roles.
- If the benchmark is also excluded or has no native dates, a model with any
  effective daily- or weekly-unit LBP, or an active daily/business-day/weekly
  period-loss screen, raises `TradingCalendarError` without
  aborting its batch. A model without a clean-calendar requirement receives the full
  `prices.index`, preserving its prior effective behavior when no safe calendar
  can be determined.

Threshold values with equal warmup and the same clean-calendar requirement
share assembled prices. An ME screen only affects the key if warmup grows.

Both the resolved clean-calendar requirement and `off_calendar_sources` are members of the
assembled-`PriceData` cache key. The gate remains behavior-determining because
it selects failure versus full-index fallback when no safe calendar exists;
retaining it prevents a cached M-only fallback from bypassing a D/W error.
Runtime `source_tickers` provenance is not used for
this feature; it lacks source qualification and can be absent for same-symbol
chains.

A missing file-backed `CSV` inflation ticker is caught narrowly and logged so
nominal execution can continue. If the same `(ticker, source)` is independently
required by a traded, universe, risk-free, or benchmark role, the exception still
propagates. The default CPI series is live FRED data, not a file. An empty FRED
response raises `ValueError` and fails fast.

---

## Logging Narrative

Market-data diagnostics follow the CLI's three verbosity tiers. At INFO,
`MarketData` reports the unique-ticker count and requested window, while
`Fetcher` reports each ticker's disk-cache outcome: hit, stale/refetch,
force-refresh, or no-cache/fetch. This is the useful load story shown by
`tassall --info`.

DEBUG adds the redundant per-ticker `processing ticker` line, source-registry
construction details, session-cache/cache-path internals, splice diagnostics,
and source-adapter fetch details. Coverage problems and unavailable configured
source credentials remain WARNING so they are visible at the quiet default.

The CLI resolves `cache_dir`, `cache.max_age_hours`, and `data_dir`
once from the optional CWD `tassall.toml`, then injects them through
`Orchestrator` into `Fetcher` and the CSV source constructor.
Market-data code does not discover or read application configuration itself;
user sources resolve their own data dirs (KEY convention above).

---

## Source Adapters and Registry

`build_registry()` in `__init__.py` constructs the source registry:

| Key      | Adapter                    | Requires                  |
|----------|----------------------------|---------------------------|
| `YF`     | `YFinanceSource`           | nothing                   |
| `TIINGO` | `TiingoSource`             | `TIINGO_API_KEY` env var  |
| `FRED`   | `FredApiSource`            | `FRED_API_KEY` env var    |
| `ND`     | `NorgateDataSource`        | optional `norgatedata` package, subscription, and running NDU app |
| `CSV`    | `CsvSource`                | `data_dir` (tracked root, default `data/`; files under `CSV/`) |
| `PV`, `LZP` | optional user-source adapters (`tassall_user_sources` package) | package installed; data dir `data/<KEY>` from CWD or `TASSALL_<KEY>_DIR` |

Missing API keys log a warning and omit the source (not an error). The PV and
LZP adapters live in the separately installed `tassall_user_sources` package;
`build_registry()` imports it optionally and calls its
`register_user_sources(registry)` - each source class declares its registry
KEY, which drives its CWD-relative data-dir default and env override, and the
Fetcher caches per key with no extra plumbing. Absence of the package means
those keys do not resolve (a `PV|...` token then fails fast). Registry keys
are **stable external contracts** (INI prefixes, cache directory names) —
never rename them.

`ND` reads the subscriber's local Norgate Data database through the optional
`norgatedata` package. `build_registry()` omits the source with a warning when
the package is absent; an installed package is detected and registered without
importing it or probing NDU. The package import and its import-time side effects
are deferred until the first ND fetch. Each fetch checks that NDU is running and
raises a runtime infrastructure error when it is not. A package `SystemExit`
caused by NDU dying during a fetch is converted to that same runtime error, and
a bare `ValueError` for an unknown symbol is converted to a ticker-specific
no-data error. Daily history is requested with no padding and Norgate's
TOTALRETURN adjustment. The adjusted `Close` supplies both canonical `close`
and `adj_close`; stock-only `Volume`, `Unadjusted Close`, and `Dividend`
columns are retained when available and filled with NaN when an instrument,
such as an index, does not provide them. Note the adjustment setting applies
to stocks only: index symbols are served as published, so `$SPX` is the
price-only index and total-return comparisons need Norgate's dedicated
total-return symbol (e.g. `$SPXTR`); verified empirically 2026-09-07
(`ND|$SPX` trails a SPY total-return run by roughly the dividend yield).

`FRED` uses explicit per-series handling. `DTB3` is a daily Treasury-bill discount
rate converted to a cumulative total-return index. `CPIAUCSL` and `CPIAUCNS` are
monthly published price-index levels passed directly through as `adj_close`, with
month-end labels and gaps carried forward on a complete monthly grid. Per-ticker
`frequency_for()` reports `"ME"` for the CPI series while the adapter's class-level
`source_frequency` remains `"D"` for DTB3. Unknown FRED series fail fast rather than
receiving an implicit conversion.

The default inflation reference is the inline chain
`FRED|CPIAUCSL>FRED|CPIAUCNS`: seasonally adjusted CPI from 1947 onward over a
ratio-adjusted non-seasonally-adjusted tail from 1913 through 1946. The chain is
inline because CPI has a fixed FRED head and the backfill registry stores only a
tail while taking the primary source from the consuming token. A FRED key and
network access are required for real metrics.

`CSV` loads our own **committed** return series from
`{data_dir}/CSV/{ticker}.csv` (header `date,return`; `return` = per-period
simple return, decimal). It synthesizes `adj_close` as `cumprod(1 + return)` —
the same technique as PV/LZP, but CSV-format and tracked in the repo (so
CSV-backed models run on a clean checkout). A file may be monthly or daily;
`CsvSource` infers the frequency from the median date spacing and reports it
per-ticker via `frequency_for()`. Consumers include `[SAVINGS]` and `[CD]`
(tracked rate histories) plus `[CHECKING]` and `[CASH]` (all-zero monthly
returns, producing flat indexes at 1.0). `CSV|CASH` is the literal 0% asset;
it is distinct from the PV money-market series `PV|CASHX`.
PV/LZP workbooks are exported without a stylesheet default style, so openpyxl
emits a benign `UserWarning: Workbook contains no default style` on every read.
Both adapters wrap their Excel reads in the package's
`quiet_openpyxl_default_style()`, which filters only that one message —
genuine openpyxl warnings still surface.

Each adapter extends `BaseSource` and declares:
- `source_frequency` — `"D"` (default) or `"ME"`; monthly-native adapters
  override. Monthly adapters get their index snapped to true calendar
  month-end by `BaseSource._normalize()` automatically — adapters must NOT
  do this themselves.
- `frequency_for(ticker)` — optional per-ticker override of `source_frequency`,
  for adapters that serve tickers of mixed frequency (e.g. `CSV`). Defaults
  to `source_frequency`; `MarketData` reads it (not the class attribute) when
  building `PriceData.source_frequencies`.
- `api_key_required` — bool, default `True`.
- `COLUMN_MAPPINGS` / `COLUMN_ORDER` — raw→canonical column normalization.
- `_fetch_raw(ticker)` — the only method a new adapter must implement.
- `source_name` — auto-derived from the class name (`YFinanceSource` → `"YFinance"`).

**Adding a source** = one adapter class + one `build_registry()` entry (or,
for user sources, a class with a `KEY` attribute added to
`tassall_user_sources.register_user_sources()`).

---

## Backfill Chains and Splicing

`Fetcher.fetch()` recurses through `TickerConfig.backfill`, then `splice()`
joins each pair:

- The primary series is authoritative for its own date range; the backfill
  fills only dates strictly before the primary begins.
- At the first overlapping date, the backfill's `adj_close` is scaled by
  `primary/backfill` ratio so the joined series is continuous in
  ratio-adjusted terms (same technique vendors use for split adjustments).
- When a monthly-native backfill enters a non-monthly chain, its calendar
  month-end index is relabeled to the last business day before splicing. This
  keeps each observation in its intended month during downstream `BME`
  resampling. Pure monthly chains retain calendar month-end dates.
- No overlap → plain concatenation with a logged warning (ratio can't anchor).
- The spliced frame keeps a `ticker` column carrying the actual source ticker
  per row — this feeds `PriceData.source_tickers`.

---

## Caching

Three levels:

- **Per-batch PriceData memo** - `MarketData` reuses the same assembled
  `PriceData` object when all assembly inputs match within one `run_batch`
  call. The structural key preserves the ordered `tickers`, possession,
  offensive, and defensive roles separately; recursively includes every
  `TickerConfig` field and backfill link; and includes risk-free, benchmark,
  inflation, start/end dates, `warmup_days`, trading frequency, and
  `trade_execution`.
  `Orchestrator.run_batch()` clears this memo before any run, including empty
  and failing batches, so no assembled object crosses a batch boundary.
  Entries are stored only after successful assembly; coverage and required-file
  failures never leave partial values. Consumers must treat the shared
  `PriceData` and all its frames and metadata containers as read-only, copying
  before any mutation.

- **Session cache** — in-memory per `Fetcher` instance, keyed
  `(source_key, ticker)`. In serial mode it remains Orchestrator-lifetime and
  is not cleared by the PriceData batch reset. In parallel mode each spawned
  worker has its own session cache; the shared disk-cache coordination below
  prevents duplicate successful population across workers.
- **Disk cache** — one CSV per ticker per source:
  `.tassall_cache/{SOURCE_KEY}/{ticker}.csv` (e.g.
  `.tassall_cache/TIINGO/VFINX.csv`).
  Stores the **full available history** (windowing happens later, in
  `MarketData`). Staleness by file mtime, default 12 hours
  (`max_cache_age_hours`). `CacheUtil.save()` writes through a unique temporary
  file in the destination directory and publishes it with atomic
  `os.replace()`. Lock-free readers therefore see either the complete old file
  or the complete replacement, never a partial CSV.
- **Parallel write coordination** - the Orchestrator creates one Manager-owned
  write lock per parallel `run_batch()` call and injects it through
  `MarketData.set_write_coordination()`. Session and fresh-disk reads stay
  lock-free. Only the cold, stale, or force-refresh path acquires the lock and
  then rechecks disk/shared state before fetching and saving. This gives at
  most one successful fetch-and-save per `(source, ticker)` per batch. A failed
  fetch or save records no completion, so a later run may retry. Manager proxy
  operations alone translate to `BatchInfrastructureError`; source and save
  exceptions remain ordinary per-run failures.
- `--force-refresh` bypasses the initial disk read. During a parallel batch, a
  Manager dictionary used as a set records successfully refreshed keys, so
  waiting workers load the first replacement instead of refreshing it again.
  The marker is scoped to one `run_batch()` invocation. Never writes to the
  CSV/user-source data roots (`data/CSV/`, `data/<KEY>`); the PriceData memo
  does not alter these Fetcher semantics.
- A very long parallel batch can cross a cache staleness threshold. A worker
  that already holds a session snapshot retains it, while another worker may
  refresh that key once for that staleness crossing.
- Indicator values are never cached — recomputation is cheap; cache
  invalidation would not be.

---

## Coverage Validation

`_check_coverage()` runs on every fetch, scoped to **model-universe tickers
only** (`Model.tickers` — the ASSET/PORTFOLIO traded list — plus possession +
offensive + defensive; the benchmark and risk-free are exempt), clipped to
`[start_date, end_date]`:

- **Trailing gaps** (data ends before the applicable horizon) are recorded on
  `PriceData.coverage_gaps`; the Orchestrator warns with the calendar-day lag
  and Excel highlights End Date. A closed run uses `model.end_date` as its
  horizon. An open run uses the latest last-valid date among checked universe
  tickers present in the price frame, excluding absent and no-valid tickers.
  This cross-ticker frontier suppresses end-date noise while retaining warnings
  for assets that lag their peers. A valid single-ticker open universe is its
  own frontier, and a uniformly stale feed is therefore clean by design.
  A trailing record on a closed membership segment with at least one valid row
  carries `membership_explained=True`; the Orchestrator logs that detail at
  INFO and includes it in the per-run membership-gap summary. Open membership
  segments and no-valid-row records remain unexplained per-ticker warnings.
  Leading selectability is computed from indicator scores by Simulation.
  (Summary-date `*` decoration is driven by the model-level effective window
  on `BacktestResult`, not by these per-ticker gaps — see
  `docs/layers/simulation.md`.)
- **No valid rows in the window** - one trailing gap is emitted, carrying the
  ticker's real data range when it has rows in the warmup region. Its
  `CoverageGap.window_end` remains `model.end_date`, including on an open run,
  because no frontier comparison occurs. Ordinary open-run lag records carry
  the frontier in `window_end`; closed-run records carry `model.end_date`. If
  no checked ticker has a valid row, no frontier is computed and only these
  no-valid records are returned. Configured tickers absent from the frame remain
  silently excluded.
- **Partial last rows** are recorded when the last canonical
  `trading_calendar` row splits checked ranked tickers into available and
  unavailable groups. Detection reads only `[model.start_date, anchor]`, so
  warmup and post-anchor outer-join rows cannot affect classification or gap
  bounds. Config-inactive tickers and synthetic MODEL columns are excluded;
  an existing trailing record takes precedence. Plain fetches emit after
  `_check_coverage()`. Composite assembly emits once at the outer seam for real
  ranked columns, while constituent runs own their synthetic inputs. A
  zero-availability partial ticker uses `model.start_date` for both data bounds.
  Uniformly fresh or uniformly stale fields are not partial.
- **Internal gaps** — a contiguous NaN run longer than 1.5× one trading period
  in calendar days raises `DataCoverageError`, aborting that model's run.
  Caught per-model in `Orchestrator.run_batch()` — batch continues.

Partial records retain checked-role first-occurrence order among themselves;
the combined gap list has no cross-type ordering contract. Monthly horizon
comparisons use year/month granularity, weekly comparisons use ISO year/week,
and daily/business-day comparisons use exact dates.

Inflation does not enter `_check_coverage()`. Analytics applies its separate,
nonfatal leading/trailing contract from `observation_bounds`; the FRED CPI adapter
provides every month between its published endpoints by carrying missing levels
forward before the two series are spliced.

---

## Frequency Compatibility (consumed by Orchestrator)

- `PriceData.source_frequencies` maps each ticker to its adapter's native
  frequency, built from the registry that `MarketData.__init__` receives
  (the Orchestrator always passes `self._registry`).
- `Orchestrator.validate_frequency_compatibility(prices, model)` runs
  immediately post-fetch, before any other layer: any `"ME"`-native execution ticker
  forces `trading_frequency="ME"` and all-`"M"` LBP units, else
  `FrequencyCompatibilityError` (caught per-model; batch continues).
  The inflation ticker is excluded only when its bare symbol is not
  independently used by a traded/universe/rf/benchmark role.
- For `next_close`, the same unchanged call site checks genuine per-ticker
  observations from one period before `start_date` through `end_date`. Fewer
  than two pre-end observations or a native gap strictly greater than 10
  calendar days raises `FrequencyCompatibilityError`; the message leads with
  the next_close-vs-data conflict and names the offending gap's dates and
  size (#205). The full-history first
  post-end proof must also be within 10 days of the last pre-end observation.
  Genuine data exhaustion waives only that tail proof and defers to Simulation's
  trailing clip; it does not waive the two-observation pre-end minimum.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there) plus decisions that
so far live only in code/spec docs:

- **`SOURCE|TICKER` token syntax** — `|` separates source from ticker because
  `:` was taken by date bounds.
- **`TickerConfig.source` resolved at parse time** — never None downstream;
  no fallback logic anywhere in this layer.
- **Short registry keys are stable external contracts** — they name INI
  prefixes and cache directories; renaming requires migrating both.
- **`source_frequency` lives on the adapter** — the adapter is the authority
  on its own data shape; not an INI flag, not runtime inference.
- **Month-end normalization centralized in `BaseSource._normalize()`** —
  true calendar month-end (not last business day), automatic for every
  monthly adapter, never re-implemented per adapter.
- **`validate_frequency_compatibility` lives on the Orchestrator** — only the
  Orchestrator holds both the fetched frequencies and the model config; this
  layer just supplies `source_frequencies`.
- **Availability mask built before general ffill** — NaN meaning must be
  captured before gap-filling. Interior foreign calendar-mismatch rows are
  selectively filled first, bounded by the ticker's non-NaN native span;
  leading/trailing foreign rows and native gaps remain NaN for the mask.
  `valid_from` / `valid_to` are then applied only to availability.
- **Splice = ratio adjustment at first overlap** — backfill tails are scaled,
  not pasted raw; primary data is never altered.
- **Backfill defaults via `configs/backfills.ini`** — inline `>` chains
  override the registry; a bare trailing `>` opts out entirely.
- **Coverage: warn on edges, fail on holes** — leading/trailing gaps degrade
  gracefully with flags; significant internal gaps (>1.5× period) are data
  corruption and abort the model run.
- **Coverage universe includes `Model.tickers`** (2026-07-19 GSG bugfix) —
  ASSET/PORTFOLIO traded tickers previously escaped the check entirely,
  letting an 8-year leading gap pass silently.
- **Full-history cache, window later** — the disk cache is window-agnostic so
  one cached file serves any model date range.

---

## Deferred / Future

### Point-in-time membership coverage (#199)

`TickerConfig.membership` is composed into the pre-fill availability mask.
Dates outside every inclusive membership window are unavailable. Coverage is
checked independently inside each canonicalized membership segment: absence
between segments is silent, while internal or trailing absence inside a
segment retains the normal error/warning behavior. A ticker can consequently
emit multiple trailing records. Partial-terminal detection considers only
members active at the canonical anchor, and only a trailing record whose
segment reaches that anchor suppresses a partial record. A historical segment
gap may therefore still yellow-highlight the model End Date in Excel.

Membership is part of the structural `PriceData` memo key so models with
different windows never share an availability result.

Closed membership segments with at least one valid price row mark their
trailing `CoverageGap` records as membership-explained. This identifies the
expected delisting-to-next-snapshot tail without hiding current-member feed
problems: open-ended segments never receive the flag, and a segment with no
valid rows stays unexplained. The Orchestrator routes explained per-ticker
detail to INFO and emits one WARNING summary with trailing and leading counts.

- **BYOD / BYOT** — user-supplied data/tickers; exclusively this layer's
  concern; credentials never in INI files; future user-supplied data rides
  the user-sources `data/<KEY>` convention (workspace-tracked, or untracked
  in-place).
- **Dynamic Universe Selection** — future layer above Market Data; would call
  this layer per rebalance period; interface here unchanged.
