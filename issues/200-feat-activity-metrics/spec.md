# Trade-count and turnover activity metrics (#200)

**Type:** feat - two Analytics activity metrics (trade count + turnover) surfaced in Excel results and batch summaries.
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/excel.py`, `src/tassall/orchestrator.py`, `docs/layers/analytics.md`, `docs/layers/presentation.md`, tests.
**Branch:** feat/activity-metrics  (this PR closes #200)
**Status:** draft v4 (review #3 folded; awaiting re-review)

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
both are computed for every **single-held-asset** model - single-asset TAA
(`num_assets == 1`, any frequency, e.g. TDM/ADM) and single-ticker `ASSET`. Those
are exactly the models whose target-weight frame is a true transaction basis (a
lone 100% position does not drift relative to itself, so target-diff captures
every real trade). Multi-asset TAA (`num_assets > 1`) and `PORTFOLIO` are
excluded - their held books drift between rebalances, so a target-diff misses
maintenance rebalances and would understate turnover (see Design -> "Strategy
applicability").

## Scope

**In scope**

- Compute in the Analytics layer, off `result.allocations.weights` (an
  `AllocationSeries.weights` `date x ticker` frame summing to 1.0 per non-NaN
  row), for every single-held-asset model (single-asset TAA + `ASSET`; multi-asset
  TAA and `PORTFOLIO` excluded).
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
- Multi-asset-book activity metrics (multi-asset TAA `num_assets > 1`, and
  `PORTFOLIO`). Their held books drift between rebalances, so `target[t]` versus
  `target[t-1]` misses maintenance rebalances (`PORTFOLIO` is worse still - its
  frame is beginning-of-period *drifted* weights, so a plain diff reports phantom
  drift turnover). A true pre-trade->post-trade basis (target-vs-drifted at each
  rebalance, needing an upstream Simulation pre-trade-weights surface) is the
  deferred upgrade that would extend the metric to these; for now they leave the
  three fields `None`.

## Design

### Basis: allocation weight-diffs

For a **single-held-asset** model, `AllocationSeries.weights` (contracts.py:621,
reached as `result.allocations.weights`) is the authoritative per-period
**target** weight frame - `date x ticker`, each non-NaN row summing to 1.0,
already look-ahead-shifted by the Allocation layer. For a single held asset this
target frame is a true transaction basis: single-asset TAA holds 100% of one
asset (a swap moves the whole book; a lone 100% position cannot drift relative to
itself, so nothing is missed between swaps), and single-ticker `ASSET` is a
constant `1.0` -> diff 0. It is **not** a transaction basis for a multi-asset book
(multi-asset TAA `num_assets > 1`, or `PORTFOLIO`), whose held weights drift
between rebalances so `target[t] - target[t-1]` misses maintenance trades; those
are excluded (see "Strategy applicability"). All three metrics derive from the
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
for trade_count = period-count-with-change rather than episode-count: it is
unambiguous and is the right primitive for the frequent-trading-policy angle
(policies count *events*; turnover already carries the *size* dimension).

Relationship to the trade-log ([[ModelTrade]] / `trades_report`): for a
single-held-asset TAA series **in which every episode boundary changes the held
ticker** (and no NaN gap), `trade_count == len(trades) - 1` (`N` holding episodes
have `N-1` transitions, and the first live row is excluded). This identity is
**not** general: `_segment_holding_episodes()` starts a new episode on a
possession flip even when the same ticker is held under both sleeves, but that
same-ticker flip has an unchanged weight vector, so it is correctly zero-turnover
and does not increment `trade_count`. The identity is therefore an acceptance
criterion only for a ticker-changing fixture, not a general invariant.

### Strategy applicability

Compute the metrics only for **single-held-asset** models - those whose target
frame is a true transaction basis: single-asset TAA (`taa_config is not None and
num_assets == 1`) and single-ticker `ASSET`. The gate is **semantic**, keyed on
strategy identity rather than on `num_assets` alone:

```python
is_single_held_asset = (
    model.strategy == "ASSET"
    or (model.taa_config is not None and model.num_assets == 1)
)
```

Why not `portfolio_config is None and num_assets == 1`: `num_assets` is a common
model field parsed in `ModelStore._parse_core()`; the `ASSET` branch of
`_parse_strategy_specific()` enforces exactly one ticker but does **not** force or
validate `num_assets == 1`, and the Orchestrator's generic override path can
replace `num_assets`. So a valid single-ticker `ASSET` (which `BuyAndHoldAsset`
always builds as one constant 100% weight) could carry `num_assets != 1` and be
wrongly dropped by a bare `num_assets == 1` test. The explicit
`strategy == "ASSET"` disjunct admits it regardless. (Registry keys are stable
external contracts, so keying on `"ASSET"` is safe.)

This includes single-asset TAA and `ASSET`. It excludes:

- **Multi-asset TAA** (`taa_config is not None and num_assets > 1`): the held book
  drifts between rebalances, so `target[t] - target[t-1]` misses maintenance
  rebalances and understates turnover.
- **`PORTFOLIO`** (`portfolio_config is not None`): its rows are beginning-of-
  period drifted weights, so diffing them reports phantom drift turnover on even a
  `rebalance_frequency = "none"` book.

Both excluded classes leave the three fields `None`; the true
target-vs-drifted-at-rebalance basis that would cover them is deferred (see Scope
-> Out of scope).

### Field shape and applicability

The three fields are appended to `MetricsResult` as `Optional`, defaulting to
`None`, following the `trades_report` precedent: they are populated **only on the
top-level model `MetricsResult`** and only for a single-held-asset model. They
stay `None` on:

- any multi-asset TAA (`num_assets > 1`) or `PORTFOLIO` result (excluded basis),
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
(an excluded-basis model - multi-asset TAA or `PORTFOLIO`), render `"N/A"` in the
Strategy column too rather than a blank or `0`. Register formats: `Trade Count` ->
`_METRIC_INTEGER_METRICS`; the two Turnover rows -> `_METRIC_PCT_METRICS` (they
are fractions where 1.0 = 100%). Add the section label to the header-styling set
alongside the other `-- ... --` labels.

**Batch Excel summary** (`_BATCH_SUMMARY_COLS`, excel.py:251): insert two columns
between `"Stdev"` and `"Best Year"`:

```
..., "Data Source", "Stdev", "Trades", "Turnover", "Best Year", ...
```

- `"Trades"` = `trade_count` (integer; blank when `None`).
- `"Turnover"` = `annualized_turnover`; add to `_BATCH_PCT_COLS` (percent format;
  blank when `None`).
- Leave both **out** of the color-scale direction map (`_BATCH_*` scale map at
  excel.py ~302) - direction is deliberately ambiguous, same treatment as
  `Stdev` / `US Mkt Correlation`. (A `None` cell has no value to scale anyway.)

**Integer batch-cell path (do not miss).** `_write_batch_cell()` (excel.py:2999)
has numeric writers only for percent / currency / ratio columns; every other
non-blank value falls through to `ws.write(..., str(val), ...)`, which would store
`Trades` as **text**. Add an integer column set and branch so the count is written
as a real number:

```python
_BATCH_INT_COLS = frozenset({"Trades"})
# in _write_batch_cell, before the str() fallback:
elif col_name in _BATCH_INT_COLS:
    ws.write_number(row, col, int(val), styles["integer"])
