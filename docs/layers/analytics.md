# Analytics Layer

**Pipeline position:** Consumes per-run results and completed batch records;
produces `MetricsResult` and batch Scores
**Status:** Built ✓ — PV-verified for TDM
**Entry points:** `src/tassall/analytics/analytics.py` — `AnalyticsLayer` class;
`src/tassall/analytics/batch.py` — `compute_batch_scores()`
**Output contracts:** `MetricsResult`; batch-scoped `RunSummaryRecord.score`
(defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-09-22

---

## Responsibility

"The Scoreboard": compute every performance metric from simulation results —
the model portfolio, the benchmark, per-universe hypotheticals, per-asset
buy-and-hold series, and held-period allocation stats. Zero I/O, zero side
effects, no mutation of upstream contracts. **All** computation the
Presentation layer needs happens here — if something must be calculated to
render it, it belongs in this layer.

**Per-run invocation:** called once per run by the Orchestrator
(`compute(result, config, run_context, sleeves=sleeves)`), after `strategy.run()` returns.
For every strategy family, performance metrics use the unified frames on
`BacktestResult`. Monthly blend signals also use the supplied sleeve runs.

**Batch invocation:** after every success/failure record has been assembled,
the Orchestrator calls `compute_batch_scores(records)` once and stores the
aligned results on `RunSummaryRecord.score` before any summary workbook or API
return. The helper is pure and never mutates its input records.

---

## Files

```
src/tassall/analytics/
    __init__.py   ← exports AnalyticsLayer + compute_batch_scores
    analytics.py    ← AnalyticsLayer.compute() + all metric helpers
    batch.py        ← pure batch-level composite rank helper
```

---

## Contracts

### Input

All types defined in `contracts.py`; producing behavior in each layer's doc.

- **`BacktestResult`** (behavior: `simulation.md`). Properties relied on:
  `portfolio_value` / `period_returns` (live index, NaN-free model
  series); the unified frames' column keys and NaN policy (benchmark
  column read directly — this layer no longer compounds a benchmark
  itself); required `rf_period_returns`, already sampled by Simulation on the
  model's execution basis; `price_data.prices` for inflation period returns;
  `price_data.observation_bounds` for genuine CPI coverage;
  `allocations.chosen_assets` / `allocations.possession` for held-period
  masking, and `allocations.weights` for trading activity.
- **`Model`** (hydration behavior: `model-store.md`). Fields read:
  `trading_frequency` (annualisation), `start_balance`,
  `benchmark_ticker`, `inflation_ticker`, `name`, and the universe ticker
  lists (allocation-stats ordering).
- **`RunContext`** — execution metadata built by the Orchestrator; threaded
  onto every `MetricsResult` so Presentation can name files and stamp
  output. `None` (tests) synthesises a minimal fallback.
- **`list[RunSummaryRecord]`** (batch helper only) — the complete batch
  population assembled by the Orchestrator, including failed rows.

### Output

This layer produces per-run metric contracts plus batch Scores. Canonical
definitions, full field lists, and semantics live in their docstrings in
`src/tassall/contracts.py`:

- **`MetricsResult`** — the complete metrics set, including the nested
  `universe_metrics` / `asset_metrics` / `allocation_stats` /
  `benchmark_metrics` results and the optional top-level `trades_report`.
  All return metrics are decimal floats
  (0.10 = 10%); `max_drawdown` is stored negative.
  `real_end_balance` and `real_cagr` are Fisher-equivalent reference metrics
  computed from nominal and CPI endpoint growth; `annual_inflation` is the
  precomputed calendar-year series used by Presentation. A normal
  up-to-two-CPI-month publication lag remains finite; broken or
  at-least-three-month-stale coverage leaves the real pair as `NaN`.
  Top-level semantic single-held-asset models also carry `trade_count`,
  `annualized_turnover`, and `average_turnover_per_period`; unsupported and
  nested results retain `None`.
  `active_period_returns` and `active_annual_returns` provide the full
  tab-versus-benchmark series used by Presentation. Both are `None` for the
  benchmark result, the benchmark ticker's asset entry, and any tab with no
  shared benchmark periods.
  Both the model and benchmark carry up to ten ranked drawdown episodes and,
  for month-end models, one rolling-return series and summary per full window
  (an empty tuple when none fits). Other frequencies have no rolling field
  value. Only the model carries the three up/down market rows. Universe and
  asset results retain the default `None` for all three fields.
