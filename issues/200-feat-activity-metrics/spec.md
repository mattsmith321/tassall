# Trade-count and turnover activity metrics (#200)

**Type:** feat - two Analytics activity metrics (trade count + turnover) surfaced in Excel results and batch summaries.
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/excel.py`, `src/tassall/orchestrator.py`, `docs/layers/analytics.md`, `docs/layers/presentation.md`, tests.
**Branch:** feat/activity-metrics  (this PR closes #200)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Give a fast read on how *active* a model trades over a backtest, so a
high-turnover config that only wins at 0 bps is visible as a likely overfit
artifact, and so a model's proximity to mutual-fund frequent-trading limits
(round-trip caps, short-term redemption fees) is legible at a glance. Two
metrics:

- **Trade count** - how *often* the book transacts (event count).
- **Turnover** - how *much* the book moves (notional, cost-relevant).

Both are Analytics computations (Presentation does zero computation), both fall
out of the allocation weight-diffs already produced by the Allocation layer, and
both work for every **valid-basis** strategy - all TAA strategies (single-asset
and multi-asset, any frequency) and single-ticker `ASSET` - not just the
single-asset monthly trade-log case. `PORTFOLIO` is excluded (see Design ->
"Strategy applicability").

## Scope

**In scope**

- Compute in the Analytics layer, off `result.allocations.weights` (a
  `date x ticker` frame summing to 1.0 per row), for every valid-basis strategy
  (TAA + `ASSET`; `PORTFOLIO` excluded).
- Three values on `MetricsResult` (top-level model result only):
  - `trade_count: int | None`
  - `annualized_turnover: float | None`
  - `average_turnover_per_period: float | None`
- Surface in `--excel-results` Performance Summary (per-model, all three) and in
  the batch / sweep Excel summary (`--excel-summary`: Trades + annualized
  Turnover columns).

**Out of scope / deferred**

- The cost-vs-turnover stress-test knob itself (a distinct capability that will
  *consume* turnover; this issue only produces the metric).
- Console single-run summary surfacing (deferred; easy to add later).
- Feeding either metric into the batch RANK Score composite. These are
  **diagnostic columns, not scoring inputs** - see [[sweep-result-selection-rule]].
- Average-per-period turnover in the batch row (Excel Performance Summary
  only; keeps the batch block narrow).
- `PORTFOLIO`-strategy activity metrics. Its `weights` frame is beginning-of-
  period *drifted* weights, not a target/transaction series, so a plain diff
  reports phantom turnover. A true pre-trade->post-trade basis (target-vs-drifted
  at scheduled resets, needing an upstream Simulation surface) is deferred; for
  now `PORTFOLIO` leaves the three fields `None`.

## Design

### Basis: allocation weight-diffs

For a **valid-basis** strategy, `AllocationData.weights` (contracts.py) is the
authoritative per-period **target** weight frame - `date x ticker`, each non-NaN
row summing to 1.0, already look-ahead-shifted by the Allocation layer. This is
true for TAA strategies (each row is post-decision target weights) and for
single-ticker `ASSET` (constant `1.0` -> diff 0). It is **not** true for
`PORTFOLIO`, whose rows are beginning-of-period *drifted* weights; `PORTFOLIO` is
excluded (see "Strategy applicability"). All three metrics derive from the
per-period one-way turnover series:

```
raw_turnover_t = sum_i | w[t, i] - w[t-1, i] |         # two-way, in [0, 2]
one_way_t      = raw_turnover_t / 2                     # in [0, 1]; full swap = 1.0 (100%)
```

The diff is taken over the weight frame's own row order (successive live periods).
**The first live row is excluded** from the series (there is no prior book to
diff against), so entering the initial allocation is not counted as a 100% trade
and a buy-and-hold model reads 0% turnover / 0 trades.

Scope the weight frame to the simulated/live window before diffing - use the same
row set the rest of Analytics treats as live (align to `result.period_returns`
index) so warmup/truncated rows never enter the series. Turnover and trade count
must reflect only periods that actually contributed to the reported result.

**NaN (dead-period) rows.** Simulation deliberately preserves internal dead
periods, which can appear as an all-NaN weights row even though `period_returns`
is NaN-free for that period. A plain `diff` across such a row yields NaN for both
that row and the following transition, and a naive row-wise `sum()` can silently
coerce an all-NaN diff to 0. Policy: build the one-way series **only over
consecutive non-NaN row pairs** - a NaN weight row and the two diffs touching it
(into and out of it) are excluded from `trade_count` and from the average
denominator alike. This mirrors the existing trade-episode segmentation, which
already breaks a run on a NaN key. Concretely: form `d = weights.diff()`, then
keep only rows where neither the row nor its predecessor is NaN (e.g. mask on
`weights.notna().all(axis=1) & weights.shift().notna().all(axis=1)`), and compute
the series over the kept rows.

### Metric definitions

The series is the set of kept (non-NaN-pair, post-first-row) one-way values;
call its length `P` (the number of valid live period-pairs).

- **`trade_count`** = number of periods in the series with `one_way_t > EPS`,
  where `EPS = 1e-9` rejects floating-point dust only (a real 1% trim still
  counts; EPS is not a "small rebalance" filter).

- **`average_turnover_per_period`** = `mean(one_way_t)` over the whole series
  (denominator `P`, i.e. *all* valid live period-pairs, so no-trade periods
  contribute 0). This is the annualization primitive - it is an average per
  *period*, not per executed rebalance event (that distinction matters for TAA
  strategies whose selection re-runs every period without always trading). Empty
  series (`P == 0`, e.g. a single live period so no diff pair) -> `0.0`.

- **`annualized_turnover`** = `average_turnover_per_period * periods_per_year`,
  where `periods_per_year = _get_periods_per_year(model.trading_frequency)` - the
  exact factor already used for volatility/Sharpe annualization. This is the
  headline, length-independent, cost-mapping figure.

Rationale for one-way (divide by 2): a full swap reads as 100%, which is the
industry convention and what maps to cost (spread paid once per side). Rationale
for trade_count = rebalance-count rather than episode-count: it is unambiguous
for multi-asset partial rebalances and is the right primitive for the
frequent-trading-policy angle (policies count *events*; turnover already carries
the *size* dimension). For a clean single-held-asset TAA series the exact
relationship to the existing trade-log ([[ModelTrade]] / `trades_report`) is
`trade_count == len(trades) - 1` (`N` holding episodes have `N-1` transitions,
and the first live row is excluded) - the two are computed independently but this
identity is an acceptance criterion, not an approximation.

### Strategy applicability

Compute the metrics only for **valid-basis** strategies - those whose `weights`
frame holds target/post-decision weights: all TAA strategies (`taa_config is not
None`) and single-ticker `ASSET`. **Exclude `PORTFOLIO`** (`portfolio_config is
not None`): its rows are beginning-of-period drifted weights, so diffing them
double-counts passive drift and reports phantom turnover on even a
`rebalance_frequency = "none"` book. The gate is therefore
`model.portfolio_config is None` (equivalently: TAA or ASSET). `PORTFOLIO` leaves
the three fields `None`; a true target-vs-drifted-at-reset basis is deferred (see
Scope -> Out of scope).

### Field shape and applicability

The three fields are appended to `MetricsResult` as `Optional`, defaulting to
`None`, following the `trades_report` precedent: they are populated **only on the
top-level model `MetricsResult`** and only for a valid-basis strategy. They stay
`None` on:

- any `PORTFOLIO`-strategy result (excluded basis, above),
- the benchmark `MetricsResult` (a buy-and-hold ticker has no allocation weights),
- `universe_metrics` and `asset_metrics` sub-results.

`AnalyticsLayer.compute()` sets them on the top-level result after the core
metrics are built, from the live-scoped weight frame. A model whose pipeline has
no `allocations.weights` (e.g. a degenerate/failed result) leaves them `None`.

### Presentation

**Excel Performance Summary** (`excel.py`, the metric-rows list ending at the
`pd.DataFrame(rows, ...)` around line 1614): add a new labelled section
`-- Trading Activity --` after `-- Annual Statistics --`, with three rows:

| Metric | Strategy | Benchmark |
|--------|----------|-----------|
| Trade Count | `metrics.trade_count` | N/A |
| Turnover (annualized) | `metrics.annualized_turnover` | N/A |
| Turnover (avg per period) | `metrics.average_turnover_per_period` | N/A |

Benchmark column is `"N/A"` (no weights). When the strategy field is `None`
(a `PORTFOLIO` model - excluded basis), render `"N/A"` in the Strategy column too
rather than a blank or `0`. Register formats: `Trade Count` ->
`_METRIC_INTEGER_METRICS`; the two Turnover rows -> `_METRIC_PCT_METRICS` (they
are fractions where 1.0 = 100%). Add the section label to the header-styling set
alongside the other `-- ... --` labels.

**Batch Excel summary** (`_BATCH_SUMMARY_COLS`, excel.py:251): insert two columns
between `"Stdev"` and `"Best Year"`:

```
..., "Data Source", "Stdev", "Trades", "Turnover", "Best Year", ...
```

- `"Trades"` = `trade_count` (integer).
- `"Turnover"` = `annualized_turnover`; add to `_BATCH_PCT_COLS` (percent format).
- Leave both **out** of the color-scale direction map (`_BATCH_*` scale map at
  excel.py ~302) - direction is deliberately ambiguous, same treatment as
  `Stdev` / `US Mkt Correlation`.

**Column-width coupling (do not miss).** `write_batch_summary()` sets column
widths by hard-coded index (excel.py ~3213-3221). Inserting two columns after
`Stdev` (index 14) shifts every column from `Best Year` onward by +2, so:

- `ws.set_column(14, 21, 14)  # Stdev .. Real CAGR` becomes
  `ws.set_column(14, 23, 14)` (block now Stdev..Trades..Turnover..Real CAGR,
  10 cols) - or split out narrower widths for `Trades`/`Turnover` if preferred.