```

`styles["integer"]` (excel.py:508, num_format `"0"`) already exists. The leading
`_is_blank_value(val)` check already handles `None` (renders blank) before this
branch, so an excluded/failed `None` never reaches it.

**Column-width coupling (do not miss).** `write_batch_summary()` sets column
widths by hard-coded index (excel.py ~3213-3221). Inserting two columns after
`Stdev` (index 14) shifts every column from `Best Year` onward by +2, so:

- `ws.set_column(14, 21, 14)  # Stdev .. Real CAGR` becomes
  `ws.set_column(14, 23, 14)` (block now Stdev..Trades..Turnover..Real CAGR,
  10 cols) - or split out narrower widths for `Trades`/`Turnover` if preferred.
- `ws.set_column(22, 22, 60)  # Notes` becomes `ws.set_column(24, 24, 60)`.

Presentation tests must assert the shifted Notes column index and the batch
column order, so this coupling can't silently regress.

`RunSummaryRecord` (contracts.py:237) gains two **Optional** fields to carry the
values into the batch row, preserving the unavailable state (a measured `0` must
stay distinct from "not measured"):

```python
trade_count: int | None = None
annualized_turnover: float | None = None
```

`None` is deliberate, not a numeric default: an excluded-basis run (multi-asset
TAA or `PORTFOLIO`) is *successful* but has no valid measurement, so coalescing it
to `0` would falsely present it as an inactive/no-trade model. A single-ticker
`ASSET`, by contrast, genuinely measures `0` turnover - the `int | None` /
`float | None` shape keeps those two cases distinct in the batch view. Failed runs
also carry `None` here (they render blank already, via the existing failed-row
path - the required-numeric-fields-zeroed convention does not force these two).

The Orchestrator populates these on each `RunSummaryRecord` from the model's
top-level `MetricsResult` where it already copies `cagr` / `sortino` / `upi` etc.,
passing the `MetricsResult` values straight through (already `None` for
excluded-basis models). The batch renderer shows blank/`"N/A"` for a `None` cell
and the formatted value otherwise.

## Implementation

Single tier, in layer order:

1. **contracts.py** - three `Optional` fields on `MetricsResult`; two fields on
   `RunSummaryRecord`. Docstring notes on top-level-only applicability.