- **`AllocationStats`** — held-period selection statistics.
- **Batch Scores** — a list aligned with the input records. Each finite Score
  is the sum of descending competition ranks for CAGR, Sortino, and UPI.
  Failed/non-finite metric values are omitted per metric; a record needs all
  three ranks to receive a Score. Scores are valid only for that exact batch
  population and are stored by the Orchestrator on `RunSummaryRecord.score`.

Producer behavior for `allocation_stats` (held-period masking):
- assets mask on `chosen_assets` containing the ticker in any slot —
  already shift-corrected, so `chosen_assets[t]` aligns with period-`t`
  returns; no re-lagging here;
- universes mask on `possession == "offensive"/"defensive"`;
- dict ordering: possession → offensive → defensive tickers, then universe
  keys, deduplicated at first occurrence. Feeds the Metrics sheet's
  allocation table.

Producer behavior for `trades_report`:
- populated only for TAA runs whose signal pipeline ran, with
  `trading_frequency == "ME"`; all nested benchmark, universe, and asset
  `MetricsResult` objects keep the default `None`;
- holding episodes are maximal runs of the same shifted possession and
  canonical per-ticker weight allocation from every filled
  `allocations.chosen_assets` slot, reindexed to `period_returns.index`.
  Comparison uses exact rational weights, so rank reshuffles and
  weight-preserving duplicate-slot reshaping do not break continuity; any
  possession or per-ticker weight change does. A NaN possession or all-empty
  slot row is excluded and breaks continuity, while sparse slot rows and the
  configured risk-free holding symbol remain valid;
- `ModelTrade.assets` records distinct tickers in first-appearance slot order,
  with parallel aggregate `weights` (`k / n_filled` for a ticker occupying `k`
  slots). Since #337, loaded and overridden models select distinct tickers
  per sleeve. Trades still aggregate directly supplied slots using the same
  k/n rule as Allocation;
- model and benchmark returns compound over the complete episode. Any missing
  benchmark period makes both benchmark and excess return NaN;
- the final currently held episode is partial if its last live period ends
  after the earlier of the requested end date and the local report date.
  This also covers a `signal_close` run with an explicit future end date.
  An open `next_close` episode can remain partial at month-end when its
  return is still marked at the latest signal close. A clipped historical
  run whose last booked period has finished retains that period's return.
- the forward-looking stance and selected assets come from terminal
  `DecisionData`, with distinct tickers and aggregate weights carried in
  parallel tuples. Terminal LBP scores are display context only. In BREADTH
  mode, the positive count uses exactly Signal's configured possession-asset
  set, including an explicitly listed risk-free ticker.
- The report site's `ModelTradesReport.signals` contains the final and
  provisional monthly decisions. Analytics caps the requested end date at the
  run's local date. A decision period finishes on its last calendar day. Only
  labels up to the end of the as-of month qualify. On a finished period the
  last eligible decision is final and the next card has no row. During an
  unfinished period the previous decision is final if present. Simulation
  may have clipped the live returns before these decisions.
- Each `PeriodSignal` reads holdings, overrides, selection scores and
  possession winners at its own label. Its price stamp is the last canonical
  calendar date in that month. Partial gaps are matched by their price
  anchor. A missing universe row contributes no table. Analytics supplies
  best-first places, selection marks, breadth facts and the flags for an
  upcoming period or a price stamp ahead of the run date. Only an open run
  can have an upcoming period: a run pinned to a past end date has no later
  decision because it stops there, not because the next month has yet to
  begin.
- `CurrentModelSignal.awaiting` preserves partial-gap ticker order from Market
  Data. A non-empty list marks the terminal stance and selected assets as having
  been computed from a partial ranked field. The selected assets remain stored
  so Presentation can show truthful score context without declaring them as the
  pick.

