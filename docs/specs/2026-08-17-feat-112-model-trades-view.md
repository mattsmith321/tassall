# Model trades view — a Trades tab with trade log, open position, and current signal (#112)

**Type:** feat - a new Excel "Trades" tab that reads a model's holdings as a
trade-by-trade log, shows the currently open (partial) position, and renders the
forward-looking selection ranking ("what will I be in next?"), for both absolute
and decoupled/breadth TAA shapes.
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/excel.py`, `docs/layers/analytics.md`,
`docs/layers/presentation.md`, `docs/DECISIONS.md`, plus tests
(`tests/analytics/test_analytics.py`, `tests/presentation/test_excel.py`,
`tests/test_contracts.py`).
**Prerequisite:** #202 (LANDED, PR #204, `main 37a5266`) — the terminal in-flight
LBP score is now refreshed to the latest available prices, making the Current
Model Signal block truthful. No open code dependency remains.
**Branch:** feat/model-trades-view  (this PR closes #112)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Before committing live capital, the backtest summary says a model is *good*, not
what to *hold on Monday*. This adds one new Excel tab, **Trades**, that closes
that gap by carrying three distinct kinds of row, each handled on its own terms:

1. **Trade log** — one row per holding *episode* (a maximal run of consecutive
   periods with the same held asset and possession), so returns read
   trade-by-trade rather than period-by-period. Anchored on PortfolioVisualizer's
   (PV) "Model trades" export.
2. **Open Trade row** — the currently held episode, shown open-ended and, when
   the terminal period is in-flight, as a *partial* (month-to-date) row with an
   as-of note. This is what you hold right now.
3. **Current Model Signal block(s)** — the forward-looking selection ranking
   (composite score + rank + winner) as of the latest available close, replicating
   PV's "Model Signals" UI section. Answers "what will I be in next?".

The computation (episode collapsing, per-trade compounding, excess return, signal
ranking) lives in **Analytics** and produces new contract type(s) in
`contracts.py`; **Presentation** renders them with zero computation, per the hard
rules.

## Scope

**In:**
- New contract types in `contracts.py`: `ModelTrade`, `SignalRankRow`,
  `SignalBlock`, `CurrentModelSignal`, `ModelTradesReport`; a new optional
  `trades_report` field on `MetricsResult`.
- Analytics: build `ModelTradesReport` (trade log + open position + current
  signal ranking) on the top-level model `MetricsResult`, for TAA models only.
- Presentation: a new **Trades** worksheet, placed **between Metrics and
  Possession**, rendering the trade log, the Open Trade row, and the Current
  Model Signal block(s), including the two-block decoupled/breadth shape.
- Both strategy shapes: **absolute** (single ranked table from the possession
  universe) and **decoupled/breadth** (possession-gate block + offensive-selection
  block).
- Docs: `analytics.md`, `presentation.md`, a `DECISIONS.md` addendum.

**Out (deferred / non-goals):**
- **Min/Max P&L column** — deferred (see Deferred; definition recorded there for a
  clean later pass).
- **Per-lookback score grid** in the signal block — deferred. TASSALL retains only
  the composite `lbp_score` per ticker (`lbp.py` discards per-length components);
  the full PV per-lookback grid would reopen the Indicator contract and is a
  separately scoped change. This spec renders composite score + rank + winner
  (**Option A**).
- Transaction costs / turnover / Cost Adjusted Return (deferred upstream,
  `simulation.py:38`; nothing computes them).
- Trade Type and Asset Performance columns (dropped per the issue).
- #203 interior-month LBP staleness (not a dependency: the signal block reads only
  the terminal bucket, and the trade log keys off holdings/allocations, not raw
  historical LBP scores).
- ASSET / PORTFOLIO trade logs (no rotation to log); CLI/web surfaces beyond the
  Excel workbook; TestFol.io / BestFolio parity.

## Design

### New contract types (`contracts.py`, Analytics section)

All in `contracts.py` (hard rule — nowhere else). Return fields are decimal floats
(0.10 = 10%), consistent with `MetricsResult`.

```python
@dataclass
class ModelTrade:
    """
    One holding episode in a model's trade log — a maximal run of consecutive
    trading-frequency periods with the same held (possession, asset). A new
    episode starts when the held asset changes OR possession flips
    (offensive<->defensive); on classic single-universe models a flip always
    coincides with an asset change, so output matches PV row-for-row, and the
    rule only splits the decoupled edge case (same ticker held under both
    sleeves) into two unambiguous rows.

    Returns compound the model's / benchmark's period returns over the episode's
    periods (prod(1+r) - 1). is_open marks the final, currently held episode;
    is_partial marks that its terminal period is in-flight (returns are
    month-to-date), with as_of naming the backing data date. Closed episodes have
    is_open=is_partial=False and as_of=None.
    """
    number: int              # 1-based sequence in hold order
    start_date: date         # first period of the episode
    end_date: date           # last period; == start_date for a one-period episode
    duration: int            # count of trading-frequency periods held
    possession: str          # "offensive" | "defensive" | "cash"
    asset: str               # held ticker (e.g. "SPY", "CASH")
    model_return: float      # compounded model return over the episode
    benchmark_return: float  # compounded benchmark return over the same periods
    excess_return: float     # model_return - benchmark_return
    is_open: bool = False
    is_partial: bool = False
    as_of: date | None = None


