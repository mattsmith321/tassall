# Canonical trading-day calendar for daily-unit LBP (#223)

**Type:** fix - daily-unit LBP momentum windows are miscounted because the
outer-joined price index contains rows from sources on non-NYSE calendars.
**Files:** `src/tassall/market_data/market_data.py`,
`src/tassall/contracts.py`, `src/tassall/indicators/lbp.py`,
`src/tassall/indicators/indicators.py`,
`src/tassall/model_store/model_store.py`, `configs/defaults.ini`, tests, docs.
**Branch:** fix/daily-lbp-trading-calendar  (this PR closes #223)
**Status:** GO v5 (approved for implementation, Codex review #4)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Daily-unit LBP is `pct_change(N)` over `PriceData.prices`, whose index is the
outer join of every fetched source's dates. Sources on a non-NYSE calendar (the
month-end `CPIAUCSL` deflator, the pre-2007 `FRED|DTB3` risk-free backfill,
futures backfills like `GLD > YF|GC=F`) inject rows on which the traded equities
are forward-filled. Because `pct_change` counts rows, any window straddling an
injected row reaches back one fewer genuine trading day, and the
`resample("ME").last()` anchor can land on an injected row. On `TDM-PV-DailyLBP`
this changes the offensive `SPY`-vs-`VEU` pick in 10 of 344 months and opens a
~0.40% CAGR gap versus PortfolioVisualizer that is absent at monthly-unit
lookbacks.

Fix: compute daily-unit momentum over a **canonical trading-day calendar** built
from the genuine trading days of the ranked risk assets, so calendar-mismatched
source rows can neither add nor remove days from a momentum window. A reporting
deflator and a backfill source's publication calendar must have zero influence on
equity momentum signals.

## Scope

In scope:
- A canonical trading-day calendar computed in the Market Data layer and exposed
  on `PriceData`.
- Daily-unit LBP (`unit == "D"`) computed over that calendar.
- A `defaults.ini` `off_calendar_sources` parameter to exclude
  calendar-mismatched backfill segments from *defining* the calendar.
- Regression coverage and doc updates.

Out of scope (see Deferred):
- Non-US / foreign-exchange trading calendars.
- The trading-day-vs-calendar-day *meaning* of a daily `N` (a separate question).
- Risk-free proxy value differences (CASHX vs BIL).
- Per-row segment surgery (keeping a single ticker's clean rows while dropping its
  off-calendar rows) and whole-source `SOURCE|*` globs.
- Any change to the monthly-unit path.

## Design

### When the calendar is built (gate)

The constrained calendar and its fail-fast are built **only when the model has
an effective daily-unit LBP** - i.e. some universe's resolved `LbpConfig.units`
contains `"D"` (`any("D" in model.taa_config.lbp(u).units for u in Universe)`,
false when `taa_config is None`). Otherwise - a non-TAA strategy (ASSET,
PORTFOLIO) or a monthly-only TAA model - `trading_calendar` is set to the **full
`prices.index`** (benign; never consumed by the monthly or buy-and-hold paths)
and **no fail-fast is possible**. This preserves the no-change boundary: a model
with an off-calendar benchmark and no daily LBP must behave exactly as today.

The gate MUST be a single extracted predicate (e.g. `_has_daily_lbp(model)`)
called by BOTH `_build_trading_calendar` and `_pricedata_key`, so the calendar
construction and the cache key can never disagree about whether the gate is on.

### Canonical calendar definition

When the gate is on, `trading_calendar` is a `pd.DatetimeIndex`, a subset of
`PriceData.prices.index`:

- **Definers** = the ranked risk-asset tickers, i.e. the union of
  `offensive_tickers`, `defensive_tickers`, and `possession_tickers`, **minus**
  the `risk_free_ticker` and the `inflation_ticker`.
- A definer is **dropped** if it is **off-calendar** (below). This is a
  whole-ticker exclusion, not per-row.
- `trading_calendar` = the sorted, unique union of the surviving definers'
  `native_indices` (each ticker's genuine pre-join observation dates, already
  captured in the join method as a local and currently discarded).
- **Fallback (safe):** if no definer survives, use the `benchmark_ticker`'s
  `native_indices` **only if the benchmark is itself calendar-safe** (not
  off-calendar by the same test). If the benchmark is also off-calendar (e.g. it
  is the sole excluded risk asset, or carries its own off-calendar chain),
  **fail fast** by raising `TradingCalendarError(ValueError)` - a new Market
  Data-owned error (the existing `FrequencyCompatibilityError` lives in
  `orchestrator.py`, which already imports Market Data, so reusing it would be a
  circular import). Message: no clean trading calendar could be determined for
  daily-unit LBP; add a clean-calendar asset or adjust `off_calendar_sources`.
  It is isolated per model in serial and parallel batches (`_run_one_spec`
  catches ordinary `Exception` into a failed summary record; only
  `BatchInfrastructureError` escapes). This branch is reachable only under the
  daily-LBP gate above; silently using a polluted calendar is not acceptable for
  a correctness fix.

**Off-calendar test (chain-based, source-qualified).** A ticker is off-calendar
if any segment of its resolved `TickerConfig` chain matches an
`off_calendar_sources` token. Walk `config` and its recursive `config.backfill`;
each segment is the pair `(config.source, config.ticker)`. This is determined
**statically from the Model**, not from the runtime `source_tickers` frame -
which is why it is reliable where `source_tickers` is not: it distinguishes
`YF|X` from `FRED|X` (source-qualified), it works when `source_tickers` is
`None` (all provenance equals the canonical name), and it catches a directly
configured off-calendar **primary** (the head segment is a chain segment too).
The `source_tickers` frame is not consulted by this feature.

This test is intentionally **conservative**: it excludes a definer whenever its
chain *declares* an off-calendar segment, even if that segment contributed no
rows inside the requested window. That is a deliberate whole-ticker rule (not a
claim that the segment actually injected a row in-window), and it can trigger the
fallback for a model whose off-calendar segment lies entirely outside its dates.

Rationale for whole-ticker exclusion: it resolves the "mixed-calendar within one
ticker" concern by construction. `BIL` is dropped because it is the risk-free
(never a definer), so the calendar is never "BIL's dates"; `GLD` is dropped
because its chain contains `YF|GC=F`. The only cost - a fully-clean ticker that
also carries one off-calendar segment contributes nothing to the calendar - is
harmless whenever any other NYSE equity is a definer (its clean days are a subset
of theirs), and the safe fallback covers the degenerate case.

When no definer is off-calendar and no source injects foreign rows,
`trading_calendar` equals the full index and the daily path is unchanged - clean
all-equity models see no behavior change.

### `off_calendar_sources` config (Decision B)

New optional `defaults.ini` parameter, space-separated `SOURCE|SYMBOL` tokens
(the backfills.ini chain syntax). Each token is matched **exactly** against a
chain segment's `(source, ticker)` pair - the token's part before `|` is the
source registry key, the part after is the ticker symbol. Because matching is
source-qualified against the static chain, `YF|GC=F` and `FRED|DTB3` are
distinct and a bare symbol is not accepted (a token without `|` is a config
error). Seed the default with the two confirmed offenders:

```
off_calendar_sources: FRED|DTB3 YF|GC=F
```

Parsed via `_parse_str_list_optional`, normalized to `[]` when the key is absent
(the helper returns `list[str] | None`), so `Model.off_calendar_sources` always
honors its empty-list default. The helper only splits on whitespace, so the Model
Store parse gate must **validate each token's shape**: exactly one `|` with a
non-empty source and a non-empty symbol on each side; anything else raises a
`ModelError` at parse time (a bare symbol is rejected, not silently accepted).

The risk-free and inflation series are excluded from calendar definition by
*role* regardless of this list; the list is specifically for **risk-asset**
tickers carrying a calendar-mismatched chain segment.

### Batch cache key

`trading_calendar` is part of assembled `PriceData`, so every determinant of it
MUST be in `_pricedata_key` / `PriceDataKey` in `market_data.py`, or the
per-batch `PriceData` memo (reused across models with identical
roles/dates/frequencies/execution) will leak one model's calendar into another.
Two elements are missing today:

1. **`tuple(model.off_calendar_sources)`** - the exclusion list changes which
   definers survive.
2. **The resolved daily-LBP gate boolean** - `warmup_days` does NOT encode it:
   a `30D` term and a `1M` term can both derive the same 62-day warmup, so two
   otherwise-identical models (one with an effective daily unit -> constrained
   calendar, one monthly-only -> full index) would collide on the current key and
   leak one calendar into the other, either bypassing the fix or regressing the
   monthly-only model. Add the same boolean the builder gates on
   (`any("D" in taa_config.lbp(u).units ...)`).

Add both to the key tuple and extend the `PriceDataKey` annotation.

### Placement and layer flow

- **Market Data** owns the calendar. It has the raw material the Indicator layer
  lacks: `native_indices` (from the join) for the actual trading days, and the
  `Model` for both ticker roles and the source-qualified `TickerConfig` chains
  the off-calendar test walks (plus `off_calendar_sources`). `MarketData.fetch()`
  builds `trading_calendar` and sets it on `PriceData`. The runtime
  `source_tickers` frame is not used by this feature.
- **Indicator** consumes `PriceData.trading_calendar`. Only the `unit == "D"`
  branch of `_compute_period_perf` uses it (see below). The monthly-unit path is
  byte-for-byte unchanged; it must not regress (11-month `TDM-PV-DailyLBP`
  matches PV exactly today).

### Daily-unit computation, preserving the same-index invariant

`_compute_period_perf`'s contract is that it always returns a frame on the SAME
index as its input `prices`, so mixed-unit LBPs (e.g. `30D 6M`) accumulate
row-by-row. The daily branch must keep that invariant while computing on the
clean calendar:

```python
elif unit == "D":
    clean = prices.reindex(trading_calendar)          # genuine trading days only
    perf = clean.pct_change(periods=length)           # N genuine trading days
    return perf.reindex(prices.index, method="ffill") # back to input index
```

`trading_calendar` is a subset of `prices.index`, so the first `reindex` is a
pure sub-selection. Computing `pct_change` on it means `N` counts `N` genuine
trading days. Reindexing back via ffill restores the input index for
accumulation and the caller's single terminal `resample(...).last()`. On the
month-end (or W-FRI) anchor row, the value is the last genuine trading day's
clean-window return, and the cross-sectional rank on that row is the rank of the
last-genuine-day returns - identical alignment across tickers because all share
one `trading_calendar`. This is what subsumes the `ME`-vs-`BME` anchor concern:
no injected row can carry a distinct value, because every ticker is ffilled from
the same clean calendar.

`trading_calendar` must be threaded through `compute_lbp` into
`_compute_period_perf` (new argument).

### DECISIONS.md

Add a dated addendum: "Daily-unit LBP momentum is computed over a canonical
trading-day calendar (union of ranked risk-asset native days, excluding
risk-free / reference / off-calendar-segment tickers)." It complements, and does
not supersede, the existing monthly-path BME decision (that governs monthly-unit
calendar-month boundaries; this governs daily-unit row counting).

## Implementation

Land in tiers, each independently green:

1. **Model Store + config.** Add `off_calendar_sources: list[str]` to `Model`
   (`contracts.py`, `field(default_factory=list)`), parse it in `_parse_core`
   via `_parse_str_list_optional` normalized with `or []`, validate each token's
   `SOURCE|SYMBOL` shape (raise `ModelError` otherwise), and seed
   `configs/defaults.ini`. Absent key -> `[]`.
2. **Market Data + contract + cache key.** Add `TradingCalendarError(ValueError)`
   in `market_data.py`. Return `native_indices` from the join method; add
   `trading_calendar: pd.DatetimeIndex` to `PriceData` (`contracts.py`); add a
   `_build_trading_calendar(...)` helper (the daily-LBP gate, chain-based
   off-calendar test, union of surviving definers, safe benchmark fallback /
   fail-fast) and populate the field in `fetch()`; add BOTH
   `tuple(model.off_calendar_sources)` and the resolved daily-LBP gate boolean to
   `_pricedata_key` and extend `PriceDataKey`. Gate off (no daily-unit LBP) or no
   off-calendar definer with no foreign rows -> result equals the full index.
   Export `TradingCalendarError` from `tassall.market_data.__init__` alongside
   `DataCoverageError` (the package's public-error pattern).
3. **Indicator.** Thread `trading_calendar` from `Indicator.compute`
   (`indicators.py`) through `compute_lbp` into `_compute_period_perf`; implement
   the `unit == "D"` reindex above. The `unit == "M"` branch takes the argument
   but ignores it (behaviorally unchanged).
4. **Tests + docs** (below).

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

- **Injected-row immunity (core regression).** A fixture with a fabricated
  off-calendar source injecting a holiday/weekend row into an otherwise-clean
  equity set: assert the daily `pct_change(N)` window and the resulting monthly
  selection are identical to the same set without the injected row. Direct proof
  of the fix.
- **Month-end anchor.** Assert the daily-path month-end signal value equals the
  last genuine trading day's clean-window value, not a ffilled injected row's -
  proving the `ME`/`BME` subsumption.
- **Deflator has zero momentum influence.** Adding/removing the monthly
  `CPIAUCSL` column leaves every daily-unit LBP score and selection unchanged,
  while Analytics still resolves real returns from it.
- **`off_calendar_sources` exclusion (source-qualified).** A GLD-like definer
  whose chain includes `YF|GC=F` is dropped from calendar definition; its
  inclusion no longer perturbs another asset's daily window.
- **Source-qualified collision.** Two tickers sharing a symbol across different
  sources are matched independently: `YF|GC=F` in the list excludes the futures
  chain but leaves an unrelated `<other>|GC=F` untouched, and a bare-symbol match
  never fires.
- **Absent-provenance / off-calendar primary.** A definer whose off-calendar
  segment yields no `source_tickers` frame (e.g. a same-symbol backfill, or a
  directly configured off-calendar primary) is still detected via the chain,
  proving the feature does not depend on `source_tickers`.
- **Safe fallback + fail-fast (daily-LBP model).** (a) Sole risk asset
  off-calendar but a calendar-safe benchmark -> `trading_calendar == benchmark
  native days`, run completes. (b) Benchmark is the same as the sole excluded
  definer, or is itself off-calendar -> the run raises `TradingCalendarError`,
  not a polluted calendar.
- **Gate: no fail-fast without a daily-unit LBP.** A non-TAA model (ASSET /
  PORTFOLIO) and a monthly-only TAA model, each with an off-calendar benchmark
  and no safe definer, both complete unchanged with `trading_calendar ==
  prices.index` - no `TradingCalendarError`. This pins the no-change boundary.
- **Config token-shape error.** An `off_calendar_sources` token without a valid
  single `SOURCE|SYMBOL` shape (bare symbol, empty side, extra `|`) raises
  `ModelError` at parse time.
- **Monthly-path no-regress (concrete oracle).** Assert the `unit == "M"` branch
  produces **identical** output under two materially-different `trading_calendar`
  arguments (proving it ignores the argument), AND add fixed expected values for
  an 11-month monthly model to pin the pre-change result (there are no existing
  11-month PV-shaped fixtures in `test_lbp.py` to reuse). The equality test alone
  does not pin the monthly numbers.
- **Cache-key determinant (exclusion list).** Two models identical except for
  `off_calendar_sources` produce distinct `_pricedata_key` values and do not
  share a memoized `PriceData` (extend the existing per-determinant cache-miss
  regression).
- **Cache-key determinant (daily-LBP gate, equal-warmup collision).** A daily
  model (e.g. `30D`) and a monthly model (e.g. `1M`) constructed to share an
  identical `warmup_days` (and otherwise identical roles/dates/frequency/
  execution/`off_calendar_sources`) produce distinct keys and do NOT share a
  memoized `PriceData`. Assert in BOTH run orders that each keeps its own
  `trading_calendar` (constrained vs full index) - the daily model is not served
  the monthly full-index calendar and vice versa.
- **Config default.** A genuinely absent `off_calendar_sources` key yields
  `Model.off_calendar_sources == []` (test the absent key, not only the seeded
  repository default).
- **Clean-model no-op.** For an all-NYSE-equity model with no off-calendar
  definers, `trading_calendar` equals the full index and daily scores are
  unchanged.
- **Contract.** `trading_calendar` is a `DatetimeIndex`, a subset of
  `prices.index`, sorted and unique.

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  calendar builder, the chain-walk off-calendar test, and the daily branch must
  stay within it (extract helpers).
- Layer boundaries: Market Data produces the calendar; the Indicator layer only
  consumes it. Do not compute calendars in the Indicator layer.
- `contracts.py` holds ALL dataclasses; add both fields there, do not split.
- Monthly-unit path must not change.
- The fail-fast fallback raises `TradingCalendarError(ValueError)`, a new Market
  Data-owned error (NOT `FrequencyCompatibilityError`, which lives in
  `orchestrator.py` and would be a circular import). `_run_one_spec` catches it
  as an ordinary `Exception` into a per-model failed record; only
  `BatchInfrastructureError` escapes, so a batch is not aborted.
- Analytics must retain access to the inflation series.
- Plain hyphens, no em-dashes, in prose/comments/logs.

## Docs

Update on close:
- `docs/layers/market-data.md` - the `trading_calendar` field and its
  construction (definers, exclusions, fallback).
- `docs/layers/indicators.md` - daily-unit computation over `trading_calendar`
  and the same-index reindex; note the frequency matrix rows affected (D/D/ME,
  D/D/W).
- `docs/MODEL-CONFIG.md` - the `off_calendar_sources` field.
- `docs/DECISIONS.md` - the dated addendum above.
- `configs/defaults.ini` - a brief comment on the seeded value.

## Files

- `src/tassall/contracts.py` - `PriceData.trading_calendar`,
  `Model.off_calendar_sources`.
- `src/tassall/market_data/market_data.py` - return `native_indices`,
  `_build_trading_calendar` (chain-walk off-calendar test + safe fallback),
  populate field in `fetch()`, `TradingCalendarError`, add
  `off_calendar_sources` + the daily-LBP gate boolean to `_pricedata_key` /
  `PriceDataKey`.
- `src/tassall/market_data/__init__.py` - export `TradingCalendarError`.
- `src/tassall/model_store/model_store.py` - parse `off_calendar_sources`
  (`or []`).
- `src/tassall/indicators/indicators.py` - pass `prices.trading_calendar` into
  `compute_lbp` from `Indicator.compute`.
- `src/tassall/indicators/lbp.py` - thread + use `trading_calendar` in the daily
  branch; monthly branch ignores it.
- `configs/defaults.ini` - seed `off_calendar_sources`.
- `tests/...` - the cases above (market_data, indicators, model_store).
- docs as listed.

## Deferred

- Per-row segment surgery (keep a ticker's clean rows, drop only its off-calendar
  rows). Whole-ticker exclusion + safe benchmark fallback is sufficient now.
- Whole-source `SOURCE|*` globs in `off_calendar_sources`; exact `SOURCE|SYMBOL`
  tokens only.
- Non-US / foreign-exchange calendars.
- The trading-day-vs-calendar-day meaning of a daily `N`.