Producer behavior for trading activity:
- the semantic gate admits every `ASSET` model, plus TAA models with
  `max_asset_slots == 1`; multi-asset TAA and `PORTFOLIO` models remain unset even
  when their realized weights happen to drift;
- weights are aligned to the live `period_returns.index`. One-way turnover for
  each consecutive, fully observed pair is `sum(abs(weight.diff())) / 2`;
  the first row and both pairs adjacent to an internal NaN row are excluded;
- `trade_count` counts turnover strictly greater than `1e-9`. Average turnover
  uses every valid pair, including zero-change pairs, and annualized turnover is
  that average multiplied by the model's periods per year. With no valid pair,
  all three supported-model values are genuine zeros.

---

### Monthly blend signals

The Orchestrator passes the MODEL ticker runs it already used to assemble
the portfolio's prices via the optional keyword `sleeves`. Analytics keeps
only the resulting `BlendSignals` on the top-level metrics. Each row keeps
its configured order and target weight. A plain holding, ASSET or fixed
PORTFOLIO is fixed. A monthly tactical sleeve passing the trades-report
gate is a signal sleeve. Other tactical or unavailable sleeves have no
signal view. A benchmark-only reference contributes no row.

On a monthly PORTFOLIO with at least one signal sleeve, the as-of month is
final on its last calendar day. Earlier in the month, the preceding month
is final. The next month after final is the current card. Each card takes
only a started tactical signal whose period label matches its own. A shared
price date appears when all matching signals carry that date. A price stamp
ahead of the as-of date also suppresses the current card's shared date.