@dataclass
class SignalRankRow:
    """
    One candidate asset in a Current Model Signal ranking block. score is the
    composite lbp_score of the block's universe at the terminal (as-of) period;
    rank is 1-based best-first (PERF: higher score better; RANK: lower better);
    is_winner marks the selected asset (rank == 1 among eligible candidates).
    """
    ticker: str
    score: float
    rank: int
    is_winner: bool


@dataclass
class SignalBlock:
    """
    One ranked selection table in the Current Model Signal section. weighting
    ("PERF" | "RANK") drives the score number format and rank direction. rows are
    ordered best-first. title names the block ("Selection" for absolute;
    "Possession Gate" / "Offensive Selection" for decoupled/breadth).
    """
    title: str
    weighting: str
    rows: list[SignalRankRow]


@dataclass
class CurrentModelSignal:
    """
    The forward-looking selection ranking as of the terminal signal date. blocks
    has one entry for absolute-momentum models (the possession universe, which by
    construction contains offensive + risk-free), or two for decoupled/breadth
    models (possession gate, then offensive selection). signal_date is the latest
    available close (<= Model.end_date), matching PV's Signal Date.
    """
    signal_date: date
    blocks: list[SignalBlock]


@dataclass
class ModelTradesReport:
    """
    The complete Model Trades surface for one model run. trades is the closed
    trade log with the currently open episode appended last (is_open=True).
    current_signal is the forward-looking ranking, or None for strategies with no
    signal pipeline.
    """
    trades: list[ModelTrade]
    current_signal: CurrentModelSignal | None
```

Add one optional field to `MetricsResult` (alongside `allocation_stats`):

```python
    # Model Trades surface (trade log + open position + current signal),
    # populated by AnalyticsLayer.compute() on the top-level model result only.
    # None for the benchmark/universe/asset nested results and for strategies
    # with no signal pipeline (ASSET/PORTFOLIO).
    trades_report: "ModelTradesReport | None" = None
```

### Analytics computation (`analytics.py`)

Add `_compute_trades_report(result, model)` and call it in `compute()` after
`allocation_stats`, gated on the signal pipeline having run:

```python
    if result.indicator_data is not None and result.indicator_data.by_universe:
        metrics.trades_report = _compute_trades_report(result, model)
