# Trade-count and turnover activity metrics (#200)

**Type:** feat - two Analytics activity metrics (trade count + turnover) surfaced in Excel results and batch summaries.
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/excel.py`, `src/tassall/orchestrator.py`, `docs/layers/analytics.md`, `docs/layers/presentation.md`, tests.
**Branch:** feat/activity-metrics  (this PR closes #200)
**Status:** draft v1 (pre-Codex-review)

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
both work for **all models** (single-asset and multi-asset), not just the
single-asset monthly trade-log case.

## Scope

**In scope**

- Compute in the Analytics layer, off `result.allocations.weights` (a
  `date x ticker` frame summing to 1.0 per row), for every model.
- Three values on `MetricsResult` (top-level model result only):
  - `trade_count: int | None`
  - `annualized_turnover: float | None`
  - `average_turnover_per_rebalance: float | None`
- Surface in `--excel-results` Performance Summary (per-model, all three) and in
  the batch / sweep Excel summary (`--excel-summary`: Trades + annualized
  Turnover columns).

**Out of scope / deferred**

- The cost-vs-turnover stress-test knob itself (a distinct capability that will
  *consume* turnover; this issue only produces the metric).
- Console single-run summary surfacing (deferred; easy to add later).
- Feeding either metric into the batch RANK Score composite. These are
  **diagnostic columns, not scoring inputs** - see [[sweep-result-selection-rule]].
- Average-per-rebalance turnover in the batch row (Excel Performance Summary
  only; keeps the batch block narrow).

## Design

### Basis: allocation weight-diffs

`AllocationData.weights` (contracts.py) is the authoritative per-rebalance
portfolio weight frame - `date x ticker`, each row summing to 1.0. It exists for
every model and is already look-ahead-shifted by the Allocation layer. All three
metrics derive from the per-rebalance one-way turnover series:

```
raw_turnover_t = sum_i | w[t, i] - w[t-1, i] |         # two-way, in [0, 2]
one_way_t      = raw_turnover_t / 2                     # in [0, 1]; full swap = 1.0 (100%)
```

The diff is taken over the weight frame's own row order (successive rebalance
periods). **The first row is excluded** from the series (there is no prior book
to diff against), so entering the initial allocation is not counted as a 100%
trade and a buy-and-hold model reads ~0% turnover / 0 trades.

Scope the weight frame to the simulated/live window before diffing - use the same
row set the rest of Analytics treats as live (align to `result.period_returns`
index) so warmup/truncated rows never enter the series. Turnover and trade count
must reflect only periods that actually contributed to the reported result.

### Metric definitions

- **`trade_count`** = number of rebalances in the series with
  `one_way_t > EPS`, where `EPS = 1e-9` rejects floating-point dust only (a real
  1% trim still counts; EPS is not a "small rebalance" filter).

- **`average_turnover_per_rebalance`** = `mean(one_way_t)` over the series
  (the honest primitive). Empty series (a model with a single live rebalance, so
  no diff pair) -> `0.0`.

- **`annualized_turnover`** = `average_turnover_per_rebalance *
  periods_per_year`, where `periods_per_year =
  _get_periods_per_year(model.trading_frequency)` - the exact factor already used
  for volatility/Sharpe annualization. This is the headline, length-independent,
  cost-mapping figure.

Rationale for one-way (divide by 2): a full swap reads as 100%, which is the
industry convention and what maps to cost (spread paid once per side). Rationale
for trade_count = rebalance-count rather than episode-count: it is unambiguous
for multi-asset partial rebalances and is the right primitive for the
frequent-trading-policy angle (policies count *events*; turnover already carries
the *size* dimension). For single-asset ME models `trade_count` will line up with
the existing trade-log episode count ([[ModelTrade]] / `trades_report`) in almost
all cases, but the two are computed independently and this metric does not depend
on the `num_assets == 1 and trading_frequency == "ME"` gate.

### Field shape and applicability

The three fields are appended to `MetricsResult` as `Optional`, defaulting to
`None`, following the `trades_report` precedent: they are populated **only on the
top-level model `MetricsResult`**. They stay `None` on:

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
| Turnover (avg per rebalance) | `metrics.average_turnover_per_rebalance` | N/A |

Benchmark column is `"N/A"` (no weights). Register formats:
`Trade Count` -> `_METRIC_INTEGER_METRICS`; the two Turnover rows ->
`_METRIC_PCT_METRICS` (they are fractions where 1.0 = 100%). Add the section
label to the header-styling set alongside the other `-- ... --` labels.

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

`RunSummaryRecord` (contracts.py:237) gains two fields to carry the values into
the batch row (defaulted so failed runs are fine):

```python
trade_count: int = 0
annualized_turnover: float = 0.0
```

The Orchestrator populates these on each `RunSummaryRecord` from the model's
top-level `MetricsResult` where it already copies `cagr` / `sortino` / `upi` etc.
Failed runs keep the `0` / `0.0` defaults (consistent with the existing
required-numeric-fields-zeroed convention for `failed=True`).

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
4. **excel.py** - Performance Summary rows + section label; batch column list +
   percent-format registration.
5. Docs + tests.

## Tests

Per `docs/AGENTS.md` testing conventions. Analytics helper is the primary target
(module-level, directly unit-testable):

- **Single-asset full swap**: a 2-asset weight frame that flips 0/100 -> 100/0
  each of N live rebalances yields `trade_count == N-1` (first row excluded),
  `average_turnover_per_rebalance == 1.0`, `annualized_turnover == 1.0 * ppy`.
- **Buy-and-hold**: constant weights across all rows -> `trade_count == 0`,
  `average == 0.0`, `annualized == 0.0`.
- **Partial rebalance**: a multi-asset frame moving 30% one-way in a rebalance ->
  that period contributes `0.30`; verify avg/annualized arithmetic and that the
  period counts toward `trade_count`.
- **EPS dust**: a sub-`1e-9` weight jitter does **not** increment `trade_count`;
  a real 1% (0.01 one-way) move does.
- **First-row exclusion**: entering the initial book (all-cash-equivalent -> first
  weights) is not counted.
- **Live-window scoping**: warmup/truncated rows outside `period_returns` index do
  not enter the series.
- **Single live rebalance** (no diff pair): metrics are `0` / `0.0`, no crash.
- **Applicability**: benchmark `MetricsResult`, `universe_metrics`,
  `asset_metrics` all keep the three fields `None`; only the top-level result is
  populated. Multi-asset (`num_assets > 1`) model gets populated fields
  (independent of the trade-log gate).
- **Presentation**: Performance Summary contains the `-- Trading Activity --`
  section with three rows and `N/A` benchmark cells; batch summary column order
  has `Trades` + `Turnover` between `Stdev` and `Best Year`, Turnover
  percent-formatted; failed batch run carries `0` / `0.0`.

Acceptance: full suite green; a real `tassall <MODEL> --excel-results` and a
batch `--excel-summary` run produce the new rows/columns with sane values
(single-asset ME model: `trade_count` ~ trade-log episode count; buy-and-hold
benchmark row / an ASSET model: ~0 turnover).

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
  weight-diff basis, one-way/annualized definitions, first-row exclusion, and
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
- Average-per-rebalance turnover in the batch row.