Every `BlendSignals` carries a `BlendAllocation` in its `allocation` field
(#370): the shares behind the report's allocation calculator, or one reason
the card is blocked. The balance month is `final_end` and the target month is
`final_target`.
The calculator on each blend report reads the held decision one monthly label
before the balance month and the target decision at the balance label.
It uses the host's closing sleeve weights for Expected % and to divide each
shared balance between its owners. An unchanged sleeve retains each fund.
A changed sleeve pools its share and distributes it by its new holdings.
Rebalanced targets use configured sleeve weights. Next-close returns and
within-month drift of a multi-fund sleeve make the closing estimates approximate.
The price day comes only from included tactical signals.

A negative weight, membership portfolio, unusable closing weights or missing
target-month schedule blocks the calculator. Zero-weight sleeves contribute
no funds or decision checks. The host still needs every constituent live.
A missing run, portfolio sleeve, unsupported tactical cadence, pending prices,
missing stance or empty holdings also blocks the entire calculation. Analytics
publishes the first reason in that order, with the affected sleeve and month.

## Compute pipeline for `AnalyticsLayer.compute(result, model, run_context, *, sleeves=())`

1. **Annualisation factor** from `trading_frequency`
   (ME/MS → 12, W-* → 52, Q/QS → 4, D/B → 252; unknown → `ValueError`).
2. **Risk-free period returns** — consume `BacktestResult.rf_period_returns`
   and align it to the portfolio index. Simulation owns execution sampling;
   Analytics performs no risk-free resample and imports no Simulation helper.
   Any NaN after alignment raises `ValueError` with the missing-period count and
   first/last missing dates; the full missing-date list is logged at DEBUG.
3. **Monthly inflation and coverage** — normalize the first and last simulated
   period labels to CPI calendar months, preserving weekly anchors and treating Q
   and QS labels as the same represented quarter. Resample the concrete
   `Model.inflation_ticker` price series to a monthly CPI grid and classify native
   observation coverage once. An up-to-two-CPI-month publication lag logs at INFO;
   absent, leading/interior-gap, or at-least-three-month-stale coverage logs a
   warning. Inflation failure remains nonfatal for nominal metrics.
4. **Benchmark series** — read straight from the unified frames
   (`portfolio_values_df[bm]`, `period_returns_df[bm]`); not recompounded
   here. Drop a trailing execution-gap NaN for benchmark-only metrics. For
   benchmark-relative metrics, align model, benchmark, and risk-free returns to
   their common non-NaN period span. This does not shorten the portfolio's own
   metric window or convert a missing benchmark execution to zero.
   The same three-way frame supplies `active_period_returns`, so with at least
   two shared periods its sample standard deviation times `sqrt(ppy)` equals
   tracking error. A single shared period is retained while tracking error uses
   its existing `n < 2` guard value of zero.
5. **Model metrics** then **benchmark metrics** via the same
   `_compute_metrics()` helper — the benchmark is compared against itself
   (`is_benchmark=True`), so its `active_return`/`beta`/`alpha` etc. are
   zeroed and it carries no nested benchmark.
   The same helper computes `real_cagr` and `real_end_balance` from the endpoint
   ratio `nominal_growth / cpi_growth`. This telescopes to period-by-period Fisher
   deflation for monthly models without coupling CPI to trading frequency.
   After attaching the benchmark, compute the report figures from each side's
   own balances and returns. Build the model's up/down rows from the same
   shared portfolio, benchmark and risk-free observations as active returns.
6. **Annual inflation** — compound the monthly CPI series by calendar year. FULL
   and one-month-LAG coverage drops only the trailing unavailable month, yielding
   a covered partial current year. STALE/BROKEN years containing a gap are `NaN`.
7. **`universe_metrics`** — full `MetricsResult` for the
   offensive/defensive always-invested hypothetical columns: NaN periods
   dropped (Decision 7), value recompounded from the surviving returns,
   rf/benchmark realigned; skipped below 2 usable periods.
8. **`asset_metrics`** — same treatment for every ticker column of
   `period_returns_df` (everything except the model/offensive/defensive
   keys). These keys drive the Excel per-asset tabs. The benchmark ticker's
   asset entry retains its existing benchmark-relative scalar metrics but sets
   both active-return series to `None`, matching its role as the benchmark tab.
9. **`allocation_stats`** — held-period stats (see Contracts → Output).
10. **Trading activity** — compute weight-delta trade count and turnover only
    for semantic single-held-asset models, on the top-level result.
11. **`trades_report`** - the gated monthly TAA trade log and current signal
    surface described above. This is populated only on the top-level model
    result after nested metrics have been built.

---

## Key Formula Decisions

Binding — do not change without a `DECISIONS.md` entry. All PV-matching
choices verified against real PortfolioVisualizer output.

| Metric | Formula | Note |
|---|---|---|
| CAGR | `(1 + gm_period)^ppy − 1`, `gm_period = prod(1+r)^(1/N) − 1` | NOT elapsed-calendar-days — that doesn't match PV |
| Real growth | `prod(1 + nominal_r) / prod(1 + monthly_inflation)` | Telescoping Fisher endpoint ratio |
| Real End Balance | `start_balance × real_growth` | Start-date dollars; CPI may trail nominal by at most one month |
| Real CAGR | `real_growth^(ppy/N) − 1` | Same nominal horizon/annualisation; finite only for FULL/LAG |
| Sharpe | `mean(excess) / std(excess, ddof=1) × √ppy` | excess = period − rf |
| Sortino | `mean(excess) / √(mean(min(0, excess)²)) × √ppy` | denominator over **all N periods**, not just negatives |
| Alpha | OLS intercept × ppy | arithmetic annualisation, not geometric |
| R² | OLS regression R² | not `corr²` |
| Treynor | `mean_period_excess / beta × ppy` | |
| Calmar | CAGR(36m) / \|max_dd(36m)\| | trailing window |

- A drawdown episode starts at the first period-end balance below its running
  high and ends on the first return to or above that high. The first period-end
  balance establishes the first high. The starting balance is excluded. Rank
  by depth, then earliest start, and take the earliest tied trough. Length
  counts start through trough. Recovery time counts periods after the trough
  through recovery. Underwater time includes the recovery period, or ends at
  the final observation for an open episode. An exact repeat of a peak can
  make the legacy Max Drawdown start or duration differ from the episode.
- Month-end (`ME`) rolling windows cover 1, 3, 5, 7, 10 and 15 years. For a
  window of Y years, compound its 12Y returns and take the Y-th root of the
  growth factor minus one. A partial final month counts as one observation.
  Each side uses its own valid periods. Average, high and low summarize the
  full windows ending on their input dates.
- Up/down rows split shared periods by benchmark return. Zero counts as up.
  A period is ahead only when model return exceeds benchmark return. Each row
  carries the number of periods, number ahead, share ahead and mean active
  return. An empty group has zero counts and absent share and average.
- `market_correlation` is Pearson correlation vs the **model benchmark** —
  it will not match PV's "Stock Market Correlation" when the benchmark
  isn't a broad market index (known, accepted).
- Annual active return is the tab's compound return minus the benchmark's
  compound return, with both sides compounded only over their shared periods
  in that calendar year. It can therefore differ from subtracting the visible
  Annual Returns bars in an incomplete shared year, such as a shorter-history
  tab's partial first year or a model year with a ragged benchmark tail. A
  calendar year inside the shared span with no shared periods at all (a
  universe spoke the model never held that year) is absent from the dict, not
  reported as 0.0.

---

## Guard Conventions

- `n < 2` guard on every function touching `np.cov`, `std(ddof=1)`, or
  `np.corrcoef` — single-period inputs return 0.0, never raise.
- `abs(std) < 1e-14` for near-zero dispersion checks (not `== 0.0`).
- NaN in aligned rf data → `ValueError` with the first NaN date named.
- CPI coverage is classified in calendar-month space from native
  `observation_bounds`: FULL and up-to-two-month LAG permit finite real metrics;
  absent, leading/interior-gap, and at-least-three-month STALE coverage return `NaN`
  for the real pair while nominal metrics remain valid.
- The up-to-two-month LAG notice is INFO (silent at the default quiet/WARNING level);
  STALE and BROKEN coverage remain WARNING. CPI is never imputed.
- Sub-2-period universe/asset columns are skipped, not zero-filled.

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there):

