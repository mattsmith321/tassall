# Canonical trading-day calendar for daily-unit LBP (#223)

**Type:** fix - daily-unit LBP momentum windows are miscounted because the
outer-joined price index contains rows from sources on non-NYSE calendars.
**Files:** `src/tassall/market_data/market_data.py`,
`src/tassall/contracts.py`, `src/tassall/indicators/lbp.py`,
`src/tassall/model_store/model_store.py`, `configs/defaults.ini`, tests, docs.
**Branch:** fix/daily-lbp-trading-calendar  (this PR closes #223)
**Status:** draft v1 (pre-Codex-review)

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

### Canonical calendar definition

`trading_calendar` is a `pd.DatetimeIndex`, a subset of `PriceData.prices.index`:

- **Definers** = the ranked risk-asset tickers, i.e. the union of
  `offensive_tickers`, `defensive_tickers`, and `possession_tickers`, **minus**
  the `risk_free_ticker` and the `inflation_ticker`.
- A definer is **dropped** if it ever drew a row from an off-calendar segment,
  i.e. `PriceData.source_tickers[ticker].isin(off_calendar_symbols).any()` is
  true. This is a whole-ticker exclusion (aggregate `.any()`), not per-row.
- `trading_calendar` = the sorted union of the surviving definers'
  `native_indices` (each ticker's genuine pre-join observation dates, already
  captured in the join method as a local and currently discarded).
- **Fallback:** if no definer survives (e.g. a single-asset gold model whose only
  risk asset carries an off-calendar segment), use the `benchmark_ticker`'s
  `native_indices`. The benchmark is always present.

Rationale for whole-ticker exclusion: it resolves the "mixed-calendar within one
ticker" open question by construction. `BIL` is dropped because it is the
risk-free (never a definer), so the calendar is never "BIL's dates"; `GLD` is
dropped the moment its `GC=F` segment appears. The only cost - a fully-clean
ticker that also carries one off-calendar segment contributes nothing to the
calendar - is harmless whenever any other NYSE equity is a definer (its clean
days are a subset of theirs), and the fallback covers the degenerate case.

When no source is on a foreign calendar, `trading_calendar` equals the full
index and the daily path is unchanged - clean all-equity models see no behavior
change.

### `off_calendar_sources` config (Decision B)

New optional `defaults.ini` parameter, space-separated `SOURCE|SYMBOL` tokens
(the backfills.ini chain syntax), matched against the per-row provenance symbol
recorded in `PriceData.source_tickers`. `source_tickers` stores the bare source
*symbol* (e.g. `DTB3`, `GC=F`), so matching normalizes each token to its symbol
(the part after `|`) and compares against those values; the `SOURCE|` prefix is
authoring documentation, matching is on the symbol. Seed the default with the two
confirmed offenders:

```
off_calendar_sources: FRED|DTB3 YF|GC=F
```

The risk-free and inflation series are excluded from calendar definition by
*role* regardless of this list; the list is specifically for **risk-asset**
tickers carrying a calendar-mismatched backfill segment.

### Placement and layer flow

- **Market Data** owns the calendar. It has the raw material the Indicator layer
  lacks: `native_indices` (from the join), `source_tickers` (per-row provenance),
  and the `Model` (ticker roles + `off_calendar_sources`). `MarketData.fetch()`
  builds `trading_calendar` and sets it on `PriceData`.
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

1. **Market Data + contract.** Return `native_indices` from the join method; add
   `trading_calendar: pd.DatetimeIndex` to `PriceData`
   (`contracts.py`); add a `_build_trading_calendar(...)` helper and populate the
   field in `fetch()`. When `off_calendar_sources` / `source_tickers` yield no
   exclusions and no foreign rows exist, the result equals the full index.
2. **Model Store + config.** Add `off_calendar_sources: list[str]` to `Model`
   (`contracts.py`), parse it in `_parse_core` via the existing
   `_parse_str_list_optional`, and seed `configs/defaults.ini`. It defaults to
   the empty list when the key is absent.
3. **Indicator.** Thread `trading_calendar` through `compute_lbp` into
   `_compute_period_perf`; implement the `unit == "D"` reindex above. Monthly
   branch untouched.
4. **Tests + docs** (below).

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

- **Injected-row immunity (core regression).** A fixture with a fabricated
  off-calendar source injecting a holiday/weekend row into an otherwise-clean
  equity set: assert the daily `pct_change(N)` window and the resulting monthly
  selection are identical to the same set without the injected row. This is the
  direct proof of the fix.
- **Month-end anchor.** Assert the daily-path month-end signal value equals the
  last genuine trading day's clean-window value, not a ffilled injected row's -
  proving the `ME`/`BME` subsumption.
- **Deflator has zero momentum influence.** Adding/removing the monthly
  `CPIAUCSL` column leaves every daily-unit LBP score and selection unchanged,
  while Analytics still resolves real returns from it.
- **`off_calendar_sources` exclusion.** A GLD-like definer whose chain includes an
  off-calendar segment is dropped from calendar definition; its inclusion no
  longer perturbs another asset's daily window.
- **Benchmark fallback.** A universe whose only risk asset is off-calendar-only
  yields `trading_calendar == benchmark native days`, and the run completes.
- **Monthly-path no-regress.** An 11-month-unit `TDM-PV-DailyLBP`-shaped model
  produces byte-identical scores before and after the change.
- **Clean-model no-op.** For an all-NYSE-equity model with no off-calendar
  sources, `trading_calendar` equals the full index and daily scores are
  unchanged.
- **Contract.** `trading_calendar` is a `DatetimeIndex`, is a subset of
  `prices.index`, and is sorted/unique.

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  calendar builder and the daily branch must stay within it (extract helpers).
- Layer boundaries: Market Data produces the calendar; the Indicator layer only
  consumes it. Do not compute calendars in the Indicator layer.
- `contracts.py` holds ALL dataclasses; add the field there, do not split.
- Monthly-unit path must not change.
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
  `_build_trading_calendar`, populate field in `fetch()`.
- `src/tassall/model_store/model_store.py` - parse `off_calendar_sources`.
- `src/tassall/indicators/lbp.py` - thread + use `trading_calendar` in the daily
  branch.
- `configs/defaults.ini` - seed `off_calendar_sources`.
- `tests/...` - the cases above (market_data, indicators, model_store).
- docs as listed.

## Deferred

- Per-row segment surgery (keep a ticker's clean rows, drop only its off-calendar
  rows). Whole-ticker exclusion + benchmark fallback is sufficient now.
- Whole-source `SOURCE|*` globs in `off_calendar_sources`; explicit symbols only.
- Non-US / foreign-exchange calendars.
- The trading-day-vs-calendar-day meaning of a daily `N`.