2. **analytics.py** - a module-level helper (e.g.
   `_compute_activity_metrics(weights, live_index, ppy) -> tuple[int, float, float]`)
   computing the one-way series, count, avg, annualized. Apply the semantic
   single-held-asset gate (`model.strategy == "ASSET" or (model.taa_config is not
   None and model.num_assets == 1)`) at the `compute()` call site: call the helper
   and assign onto the top-level `MetricsResult` only when the gate passes,
   otherwise leave the three fields `None`. Keep the helper small to stay under
   the complexity gate.
3. **orchestrator.py** - copy `trade_count` / `annualized_turnover` (each possibly
   `None`) onto `RunSummaryRecord` at the existing metric-copy site.
4. **excel.py** - Performance Summary rows + section label + `None`->"N/A"
   rendering; batch column list + percent-format registration + a new integer
   batch-cell branch (`_BATCH_INT_COLS`) for `Trades` + shifted `set_column`
   width ranges.
5. Docs + tests.

## Tests

Per `docs/AGENTS.md` testing conventions. Analytics helper is the primary target
(module-level, directly unit-testable):

- **Single-asset full swap**: a 2-asset weight frame that flips 0/100 -> 100/0
  each of N live periods yields `trade_count == N-1` (first row excluded),
  `average_turnover_per_period == 1.0`, `annualized_turnover == 1.0 * ppy`.
- **Buy-and-hold**: constant weights across all rows -> `trade_count == 0`,
  `average == 0.0`, `annualized == 0.0`.
- **Partial rebalance (helper arithmetic)**: drive the module-level helper
  directly with a multi-column frame moving 30% one-way in a period -> that period
  contributes `0.30`; verify avg/annualized arithmetic and that the period counts
  toward `trade_count`. (This exercises the pure helper; the single-held-asset
  gate is applied at the `compute()` call site, tested separately below.)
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
- **Trade-log identity (ticker-changing fixture)**: for a single-held-asset TAA
  fixture in which every episode boundary changes the held *ticker* and there is
  no NaN gap, `trade_count == len(metrics.trades_report.trades) - 1` exactly.
- **Same-ticker possession flip is zero-turnover**: a single-asset TAA fixture
  that flips possession while holding the *same* ticker across the boundary starts
  a new trade-log episode but leaves the weight vector unchanged, so
  `trade_count` does **not** increment there (locks down that the identity is not
  a general invariant).
- **Single-asset TAA / ASSET populated**: a single-asset TAA (`num_assets == 1`)
  model and an `ASSET` model both get the three fields populated on the top-level
  result; a genuine buy-and-hold `ASSET` reads `trade_count == 0` /
  `annualized_turnover == 0.0` (a real measured zero, not `None`).
- **ASSET gate robustness**: an `ASSET` model (or override) carrying
  `num_assets != 1` still gets the three fields populated (measured `0`), proving
  the gate keys on `strategy == "ASSET"` and not on a bare `num_assets == 1`.
- **Excluded basis -> None**: a multi-asset TAA (`num_assets > 1`) model, and a
  `PORTFOLIO` model (both `rebalance_frequency = "none"` and a periodically-
  rebalanced variant), keep the three fields `None` - no phantom drift turnover.
  Include an **unchanged-target multi-asset TAA** case with divergent asset
  returns to lock down that the target-diff basis is deliberately not used there.
- **Sub-metric None**: benchmark `MetricsResult`, `universe_metrics`,
  `asset_metrics` all keep the three fields `None`; only the top-level result is
  populated.
- **Presentation**: Performance Summary contains the `-- Trading Activity --`
  section with three rows, `N/A` benchmark cells, and `N/A` strategy cells for an
  excluded-basis model (multi-asset TAA / PORTFOLIO); batch summary column order
  has `Trades` + `Turnover` between `Stdev` and `Best Year`; the `Trades` cell is
  written as a **numeric integer** (not text) with integer formatting, `Turnover`
  is percent-formatted; an excluded/failed row renders **blank** (not `0`) for
  both, a genuine `ASSET` row renders numeric `0` / `0%`; and the `Notes` column
  is at its shifted index (width range updated).

Acceptance: full suite green; a real `tassall <MODEL> --excel-results` and a
batch `--excel-summary` run produce the new rows/columns with sane values
(single-asset ME TAA model: `trade_count == len(trades) - 1`; an `ASSET`
buy-and-hold model: measured `0` turnover; a multi-asset TAA or `PORTFOLIO`
model: `N/A` in the Performance Summary and blank in the batch row).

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
  NaN dead-period policy, the single-held-asset gate (why multi-asset TAA and
  `PORTFOLIO` are excluded - held-book drift misses maintenance rebalances), and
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
- Multi-asset-book activity metrics (multi-asset TAA `num_assets > 1` and
  `PORTFOLIO`) via a true target-vs-drifted-at-rebalance basis (needs an upstream
  Simulation pre-trade-weights surface).
