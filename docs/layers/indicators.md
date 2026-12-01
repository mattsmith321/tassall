# Indicator Layer

**Pipeline position:** Consumes `PriceData` + `Model`, produces `IndicatorData`
**Status:** Built ✓
**Entry point:** `src/tassall/indicators/indicators.py` — `IndicatorLayer` class
**Output contract:** `IndicatorData` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-25

---

## Responsibility

Compute all configured indicators (currently LBP only) for all three
universes, apply the availability mask from `PriceData`, and return results
aligned to `trading_frequency`. This layer owns **all** resampling —
downstream layers (Signal, Decision, Allocation) never resample. All work is
on the full warmup window; truncation happens once, in Simulation.

**Invocation:** TAA strategies (`XDM`, `BAA`) call this layer via
`TAABaseStrategy`. Buy-and-hold strategies (`ASSET`, `PORTFOLIO`) bypass it
entirely and construct an empty stub `IndicatorData(by_universe={})`.

---

## Files

```
src/tassall/indicators/
    __init__.py
    indicators.py     ← IndicatorLayer entry point; mask + MultiIndex assembly
    lbp.py            ← compute_lbp() + frequency matrix, scope, tie-breaking
    period_return.py  ← compute_period_return() for the period-loss screen
    (drawdown.py)     ← reserved for DD-as-indicator; does not exist yet
```

---

## Offensive period return

A configured period-loss screen adds `(ticker, period_return)` to the offensive
frame. This derived field is independent of the user-selectable LBP indicator.
It samples the last delivered price in each occupied trading-frequency bucket
on the canonical calendar and compares consecutive closes with no additional
fill. An empty bucket has no close. A partially completed terminal bucket
uses its latest close. On B trading, weekend observations are excluded before
resampling so a Sunday price cannot revise Friday's return.

Market Data's forward-filled prices count, including pre-membership price
history. Align to the offensive score index, then apply availability at
decision time. A score-grid label that is a real trading period keeps its own
return, NaN included. A label with no trading period of its own (a holiday or
weekend label, or a terminal label created by a foreign price row) repeats the
last real period's return, because its scores are a repeat of that period too;
left blank it would pass every candidate and let a just-screened-out leader be
picked again. The calculation lives in
`period_return.py` because the LBP frequency and anchoring rules serve a
different purpose. It reads only signal prices through the requested end date.

## Contracts

### Input

- **`PriceData`** — defined in `contracts.py`; producing behavior in
  `market-data.md`. Properties this layer relies on: full warmup window
  included; daily (or ME-native) ffilled adj_close; pre-ffill availability
  semantics; `source_frequencies` has already passed the Orchestrator's
  compatibility check, so no invalid daily/monthly mix reaches this layer.
- **`Model`** — defined in `contracts.py`; hydration behavior in
  `model-store.md`. Fields read: `indicators`, `trading_frequency`,
  `taa_config` (per-universe `LbpConfig` via
  `model.indicator_config(universe, "LBP")`), the three universe ticker
  lists, and `risk_free_ticker` (scope resolution).

### Output

**`IndicatorData`** — canonical definition, frame shapes, access pattern,
and NaN semantics live in the class docstring in
`src/tassall/contracts.py`.

Producer notes beyond the class docs:
- A single `lbp_score` column serves both modes — PERF: higher = better;
  RANK: lower = better. Signal reads the direction from the model's
  `LbpConfig.weighting`, never from this contract.
- **Guardrail:** a TAA config missing `indicators: LBP` produces flat empty
  DataFrames here, which crash the Signal layer's `_extract_scores()` with
  `TypeError: Index must be a MultiIndex` — all TAA INI configs must
  declare `indicators: LBP`.

---

## Compute Pipeline — `IndicatorLayer.compute(prices, model)`

1. **Resolve effective source frequency** from
   `prices.source_frequencies`: all-`"ME"` → `"ME"`, else `"D"`. (Invalid
   mixes never reach this layer — the Orchestrator's
   `validate_frequency_compatibility` runs first.)