- **Benchmark computed inside this layer** — one `compute()` call; the
  Orchestrator never calls twice. Since the 2026-04 unification the
  benchmark *series* comes from Simulation's unified frames; this layer
  computes benchmark *metrics* only.
- **Risk-free execution belongs to Simulation** — Analytics consumes the
  required contract series so excess-return metrics use the same endpoints as
  the model. `signal_close` retains the legacy values.
- **A ragged benchmark tail is reference-only** — benchmark and relative
  metrics use their common non-NaN span, while portfolio-only metrics retain
  the full held-plus-risk-free effective window.
- **`RunContext` replaced the `parameters` dict** — execution metadata
  (run_id, timestamp) instead of a Model-field snapshot; Presentation
  derives filenames from `run_context.run_id`.
- **Universe metrics are always-invested hypotheticals (Option A)** — they
  measure the universe recommendation stream, not held performance;
  held-scoped numbers live in `allocation_stats`.
- **Asset-metrics keys = unified-frame ticker columns** — whatever
  Simulation's `_resolve_asset_tickers()` union produced; this layer adds
  no tickers of its own.
- **NaN periods dropped-and-recompounded for universe/asset series** —
  metrics reflect the asset's actual data span; leading gaps shorten the
  series rather than polluting it.
- **No recursive benchmark** — `benchmark_metrics` is None on the benchmark
  itself and on universe/asset results.
- **TDM golden values hardcoded in `TestPVVerification`** — changing any
  formula requires a deliberate re-baseline of
  `tests/analytics/test_analytics.py`, never a quiet constant update.
- **Inflation uses a trading-frequency-independent monthly grid** — real scalars
  use the endpoint growth ratio and remain finite only through a bounded two-CPI-
  month publication lag. Q/QS and weekly labels are normalized to their represented
  calendar months before coverage is classified.
- **Model Trades is a top-level Analytics product** - held episode boundaries,
  compounding, partial status, and signal context are computed here so
  Presentation only renders contract values.

---

## PV Verification

The layer is verified against real PortfolioVisualizer output for TDM;
golden values live in `tests/analytics/test_analytics.py::TestPVVerification`
as hardcoded constants. Treat a golden-value diff as a formula regression
until proven otherwise.