- `ws.set_column(22, 22, 60)  # Notes` becomes `ws.set_column(24, 24, 60)`.

Presentation tests must assert the shifted Notes column index and the batch
column order, so this coupling can't silently regress.

`RunSummaryRecord` (contracts.py:237) gains two fields to carry the values into
the batch row (defaulted so failed runs are fine):

```python
trade_count: int = 0
annualized_turnover: float = 0.0
```

The Orchestrator populates these on each `RunSummaryRecord` from the model's
top-level `MetricsResult` where it already copies `cagr` / `sortino` / `upi` etc.
For a `PORTFOLIO` model (fields `None`) and for failed runs, the `0` / `0.0`
defaults stand (consistent with the existing required-numeric-fields-zeroed
convention). A `PORTFOLIO` batch row therefore reads `0` Trades / `0%` Turnover;
that is acceptable for the batch view (the honest per-model "N/A" lives in the
Performance Summary, which is where `PORTFOLIO`'s exclusion is legible).

## Implementation

Single tier, in layer order:

1. **contracts.py** - three `Optional` fields on `MetricsResult`; two fields on
   `RunSummaryRecord`. Docstring notes on top-level-only applicability.
2. **analytics.py** - a module-level helper (e.g.
   `_compute_activity_metrics(weights, live_index, ppy) -> tuple[int, float, float]`)
   computing the one-way series, count, avg, annualized; call it in
   `compute()` and assign onto the top-level `MetricsResult`. Keep the helper
   small to stay under the complexity gate.
3. **orchestrator.py** - copy `trade_count` / `annualized_turnover` onto
   `RunSummaryRecord` at the existing metric-copy site.
4. **excel.py** - Performance Summary rows + section label + `None`->"N/A"
   rendering; batch column list + percent-format registration + shifted
   `set_column` width ranges.
5. Docs + tests.

## Tests

Per `docs/AGENTS.md` testing conventions. Analytics helper is the primary target
(module-level, directly unit-testable):

- **Single-asset full swap**: a 2-asset weight frame that flips 0/100 -> 100/0
  each of N live periods yields `trade_count == N-1` (first row excluded),
  `average_turnover_per_period == 1.0`, `annualized_turnover == 1.0 * ppy`.
- **Buy-and-hold**: constant weights across all rows -> `trade_count == 0`,
  `average == 0.0`, `annualized == 0.0`.
- **Partial rebalance**: a multi-asset frame moving 30% one-way in a period ->
  that period contributes `0.30`; verify avg/annualized arithmetic and that the
  period counts toward `trade_count`.
- **Per-period denominator**: a series mixing trade and no-trade periods - the
  average divides by *all* valid live period-pairs (no-trade periods contribute
  0), not by the number of trading periods.
- **EPS dust**: a sub-`1e-9` weight jitter does **not** increment `trade_count`;
  a real 1% (0.01 one-way) move does.
- **First-row exclusion**: entering the initial book (all-cash-equivalent -> first
  weights) is not counted.
- **Internal all-NaN dead-period row**: an all-NaN weights row surrounded by real
  rows is excluded, and so are the two diffs touching it (into and out of it);
  the row does not become a phantom 0-turnover period nor a spurious trade, and
  no NaN leaks into the aggregates.
- **Live-window scoping**: warmup/truncated rows outside `period_returns` index do
  not enter the series.
- **Single live period** (no diff pair, `P == 0`): metrics are `0` / `0.0`, no
  crash.
- **Trade-log identity**: for a single-held-asset TAA fixture,
  `trade_count == len(metrics.trades_report.trades) - 1` exactly.
- **Applicability**: benchmark `MetricsResult`, `universe_metrics`,
  `asset_metrics` all keep the three fields `None`; only the top-level result is
  populated. A multi-asset TAA (`num_assets > 1`) model gets populated fields
  (independent of the trade-log gate).
- **PORTFOLIO excluded**: a `PORTFOLIO` model (both `rebalance_frequency = "none"`
  and a periodically-rebalanced variant) keeps the three fields `None` - it does
  **not** report phantom drift turnover. Its Performance Summary shows `"N/A"`;
  its batch row shows `0` / `0%`.
- **Presentation**: Performance Summary contains the `-- Trading Activity --`
  section with three rows and `N/A` benchmark cells (and `N/A` strategy cells for
  a PORTFOLIO model); batch summary column order has `Trades` + `Turnover`
  between `Stdev` and `Best Year`, Turnover percent-formatted, and the `Notes`
  column is at its shifted index (width range updated); failed batch run carries
  `0` / `0.0`.

Acceptance: full suite green; a real `tassall <MODEL> --excel-results` and a
batch `--excel-summary` run produce the new rows/columns with sane values
(single-asset ME TAA model: `trade_count == len(trades) - 1`; an `ASSET`
buy-and-hold model: 0 turnover; a `PORTFOLIO` model: `N/A` in the Performance
Summary).

## Constraints

- Layer boundaries: computation in Analytics only; Presentation reads
  `MetricsResult` fields and formats. No turnover math in excel.py.
- `contracts.py` remains the single home for all dataclasses.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. Keep the
  Analytics helper factored (series build / count / aggregate) to stay within
  budget - see [[ci-precheck-before-push]].
- Registry keys, `shift(1)` ownership, warmup-truncation ownership all unchanged;
  this feature only *reads* the already-shifted, already-truncated weight frame.

## Docs

- `docs/layers/analytics.md` - document the two activity metrics, their
  weight-diff basis, one-way/annualized definitions, first-row exclusion, the
  NaN dead-period policy, the `PORTFOLIO` exclusion (drifted-weights basis), and
  top-level-only applicability.
- `docs/layers/presentation.md` - the new Performance Summary section and the two
  batch columns.
- No `docs/DECISIONS.md` entry required (additive metric, no architectural
  reversal). Add one only if Codex flags a cross-cutting decision worth logging.
- Guardrail refresh at close per `docs/AGENTS.md` if any always-in-context rule
  shifts (not expected).

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/excel.py`
- `docs/layers/analytics.md`
- `docs/layers/presentation.md`
- `tests/` - analytics helper unit tests + presentation assertions

## Deferred

- Cost / slippage stress-test knob (consumes turnover).
- Console single-run surfacing.
- Turnover / trade_count as RANK Score inputs.
- Average-per-period turnover in the batch row.
- `PORTFOLIO` activity metrics via a true target-vs-drifted-at-reset basis (needs
  an upstream Simulation pre-trade-weights surface).