2. **Per universe** (`possession`, `offensive`, `defensive`):
   a. Resolve the universe's `LbpConfig` via
      `model.indicator_config(universe, "LBP")` →
      `TaaConfig.lbp(universe)` — per-universe overrides win over the
      model-level default (active feature).
   b. `compute_lbp()` — weighted momentum score per ticker (below).
   c. **Apply availability mask** — `PriceData.availability` is reindexed to
      trading dates via ffill; unavailable (date, ticker) cells become NaN.
      The Signal layer treats NaN as ineligible for ranking.
   d. Assemble `(ticker, indicator)` MultiIndex columns.
3. Return `IndicatorData`.

Possession ticker inheritance and LBP-config inheritance are deliberately
independent. When `model.possession_tickers` is empty, the POSSESSION scope uses
`model.offensive_tickers`; this is ticker inheritance only. Its LBP config still
resolves through `TaaConfig.lbp(POSSESSION)`, so an explicit `possession_lbp`
wins and otherwise `default_lbp` is used. `offensive_lbp` is never consulted for
the POSSESSION universe.

---

## LBP (Lookback Period) Indicator

Weighted momentum across one or more lookback periods, each with a `length`,
`unit` (`"M"` monthly, `"D"` daily, or `"W"` weekly),
and integer `weight` (weights sum to 100; divided by 100 inside
`compute_lbp()`). There is no fixed cap on the number of periods, and units
may be mixed within one LBP (e.g. `30D 60D 6M 250D`).

Per period: `pct_change` on the appropriate price series → (RANK mode) rank
across tickers → accumulate `weighted_perf` and `weighted_rank` running sums.
After all periods: PERF returns `weighted_perf`; RANK returns
`weighted_rank` after tie-breaking. One final
`resample(trading_frequency).last()` happens in `compute_lbp()` — nowhere else.

### Tie-breaking (RANK mode)

Lives in `lbp.py::_break_ranking_ties` — an Indicator-layer concern (part of
producing the correct score), never the Signal layer's. When two or more
tickers share the same minimum (best) weighted rank on a date, their values
are replaced by their raw rank from the **first** lookback period × its
weight. Tie-breaking operates on output tickers only (risk-free is filtered
out first).

---

## Frequency Matrix

`_compute_period_perf()` handles every (native, unit, trading) combination.
**Iron rule: it always returns a DataFrame with the same index as its input
prices — never resampled** — so mixed-unit periods can be accumulated
row-by-row without misalignment.

| native | unit | trading | approach |
|--------|------|---------|----------|
| ME | M | ME | `pct_change(N)` on ME-indexed prices (exact) |
| D  | M | ME | canonical rows → resample **BME** → `pct_change(N)` → calendar-anchor each bucket → reindex back via ffill |
| D  | M | W  | reindex to `PriceData.trading_calendar` → `pct_change(N × 21)` → reindex back via ffill (#232) |
| D  | D | ME/W | reindex to `PriceData.trading_calendar` → `pct_change(N)` → reindex back via ffill |
| D  | W | W-<day> | canonical rows → resample on the model's weekly alias → `pct_change(N)` → relabel each bucket to its last canonical row → reindex back via ffill |

- **Calendar-aware monthly buckets:** D/M/ME first sub-selects
  `PriceData.trading_calendar`, then forms BME buckets and computes monthly
  returns. Every bucket is relabeled from its pandas BME anchor to its last
  in-bucket canonical row before the result is forward-filled back to the full
  input index. This fixes both interior exchange-holiday anchors and incomplete
  terminal months. A column's `resample(...).last()` value can come from an
  earlier non-null row, but never from a row after the bucket anchor.
- **Why BME remains internal:** `ME` labels ordinary weekend month-ends on a
  date absent from a trading index. BME keeps those buckets on the preceding
  business weekday; the calendar relabel then handles exchange holidays that
  BME itself cannot recognize.
- **Foreign-row guard:** `PriceData.prices` remains an outer-joined runtime
  frame. A foreign weekend month-end can be assigned to the following BME
  bucket. A clean calendar excludes it before values are computed; in the
  full-index fallback, the target/BME same-month guard drops the cross-month
  bucket. Reindexing to the full price index still carries the true month's
  score onto the foreign row via ffill; the spurious bucket value does not land.
- **The ×21 approximation** (D/M/W — monthly-unit lookbacks under sub-monthly
  trading) is intended behavior, not a fallback — confirmed with the
  PortfolioVisualizer author (2019).
- **Canonical daily-unit rows:** D/D/ME and D/D/W first sub-select the common
  Market Data-owned `trading_calendar`, so `N` counts genuine ranked-risk-asset
  trading days rather than outer-join rows from deflators, risk-free series, or
  excluded backfill segments. The result is reindexed to the original price
  index with forward fill before ranking and accumulation. This preserves the
  same-index invariant for mixed-unit LBPs; an injected period-end row carries
  the last genuine trading day's value and cross-sectional rank. After all
  mixed-unit accumulation and tie-breaking, a configuration containing a daily
  or weekly unit is sub-selected to canonical rows before the final
  `resample(...).last()`, preventing a foreign weekend row from creating a
  spurious following weekly bucket. Monthly-only configurations do not take
  this sub-selection.
- **Anchor-free versus anchor-coupled units:** `D` counts raw trading-day shifts
  on the canonical calendar and is anchor-free. `M` and `W` are
  anchor-coupled: monthly terms use the BME grid, while weekly terms inherit
  the model's `W-MON` through `W-FRI` grid verbatim. A holiday-shortened week
  uses its last canonical close, so a Friday holiday anchors that week on
  Thursday. Weekly configurations require an explicit canonical calendar.

---

## Ticker Scope per Universe

| Universe   | Compute set                          | Output set |
|------------|--------------------------------------|------------|
| POSSESSION | risk_free + possession + offensive   | risk_free + (possession if non-empty, else offensive) |
| OFFENSIVE  | risk_free + possession + offensive   | offensive only |
| DEFENSIVE  | defensive                            | defensive only |

Risk-free appears in POSSESSION output because Gate 1 in `ABSOLUTE` mode
compares each candidate's score against the risk-free score. It is excluded
from OFFENSIVE and DEFENSIVE output (not ranked there).

---

## Errors and Debugging

- Unknown indicator name in `model.indicators` → `ValueError`
  (supported: `LBP`; `DD` is reserved).
- Unknown LBP unit → `ValueError` (`M`, `D`, and `W` are supported).
- All intermediate DataFrames (input prices, pre/post-mask scores, assembled
  output) log head/tail at DEBUG via `logging.getLogger("tassall.indicators")`
  — enable with the CLI `--debug` flag.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there) plus decisions that
