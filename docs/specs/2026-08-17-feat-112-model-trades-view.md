# Model trades view — a Trades tab with trade log, open position, and current signal (#112)

**Type:** feat - a new Excel "Trades" tab that reads a model's holdings as a
trade-by-trade log, shows the currently open (partial) position, and renders the
forward-looking terminal stance + selected asset ("what will I be in next?"), for
both absolute and decoupled/breadth TAA shapes.
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, `docs/layers/analytics.md`,
`docs/layers/presentation.md`, `docs/DECISIONS.md`, plus tests
(`tests/analytics/test_analytics.py`, `tests/presentation/test_excel.py`,
`tests/test_contracts.py`).
**Prerequisite:** #202 (LANDED, PR #204, `main 37a5266`) — the terminal in-flight
LBP score is now refreshed to the latest available prices, making the current
signal scores truthful. No open code dependency remains.
**Branch:** feat/model-trades-view  (this PR closes #112)
**Status:** draft v4 (review #3 folded); awaiting re-review

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Before committing live capital, the backtest summary says a model is *good*, not
what to *hold on Monday*. This adds one new Excel tab, **Trades**, that closes
that gap by carrying three distinct kinds of row, each handled on its own terms:

1. **Trade log** — one row per holding *episode* (a maximal run of consecutive
   periods with the same held asset and possession), so returns read
   trade-by-trade rather than period-by-period. Anchored on PortfolioVisualizer's
   (PV) "Model trades" export, with disclosed deviations (see Design → Dates).
2. **Open Trade row** — the currently held episode when its terminal period is
   genuinely in-flight, shown open-ended and *partial* (month-to-date) with an
   as-of note. This is what you hold right now.
3. **Current Model Signal** — the forward-looking *terminal stance* and *selected
   asset* (from the terminal decision), plus per-universe score context tables,
   replicating the intent of PV's "Model Signals" UI section. Answers "what will
   I be in next?".

The computation lives in **Analytics** and produces new contract type(s) in
`contracts.py`; **Presentation** renders them with zero computation, per the hard
rules.

### v1 scope gate (decided in review #1)

The report is built (and the tab rendered) only for a model that is **all** of:
- a **TAA** strategy with a signal pipeline that ran
  (`result.indicator_data is not None and result.indicator_data.by_universe`),
- **`num_assets == 1`**, and
- **`trading_frequency == "ME"`**.

Any other model yields `trades_report = None` and no Trades tab. `num_assets > 1`
(e.g. BAA top-N), non-ME frequencies, ASSET/PORTFOLIO, and buy-and-hold are
deferred (see Deferred). This gate keeps v1 to exactly the single-asset monthly
Dual-Momentum models being live-traded, and sidesteps the multi-asset,
frequency-boundary, and top-N-winner edge cases the review surfaced.

## Scope

**In:**
- New contract types in `contracts.py`: `ModelTrade`, `SignalScoreRow`,
  `SignalContextTable`, `CurrentModelSignal`, `ModelTradesReport`; a new optional
  `trades_report` field on `MetricsResult`.
- Analytics: build `ModelTradesReport` (trade log + open position + current
  signal) on the top-level model `MetricsResult`, under the v1 gate above.
- Presentation: a new **Trades** worksheet, placed **between Metrics and
  Possession**, rendering the trade log, the Open Trade row, and the Current Model
  Signal (headline stance + selected asset, then the context tables).
- Both strategy shapes: **absolute** (possession comparison vs risk-free) and
  **decoupled/breadth** (canary gate + offensive/defensive selection), driven by
  terminal `DecisionData`, not by re-ranking scores.
- Docs: `analytics.md`, `presentation.md`, a `DECISIONS.md` addendum.

**Out (deferred / non-goals):** see Deferred.

## Design

### Data sources (all already on `BacktestResult`)

- `result.allocations.possession` — full-index (incl. warmup) Series, shifted /
  held-this-period, "offensive"/"defensive"/"cash"/NaN.
- `result.allocations.chosen_assets["final_asset_1"]` — full-index, shifted, held
  ticker.
- `result.period_returns` — model return per **live** period (NaN-free); its index
  is the authoritative live window (Simulation truncates warmup and clips
  leading/trailing dead/unexecutable periods).
- `result.period_returns_df[bm_ticker]` — benchmark return per period (may carry a
  trailing execution-gap NaN, or internal NaN).
- `result.decision_data.final_possession` / `.final_assets["final_asset_1"]` —
  **terminal-row** stance and selected asset (authoritative "what you'd hold
  next"; drives the current signal — see below).
- `result.indicator_data.by_universe["possession"|"offensive"|"defensive"]` —
  terminal-row `lbp_score` per ticker (context tables only).
- `result.price_data.prices.index[-1]` — last available close (bounded by
  `end_date`), the as-of / signal date.
- `model.taa_config` — `possession_mode`, `possession_breadth_threshold`,
  per-universe `lbp(...).weighting`; `model.num_assets`, `model.trading_frequency`.

### New contract types (`contracts.py`, Analytics section)

All in `contracts.py` (hard rule). Return fields are decimal floats
(0.10 = 10%), consistent with `MetricsResult`.

```python
@dataclass
class ModelTrade:
    """
    One holding episode in a model's trade log — a maximal run of consecutive
    live-window ME periods with the same held (possession, asset). A new episode
    starts when the held asset changes OR possession flips
    (offensive<->defensive); the possession-flip clause only diverges from PV on
    the decoupled edge case (same ticker held under both sleeves), splitting it
    into two rows each with an unambiguous possession.

    Dates are period-END labels (month-end), consistent with every other TASSALL
    tab (Possession, Monthly Returns) and a deliberate, disclosed deviation from
    PV's period-start convention. duration is the period count.

    model_return / benchmark_return compound their series over the episode's
    periods (prod(1+r) - 1). benchmark_return and excess_return are NaN when any
    episode period lacks benchmark coverage (never fabricated to 0). is_open marks
    the final, currently held episode; is_partial marks that its terminal ME
    period is genuinely in-flight (Model.end_date falls before the period's
    calendar month-end; returns are month-to-date), with as_of naming the backing
    close. A final episode whose terminal ME period is complete (Model.end_date >=
    its calendar month-end) is is_open=True, is_partial=False, as_of=None — a
    normal closed log row. See Design -> Open / partial for the exact predicate.
    """
    number: int              # 1-based sequence in hold order
    start_date: date         # first period label of the episode (period-end)
    end_date: date           # last period label; == start_date for one period
    duration: int            # count of live ME periods held
    possession: str          # "offensive" | "defensive" | "cash"
    asset: str               # held ticker; a cash/TIMEOUT episode carries the
                             # allocation's held symbol (the configured risk-free
                             # ticker), not a hardcoded "CASH"
    model_return: float      # compounded model return over the episode
    benchmark_return: float  # compounded benchmark return, or NaN (see above)
    excess_return: float     # model_return - benchmark_return, or NaN
    is_open: bool = False
    is_partial: bool = False
    as_of: date | None = None


@dataclass
class SignalScoreRow:
    """
    One ticker's terminal lbp_score in a Current Model Signal context table.
    is_selected is marked from terminal DecisionData (the actual pick), NOT by
    re-ranking the score. Rows are pre-sorted best-first by the table's weighting.
    """
    ticker: str
    score: float
    is_selected: bool


@dataclass
class SignalContextTable:
    """
    A per-universe context table of terminal lbp_scores, for display color around
    the authoritative stance/selected_asset. weighting ("PERF" | "RANK") drives
    the score number format and the best-first sort. NaN-score (ineligible)
    tickers are excluded. For the BREADTH possession gate, breadth_count and
    breadth_threshold are populated (both None otherwise). breadth_count is the
    count of the possession-ASSET columns with terminal score > 0 (NaN excluded) —
    exactly the columns Signal counts in _possession_breadth_comparison
    (possession_tickers, or offensive_tickers when derived). This is NOT an
    unconditional "exclude risk-free": only the risk-free CONTEXT column that
    _resolve_ticker_scope auto-adds to the possession output is outside the count;
    a risk-free ticker explicitly listed in the gate asset set is counted (role
    overlap is allowed).
    """
    title: str               # display title, e.g. "Possession Gate"
    universe: str            # "possession" | "offensive" | "defensive"
    weighting: str           # "PERF" | "RANK"
    rows: list[SignalScoreRow]
    breadth_count: int | None = None
    breadth_threshold: int | None = None


@dataclass
class CurrentModelSignal:
    """
    The forward-looking selection as of the terminal signal date. stance and
    selected_asset come from the TERMINAL DecisionData row
    (final_possession / final_assets["final_asset_1"]) — the authoritative
    "what you'd hold next" after Allocation's shift(1). context_tables carry
    per-universe terminal lbp_scores with the pick marked on the table matching
    the stance. signal_date is the latest available close (<= Model.end_date).

    selected_asset is None when the terminal active-universe selection slot is
    itself NaN (Signal emitted an empty slot even though the stance is non-NaN,
    e.g. no eligible offensive asset that period). current_signal stays populated
    in that case — the stance and context tables are still informative — and
    Presentation renders "no eligible asset".
    """
    signal_date: date
    stance: str                    # "offensive" | "defensive" | "cash"
    selected_asset: str | None
    context_tables: list[SignalContextTable]


@dataclass
class ModelTradesReport:
    """
    The complete Model Trades surface for one model run. trades is the closed
    trade log with the currently held episode last (is_open=True). current_signal
    is the forward-looking terminal selection, or None if the terminal decision is
    unavailable (NaN).
    """
    trades: list[ModelTrade]
    current_signal: CurrentModelSignal | None
```

Add one optional field to `MetricsResult` (alongside `allocation_stats`):

```python
    # Model Trades surface, populated by AnalyticsLayer.compute() on the top-level
    # model result only and only under the v1 gate (TAA, num_assets==1,
    # trading_frequency=="ME"). None on the benchmark/universe/asset nested
    # results and for any model outside the gate.
    trades_report: "ModelTradesReport | None" = None
```

### Analytics computation (`analytics.py`)

Add `_compute_trades_report(result, model)` and call it in `compute()` after
`allocation_stats`, under the v1 gate:

```python
    if (
        result.indicator_data is not None
        and result.indicator_data.by_universe
        and model.num_assets == 1
        and model.trading_frequency == "ME"
    ):
        metrics.trades_report = _compute_trades_report(result, model)
```

Factor into helpers to stay under the xenon budget: segmentation, per-episode
returns, and current-signal building.

**Trade-log segmentation** (live-window scoped — the review's finding #4):
1. `live_index = result.period_returns.index`. Reindex both holding series to it:
   `hold_poss = allocations.possession.reindex(live_index)`,
   `hold_asset = allocations.chosen_assets["final_asset_1"].reindex(live_index)`.
   This drops warmup and clipped periods that the full-index `AllocationSeries`
   still carries.
2. Per-period key `(possession, asset)`. A period whose possession **or** asset is
   NaN (a 0.0-filled live gap with no signal) is a **gap period**: it does not
   belong to any episode and is not logged as a trade; it breaks continuity (the
   prior episode ends before it, a new one starts after). Cash/TIMEOUT is a
   *valid* key (`possession == "cash"`, `asset ==` the allocation's held symbol,
   i.e. the configured risk-free ticker, not a hardcoded `"CASH"`), logged
   normally.
3. Start a new episode when the key changes between adjacent non-gap periods (any
   gap period between them also forces a break).
4. Per episode: `start_date`/`end_date` = first/last period labels,
   `duration` = period count, `possession`/`asset` from the key,
   `model_return = prod(1 + period_returns[episode]) - 1`.
   Benchmark: let `bm = period_returns_df[bm_ticker].reindex(episode_index)`; if
   `bm.isna().any()`, `benchmark_return = excess_return = NaN`; else
   `benchmark_return = prod(1 + bm) - 1`, `excess_return = model_return -
   benchmark_return`. Never compound over a shortened subset.
5. Number episodes 1..K in hold order.

**Open / partial** — the final episode is `is_open=True`. Do **not** compare the
terminal ME label against the last daily close: `prices.index` is daily while the
live ME index carries **calendar** month-end labels, so a completed month ending
on a weekend or exchange holiday (e.g. `2021-05-31`, last close `2021-05-28`)
would falsely test as partial. Instead compare at ME calendar granularity against
the requested boundary:

```python
terminal_month_end = live_index[-1]        # the ME period label = calendar month-end
is_partial = model.end_date < terminal_month_end.date()
as_of = prices.index[-1].date() if is_partial else None
```

The terminal month is in-flight exactly when `end_date` falls before that month's
calendar month-end (`end_date = 2026-08-14` < `2026-08-31` → partial). A completed
boundary — including a weekend/holiday month-end where `end_date == 2021-05-31 ==
terminal_month_end` — tests `False`, so the final episode is a normal closed row
(`is_partial=False`, `as_of=None`). Prices never extend past `end_date`, so a
completed-cutoff model shows no in-flight row.

**Current Model Signal** — driven by terminal `DecisionData`, not by re-ranking
`lbp_score` (the review's finding #1):
- `signal_date = prices.index[-1].date()` (<= `end_date`).
- `stance = final_possession.iloc[-1]`; `selected_asset =
  final_assets["final_asset_1"].iloc[-1]`. If `stance` is NaN, return
  `current_signal = None`. If `stance` is non-NaN but `selected_asset` is NaN
  (Signal emitted an empty active-universe slot — a valid degenerate state,
  confirmed in `decisions._build_final_assets`), keep `current_signal` populated
  and set `selected_asset = None` (Presentation renders "no eligible asset").
- `context_tables`: for each universe `u` in `("possession", "offensive",
  "defensive")` present in `by_universe` with a non-empty terminal score row,
  build a `SignalContextTable`:
  - `rows` from the terminal `lbp_score` row, excluding NaN-score tickers, sorted
    best-first by `taa_config.lbp(Universe(u)).weighting` (PERF desc, RANK asc);
    `weighting` recorded on the table.
  - `is_selected`: mark `selected_asset` only on the table whose `universe`
    matches the stance (`offensive` → offensive table; `defensive` → defensive
    table). The possession/gate table marks nothing (it decides the stance, not a
    ticker). `cash` stance marks nothing.
  - Possession table: `title = "Possession Gate"` when
    `possession_mode == "BREADTH"`, else `"Possession (Absolute Momentum)"`. In
    BREADTH, set `breadth_count` = count of the **possession-asset** columns with
    terminal `score > 0` (NaN excluded), and `breadth_threshold =
    possession_breadth_threshold`. The possession-asset set is exactly the one the
    Signal layer counts in `_possession_breadth_comparison`: the
    `possession_tickers` list, or `offensive_tickers` when `possession_tickers` is
    empty (derived possession). This is **not** an unconditional "exclude
    risk-free": only the risk-free *context* column that `_resolve_ticker_scope`
    auto-adds to the possession output is outside the count; a risk-free ticker
    that is *explicitly* a member of the configured gate asset list is counted,
    exactly as Signal counts it (role overlap is not prohibited). Reusing this
    basis guarantees `(breadth_count >= threshold) == (stance == "offensive")`.

This is arithmetic and terminal reads over frames already produced upstream — no
look-ahead (`shift(1)` was applied in Allocation), no resampling (owned by
Indicator), no warmup handling (Simulation).

### Presentation (`excel.py`)

Add `write_trades_sheet(wb, metrics, model, styles)` and call it in `render()`
**between** `write_metrics_sheet(...)` and `write_possession_sheet(...)`, so tab
order becomes:

```
Model | Parameters | Metrics | Trades | Possession | Offensive | Defensive | assets
```

Gate: render the sheet only when `metrics.trades_report is not None`. State this
directly as the TAA-only / nonempty-report gate — do **not** describe it as
mirroring the Possession sheet, which is always created (including a blank one for
buy-and-hold). Zero computation — every value comes from `ModelTradesReport`.

Trades sheet layout, top to bottom:
1. **Trade log table** — heading, then one row per episode that is not the
   in-flight open row (i.e. all episodes except a final `is_open and is_partial`
   one). Columns: `# · Start Date · End Date · Duration · Possession · Asset ·
   Model Return · Benchmark Return · Excess Return`. Reuse existing
   number/percent/date formats and the sign CF on the three return columns. A NaN
   benchmark/excess renders blank (`_write_num_or_blank`). Possession cell uses
   the existing orange (offensive) / blue (defensive) fills; `cash` uses no fill.
2. **Open Trade row** — rendered only when the final episode is
   `is_open and is_partial`: a labeled "Open Trade" sub-heading, End Date shown
   open (blank / "open" marker), and an as-of note in the spirit of PV's Monthly
   Returns, e.g. `"partial - includes returns through {as_of}"`.
3. **Current Model Signal** — a heading `"Current Model Signal - as of
   {signal_date}"`, then a headline line stating the stance and selected asset
   (e.g. `"Next: offensive - SPY"` or `"Next: defensive - BND"`; when
   `selected_asset is None`, `"Next: offensive - no eligible asset"`). Then each
   `SignalContextTable`: its `title` as a sub-heading (for a BREADTH gate append
   the count, e.g. `"Possession Gate (3 of 4 positive, threshold 1 ->
   offensive)"`), and a small `Asset · Score` table (rows already sorted
   best-first), the `is_selected` row highlighted with the existing Excel 'Good'
   style. Score format follows `weighting`: PERF → `0.00%` with green/red sign CF;
   RANK → `0.00`, no sign CF (matching the Possession tab conventions).

Keep all hex in the existing `_CLR_*` palette; add none inline. Add sheet/column
constants near the existing Possession-tab constant block. Plain hyphens only (no
em-dashes) in every heading/note.

### No behavior change to existing surfaces

The report is a read-only derivation. No metric, existing tab, or Run Summary
field changes; this is purely additive.

## Implementation

Single PR, in dependency order:
1. `contracts.py` — the five dataclasses + `MetricsResult.trades_report`.
2. `analytics.py` — `_compute_trades_report` + segmentation / per-episode /
   current-signal helpers; wire into `compute()` under the v1 gate.
3. `excel.py` — `write_trades_sheet` + table builders + tab placement + constants.
4. Docs + tests.

## Tests

Per `docs/AGENTS.md`. Use synthetic `BacktestResult`s (with full-index allocations
that extend past the live window, to exercise the reindex).

**Analytics (`tests/analytics/test_analytics.py`):**
- **Live-window scoping:** allocations carrying warmup/clipped rows beyond
  `period_returns.index` are reindexed away; episodes cover only live periods.
- **Segmentation & dates:** a SPY→SPY→VEU→BND rotation collapses to the right
  episodes with period-**end** `start_date`/`end_date` and correct `duration`.
- **Possession flip, same ticker (num_assets==1):** same ticker held offensive
  then defensive splits into two rows with the correct `possession`.
- **NaN gap period:** a live period with NaN possession/asset is excluded from the
  log and breaks continuity (no fabricated trade).
- **Cash/TIMEOUT:** a `("cash", model.risk_free_ticker.ticker)` run (a non-literal
  ticker, not a hardcoded `"CASH"`) logs as a normal episode with that symbol as
  `asset`.
- **Per-trade returns:** `model_return`/`benchmark_return` = `prod(1+r)-1`;
  `excess = model - benchmark`; an episode containing any benchmark NaN yields
  `benchmark_return` and `excess_return` NaN (replaces any drop-NaN behavior).
- **Open/partial (frequency-correct):** mid-month `end_date` → final episode
  `is_open` + `is_partial` + correct `as_of`; a clean month-end `end_date` →
  `is_open` but `is_partial=False`; and a **weekend/holiday month-end** completed
  boundary (`end_date = 2021-05-31`, last close `2021-05-28`) → `is_partial=False`,
  `as_of=None`, appearing in the closed log (the daily-vs-ME-label regression from
  review #2).
- **Current signal from Decision, not re-rank (key regression):** a constructed
  absolute case where risk-free tops the possession scores → `stance ==
  "defensive"` and `selected_asset ==` the defensive ticker (e.g. BND), even
  though BND is not the possession-universe score winner.
- **Absolute context tables:** possession + offensive + defensive tables present;
  `is_selected` marked only on the stance-matching table; NaN-score tickers
  excluded.
- **Terminal selection slot NaN:** a non-NaN stance whose active-universe
  `final_asset_1` is NaN → `current_signal` populated, `selected_asset is None`
  (not a crash, not a whole-signal None).
- **Breadth (BAA-shaped) gate:** possession table carries `breadth_count` /
  `breadth_threshold` with `(count >= threshold) == (stance == "offensive")`;
  offensive/defensive selection tables present; `is_selected` on the stance table.
- **Breadth basis edge cases:** derived possession (empty `possession_tickers`,
  count taken over `offensive_tickers`) and a risk-free ticker explicitly listed
  in the gate asset set (counted, per Signal) both match
  `_possession_breadth_comparison`.
- **Gating:** `num_assets > 1` → `trades_report is None`; `trading_frequency !=
  "ME"` → None; ASSET/PORTFOLIO / no-signal → None.
- **Neutrality:** `TestPVVerification` goldens and every existing `MetricsResult`
  field unchanged; benchmark, every `universe_metrics`, and every `asset_metrics`
  result retains `trades_report is None`.

**Presentation (`tests/presentation/test_excel.py`):** openpyxl round-trip —
- the Trades sheet exists and sits between Metrics and Possession;
- the log table has the nine columns and one row per closed episode; NaN
  benchmark/excess cells are blank;
- the Open Trade section renders (with as-of note) only for an in-flight partial
  final episode, and not for a completed-boundary final episode;
- the Current Model Signal renders the stance/selected-asset headline, the context
  tables, a BREADTH gate sub-heading with the count, and the 'Good'-styled
  selected row;
- **selected_asset is None:** the headline renders "no eligible asset" and no
  score row carries the 'Good' selected style (regression for the terminal
  empty-slot state);
- a `num_assets > 1`, non-ME, or ASSET/PORTFOLIO model produces no Trades sheet.

**Contracts (`tests/test_contracts.py`):** the five dataclasses instantiate with
the documented field types/defaults.

Acceptance: full suite green; real CLI runs — `tassall TDM --excel-results`
(absolute; verify the defensive months hold BND and the current signal names the
correct stance) and a BREADTH model (`baa.ini`, if `num_assets == 1`; else note it
is gated out) — open workbooks whose Trades tab shows a correct period-end trade
log, an as-of open row only when in-flight, and a current signal whose stance and
selected asset match the terminal `Possession`/`Asset Signal` on the Possession
tab; completed-run metrics and Run Summary unchanged.

## Constraints

- **Layer boundaries:** all computation in Analytics; Presentation does zero
  computation. No `shift`, resample, or warmup logic in the new code.
- **contracts.py** holds every new dataclass.
- **xlsxwriter only** in `src` (openpyxl only in tests).
- **xenon complexity gate:** max-absolute **B**, cyclomatic complexity **<= 10**;
  factor helpers to stay under budget.
- **No em-dashes** anywhere — plain hyphens.
- Registry keys, existing contracts, and existing tabs untouched.

## Docs

Update in the same PR:
- `docs/layers/analytics.md` — a "Model Trades surface" producer note (v1 gate,
  live-window segmentation, per-episode compounding with NaN-benchmark policy,
  current signal from terminal DecisionData with score context, breadth-count
  basis) and `trades_report` on the output contract.
- `docs/layers/presentation.md` — the Trades tab (placement, three sections,
  gate, CF conventions) and the tab-order line.
- `docs/DECISIONS.md` — a dated addendum: the Model Trades view, the trade-boundary
  rule (asset change OR possession flip), the v1 gate (num_assets==1, ME-only),
  the period-end date convention (deviation from PV), the current-signal-from-
  Decision design, and the deferrals. Newest-first; do not edit prior entries.

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/excel.py`
- `docs/layers/analytics.md`
- `docs/layers/presentation.md`
- `docs/DECISIONS.md`
- `tests/analytics/test_analytics.py`
- `tests/presentation/test_excel.py`
- `tests/test_contracts.py`

## Deferred

- **`num_assets > 1` / multi-asset (top-N) trade logs** — the trade key/asset use
  `final_asset_1` and the signal marks a single selection; multi-asset (e.g. BAA
  top-N) needs a full holding-set key and top-N selection marking. Gated out of
  v1.
- **Non-ME trading frequencies** — weekly-anchored, D/B, and Q/QS need
  frequency-aware period-boundary and partial semantics. Gated out of v1.
- **Min/Max P&L column.** Definition for the later pass (from PV): the intra-trade
  extremes of unrealized P&L over the holding period — deepest drawdown (Min) and
  highest run-up (Max), as a percentage range relative to portfolio value at trade
  start. Compute over the model's compounded return path within the episode
  (running `cumprod(1+period_returns)`); Min = `min(path) - 1`, Max =
  `max(path) - 1`.
- **Per-lookback score grid** in the context tables (full PV Model Signals
  parity). The Indicator layer retains only the composite `lbp_score`
  (`lbp.py` discards per-length components); the grid would reopen the Indicator
  contract. This spec renders the composite score only (**Option A**).
- **PV period-start dates** — v1 uses period-end labels (consistent with the rest
  of TASSALL); a PV-style period-start rendering is a later display option.
- Transaction costs / turnover / Cost Adjusted Return; Trade Type; Asset
  Performance; ASSET/PORTFOLIO trade logs; #203 interior-month generalization;
  CLI/web surfaces; TestFol.io / BestFolio parity.