```

**Inputs (all already on `BacktestResult`, all shift-corrected / live-window):**
- `result.allocations.possession` — date → "offensive"/"defensive"/"cash"/NaN
  (held this period).
- `result.allocations.chosen_assets["final_asset_1"]` — date → held ticker.
- `result.period_returns` — model return per period (live, NaN-free).
- `result.period_returns_df[bm_ticker]` — benchmark return per period (may carry a
  trailing execution-gap NaN).
- `result.indicator_data.by_universe[...]` — terminal-row `lbp_score` per ticker.
- `result.price_data.prices.index[-1]` — last available close (bounded by
  `end_date`), the as-of / signal date.
- `model.taa_config` — `possession_mode`, per-universe `lbp(...).weighting`.

**Trade-log segmentation** over the live index (order-preserving):
1. Build the per-period key `(possession, asset)`; a live-window period always has
   both (post-warmup). Treat a "cash"/TIMEOUT period as its own key.
2. Start a new episode whenever the key changes from the previous period.
3. For each episode: `start_date` = first period, `end_date` = last period,
   `duration` = period count, `possession`/`asset` from the key,
   `model_return = prod(1 + period_returns[episode]) - 1`,
   `benchmark_return = prod(1 + bm[episode].dropna()) - 1`,
   `excess_return = model_return - benchmark_return`.
4. Number episodes 1..K in hold order.

**Open Trade / partial determination:** the final episode is `is_open=True`. It is
`is_partial=True` iff its terminal period label is strictly after the last
available close (`period_returns.index[-1] > prices.index[-1]`), i.e. the terminal
month is in-flight; then `as_of = prices.index[-1].date()`. When `end_date` is a
completed period boundary (e.g. `end_date = 2026-07-31`, last close `2026-07-31`),
the final episode is fully closed: `is_open=True`, `is_partial=False`,
`as_of=None`. This makes the partial row appear only when genuinely in-flight and
respects `end_date` automatically (prices never extend past it).

**Current Model Signal ranking** — read the terminal (as-of) row of the relevant
`indicator_data.by_universe[universe]` frame's `lbp_score`, per ticker:
- `signal_date = prices.index[-1].date()` (<= `end_date` by construction).
- Rank direction by that universe's `LbpConfig.weighting`: PERF → higher score is
  rank 1 (`ascending=False`); RANK → lower score is rank 1 (`ascending=True`).
  Reuse the same direction the Signal layer selects with, so the block's rank-1
  ticker equals the actual signal winner. NaN scores (ineligible tickers) are
  excluded from ranking and ordered last (not winners).
- **Absolute** (`possession_mode == ABSOLUTE`): one `SignalBlock` titled
  "Selection" from the possession universe (which contains offensive + rf), using
  `taa_config.lbp(Universe.POSSESSION).weighting`.
- **Decoupled/breadth** (`possession_mode == BREADTH`): two `SignalBlock`s —
  "Possession Gate" from the possession universe (canary inputs, its own
  weighting) and "Offensive Selection" from the offensive universe (offensive
  weighting). This is additive to #185 (the Possession tab still shows only the
  gate inputs), not a redo.

`current_signal` is None only when no signal pipeline ran (already gated out).

This is arithmetic over series already produced upstream — no look-ahead
(`shift(1)` was applied in Allocation), no resampling (owned by Indicator), no
warmup handling (Simulation): Analytics reads the finished live-window frames.

### Presentation (`excel.py`)

Add `write_trades_sheet(wb, metrics, model, styles)` and call it in `render()`
**between** `write_metrics_sheet(...)` and `write_possession_sheet(...)`, so tab
order becomes:

```
Model | Parameters | Metrics | Trades | Possession | Offensive | Defensive | assets
```

Gate: render the sheet only when `metrics.trades_report is not None` (mirrors the
possession-pipeline gate; ASSET/PORTFOLIO get no Trades tab). Zero computation —
every value comes from `ModelTradesReport`.

Trades sheet layout (top to bottom, following PV's single Model Trades page):
1. **Trade log table** — heading, then one row per closed `ModelTrade` with
   columns: `# · Start Date · End Date · Duration · Possession · Asset · Model
   Return · Benchmark Return · Excess Return`. Reuse existing number/percent/date
   formats and the sign CF used elsewhere on return columns. Possession cell uses
   the existing orange (offensive) / blue (defensive) fills from the Possession
   tab's palette (`_CLR_*`); a "cash" possession uses no fill.
2. **Open Trade row** — the final `is_open` `ModelTrade`, visually separated
   (e.g. a labeled sub-heading "Open Trade"), End Date shown open (blank or an
   "open" marker). When `is_partial`, append an as-of note in the spirit of PV's
   Monthly/Annual Returns, e.g. `"partial — includes returns through {as_of}"`.
3. **Current Model Signal block(s)** — a "Current Model Signal" heading, then each
   `SignalBlock`: a sub-heading (its `title`) and a small table with columns
   `Rank · Asset · Score` ordered best-first, the winner row highlighted with the
   existing Excel 'Good' winner style (`_CLR_GOOD_*`). Score number format follows
   `weighting`: PERF → `0.00%` with green/red sign CF; RANK → `0.00`, no sign CF
   (matching the Possession tab's score conventions). Include the `signal_date` in
   the heading (e.g. `"Current Model Signal — as of {signal_date}"`).

Keep all hex in the existing `_CLR_*` palette block; add none inline. Add sheet/
column layout constants near the existing Possession-tab constant block. Follow
the em-dash-free house style in all headings/notes (plain hyphens).

### No behavior change to existing surfaces

The trade log and signal ranking are read-only derivations. No metric, no existing
tab, and no Run Summary field changes. This is purely additive.

## Implementation

Single PR, in dependency order:
1. `contracts.py` — add the five dataclasses and the `MetricsResult.trades_report`
   field.
2. `analytics.py` — `_compute_trades_report` + helpers (segmentation, per-episode
   compounding, signal-block ranking); wire into `compute()`.
3. `excel.py` — `write_trades_sheet` + table/block builders + tab placement +
   layout constants.
4. Docs + tests.

Keep each new function within the xenon budget (see Constraints); factor
segmentation, per-episode metrics, and signal-block building into separate helpers
rather than one large function.

## Tests

Per `docs/AGENTS.md` testing conventions. Add unit coverage:

**Analytics (`tests/analytics/test_analytics.py`):**
- **Segmentation:** a synthetic `BacktestResult` whose holdings rotate
  (e.g. SPY → SPY → VEU → BND) collapses to the correct episodes with right
  `start_date`/`end_date`/`duration`.
- **Boundary rule — possession flip on same ticker:** a decoupled case holding the
  same ticker under offensive then defensive splits into two rows, each with the
  correct unambiguous `possession`.
- **Per-trade returns:** `model_return`/`benchmark_return` equal
  `prod(1+r)-1` over the episode; `excess_return` is their difference; a trailing
  benchmark NaN is dropped, not propagated.
- **Open/partial:** end_date mid-period → final episode `is_open` and `is_partial`
  with correct `as_of`; end_date on a period boundary → `is_open` but
  `is_partial=False`, `as_of=None`.
- **Absolute signal block:** one block, winner == the Signal layer's actual pick,
  PERF vs RANK rank direction correct, NaN-score ticker excluded and never winner.
- **Decoupled/breadth signal blocks:** two blocks (gate + offensive selection)
  with the offensive block ranked in the offensive universe; each block's weighting
  taken from its own universe.
- **Gating:** ASSET/PORTFOLIO (no signal pipeline) → `trades_report is None`;
  `current_signal is None` never crashes the log build.
- **Neutrality:** adding the report leaves every existing `MetricsResult` field and
  the `TestPVVerification` goldens unchanged.

**Presentation (`tests/presentation/test_excel.py`):** round-trip with openpyxl —
- the Trades sheet exists and sits between Metrics and Possession in tab order;
- the log table has the nine decided columns and one row per closed trade;
- the Open Trade row renders with the as-of note when partial;
- an absolute model renders one signal block, a breadth model renders two, and the
  winner cell carries the 'Good' style;
- ASSET/PORTFOLIO models produce no Trades sheet.

**Contracts (`tests/test_contracts.py`):** the new dataclasses instantiate with the
documented field types/defaults.

Acceptance: full suite green; a real CLI run (`tassall TDM --excel-results` for the
absolute shape and a decoupled/breadth model for the two-block shape) opens a
workbook whose Trades tab matches PV row-for-row on the trade log and shows the
correct as-of signal ranking; completed-run metrics and Run Summary unchanged.

## Constraints

- **Layer boundaries:** all computation in Analytics; Presentation does zero
  computation (annual-resample-style grouping is the only sanctioned exception and
  is not needed here). No `shift`, no resample, no warmup logic in the new code.
- **contracts.py** holds every new dataclass; do not define them in a layer
  package.
- **xlsxwriter only** in `src` (openpyxl only in tests for round-trip).
- **xenon complexity gate:** max-absolute **B**, cyclomatic complexity **<= 10**;
  factor helpers to stay under budget.
- **No em-dashes** in code, comments, headings, or notes — plain hyphens.
- Registry keys, existing contracts, and existing tabs are untouched.

## Docs

Update in the same PR:
- `docs/layers/analytics.md` — new "Model Trades surface" producer note
  (trade-log segmentation, per-episode compounding, signal-ranking direction,
  TAA-only gating) and `trades_report` on the output contract.
- `docs/layers/presentation.md` — the Trades tab (placement between Metrics and
  Possession, the three sections, gating, CF conventions), and the tab-order line.
- `docs/DECISIONS.md` — a dated addendum: the Model Trades view, the trade-boundary
  rule (asset change OR possession flip), Option A composite-only signal block, and
  the Min/Max P&L / per-lookback-grid deferrals. Newest-first; do not edit prior
  entries.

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

- **Min/Max P&L column.** Definition for the later pass (from PV): the intra-trade
  extremes of unrealized P&L over the holding period — the deepest drawdown (Min)
  and highest run-up (Max) reached between entry and exit, as a percentage range
  relative to portfolio value at the start of the trade. Compute over the model's
  compounded return path within the episode (running `cumprod(1+period_returns)`);
  Min = `min(path) - 1`, Max = `max(path) - 1`. Reduces to the held asset's path in
  the single-asset case; generalizes to blended sleeves.
- **Per-lookback score grid** in the signal block (full PV Model Signals parity).
  Requires the Indicator layer to retain per-length `perf` components (new
  field/contract); reopens a layer contract, so separately scoped.
- Transaction costs / turnover / Cost Adjusted Return; Trade Type; Asset
  Performance; ASSET/PORTFOLIO trade logs; #203 interior-month generalization;
  CLI/web surfaces; TestFol.io / BestFolio parity.