so far live only in code comments:

- **MultiIndex `(ticker, indicator)` columns** — one DataFrame per universe
  scales to future indicators without schema changes; do not flatten.
- **This layer owns all resampling** — output is always at
  `trading_frequency`; downstream layers never resample.
- **`_compute_period_perf` returns the input index, always** — the
  same-index rule is what makes mixed-unit accumulation safe; the single
  final resample lives in `compute_lbp()`.
- **Calendar-aware BME values and anchors** - D/M/ME derives both bucket values
  and anchor dates from canonical rows. The all-bucket relabel supersedes #202's
  terminal-only mechanism while retaining its same-month foreign-row guard.
- **Weekly lookbacks inherit the rebalance anchor** - D/W/W-<day> forms weekly
  buckets from canonical rows with the model's trading alias and relabels each
  return to the last genuine row in its bucket.
- **Single `lbp_score` column for both modes** — Signal doesn't branch on
  mode internals, it just sorts in the direction `LbpConfig.weighting` says.
- **Tie-breaking is an Indicator concern (RANK mode)** — producing the
  correct score includes resolving ties; moved deliberately out of Signal.
- **×21 trading-days-per-month approximation for D/M/W** — intended,
  PV-author-confirmed; not a shortcut to revisit.
- **Availability mask applied after computation** — scores are computed on
  full data, then masked; keeps `pct_change` windows intact across
  availability boundaries.
- **Per-universe LBP overrides are active** — resolution happens via
  `TaaConfig.lbp(universe)`; this layer just asks for the universe's config.

---

## Deferred / Future

### Membership-model availability projection (#199)

For a TAA model carrying any membership windows, all Indicator decision
columns use one information date: availability at the last canonical
`PriceData.trading_calendar` row at or before each nominal score label. This
includes offensive members, explicit or derived possession assets, risk-free,
and defensive assets. Membership-free models retain the legacy ffill
projection verbatim on every column.

- **DD as indicator** — asset-level drawdown as a ranking/threshold
  indicator; `drawdown.py` reserved; `_validate_lbp_indicators()` accepts
  only `"LBP"` today. Do not implement without explicit instruction.
- **Drawdown rolling window** — arrives with DD-as-indicator.
