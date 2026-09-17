# Simulation Layer

**Pipeline position:** Consumes `AllocationSeries` + `PriceData` (+ carried
contracts) + `Model`, produces `BacktestResult`
**Status:** Built ✓ — PV-verified
**Entry point:** `src/tassall/simulation/simulation.py` — `SimulationLayer` class
**Output contract:** `BacktestResult` (defined in `src/tassall/contracts.py`)
**Last synced with code:** 2026-08-17

---

## Responsibility

"The Game Clock": truncate the warmup window (the pipeline's **single
truncation point**), apply weights to asset period returns, compound
portfolio value from `start_balance`, and assemble `BacktestResult` —
including the four unified derived DataFrames the Analytics and Presentation
layers are built on.

**Invocation:** every strategy family calls `SimulationLayer.run()` directly
— TAA strategies via `TAABaseStrategy` after the full signal pipeline, and
buy-and-hold strategies with their own constant/target-weight
`AllocationSeries` plus stub contracts. This is the one pipeline layer no
strategy bypasses.

**Not this layer's job:** `shift(1)` (already applied by Allocation),
transaction costs/slippage (deferred), TIMEOUT/cash special-casing (the dot
product handles a cash row for free once Decision emits one), resampling
`PriceData.returns` (never — see Layer Decisions).

---

## Files

```
src/tassall/simulation/
    __init__.py
    simulation.py    ← SimulationLayer.run() + all helpers
```

---

## Contracts

### Input

All types defined in `contracts.py`; producing behavior in each layer's doc.

- **`AllocationSeries`** (behavior: `allocation.md`, or built directly by
  `buy_and_hold.py`). Properties relied on: `weights` rows sum to 1.0
  (non-warmup) or are NaN (warmup); the weights index is the
  **authoritative** rebalance date sequence. TAA allocations also carry
  shifted offensive and defensive picks in `chosen_universe_assets`; empty
  buy-and-hold dictionaries omit those sleeve columns.
- **`PriceData`** (behavior: `market-data.md`). `signal_close` reads only
  `prices`. `next_close` derives reporting boundaries and each period's anchor
  from `prices`, then reads the next genuine observation from
  `execution_prices` using `native_observations`. The object is carried into
  `BacktestResult` unchanged.
- **`IndicatorData` / `SignalData` / `DecisionData`** — carried into
  `BacktestResult` unchanged for Analytics/Presentation. Indicator scores are
  also read for per-role leading selectability. `SignalData` is not read for
  sleeve returns.
- **`Model`** (hydration behavior: `model-store.md`). Fields read:
  `start_date` (truncation point), `start_balance`, `trading_frequency`,
  `trade_execution`, `risk_free_ticker`,
  `benchmark_ticker`, and every ticker-list field (via
  `_resolve_asset_tickers` — the union that decides which per-asset
  columns exist, including `Model.tickers` for ASSET/PORTFOLIO models).

### Output

**`BacktestResult`** — canonical definition, the unified-frame column-key /
NaN-policy table, the always-invested-hypothetical semantics, and the
per-asset column universe all live in the class docstring in
`src/tassall/contracts.py` (alongside the `COL_KEY_*` constants).

Producer note: the per-asset column set comes from
`_resolve_asset_tickers(model)` in this layer — a ticker missing from that
union never reaches Analytics or the Excel per-asset tabs (the 2026-07-16
missing-GSG-tab bug).

---

## Pipeline — `SimulationLayer.run(...)`

1. **Truncate warmup** — drop weights rows where `date < model.start_date`.
   The only truncation in the pipeline; everything downstream aligns to the
   surviving "live" index. This pre-clip index, without a separate end-date
   filter, is the authoritative grid for leading asset shortfalls.
2. **Execution prices.** `signal_close` is an explicit legacy fast path and
   runs the existing `prices.resample(trading_frequency).last()` operation
   unchanged. For `next_close`, reporting boundaries and the in-period anchor
   come only from the signal frame. For each ticker independently, the sampler
   vectorizes all boundary lookups, advances one position along that ticker's
   genuine native-observation index, and reads that value from the isolated
   execution frame. Sampled values keep the period-boundary reporting labels.
3. **Asset returns** — `pct_change(1)` on sampled period prices, reindexed to
   the live weights index via ffill on the legacy path. `next_close` disables
   endpoint filling so a missing execution price cannot fabricate a return.
   Both return endpoints shift: period t earns the return from the next genuine
   close after R(t-1) through the next genuine close after R(t).

   **3a. Resolve an unexecutable `next_close` tail.** A period is executable only
   when every nonzero-weight ticker for that row plus the risk-free ticker has a
   valid execution return. For an `open_run` whose final strict boundary sample
   fails specifically because no genuine session follows its anchor, mark that
   final cell to the bounded signal frame's latest period close. Missing
   execution prices and missing prior endpoints never receive this fallback.
   Historical tails and genuine open-run gaps still clip after the last
   executable period. `end_shortfall` combines a preserved execution-clip flag
   with the requested-window comparison; only an unreached future-window gap is
   suppressed for `open_run`. Benchmark and non-held reference columns do not
   resize the grid; a missing trailing benchmark execution remains NaN.

   **3b. Clip dead zones** (2026-07-19) — leading/trailing runs of live
   periods where the ENTIRE traded universe is dark are dropped: a period
   is dead when no weights-column ticker has genuine data in it per
   `PriceData.availability` (the pre-ffill mask), or the weights row is
   all-NaN. Availability, not returns, is the signal — a leading NaN
   return can also mean "no warmup anchor" (normal, must not clip), and a
   trailing stale-ffilled price yields 0.0 returns. Internal dead periods
   are kept (step 4's NaN→0.0 rule). A single late-joining ticker clips
   nothing while any other traded asset is alive. All-dead → `ValueError`
   (fail fast). The result records `effective_start` / `effective_end`
   (first/last simulated period) and `start_shortfall` / `end_shortfall`
   flags — frequency-granular comparison vs the requested window (ME:
   year-month; W-*: ISO week; D/B: > 4 calendar days), mirroring
   `_check_coverage`'s convention. The clip count and effective-window
   shortfall are logged at DEBUG (the user-facing gap signal is the
   orchestrator `DATA GAP` WARNING plus the Run Summary `*` date-cells).
   Composite PORTFOLIO eligibility is expressed upstream by Strategy as
   all-NaN weight rows. Simulation still owns edge clipping: leading/trailing
   rows move the effective bounds, while internal rows remain in the timeline.
4. **Portfolio period returns** — row-wise dot product
   `sum(weights[t] × asset_return[t])`. NaN asset returns in live periods
   are treated as 0.0 ("hold at prior value"), logged at DEBUG per affected
   period — the model series itself is guaranteed NaN-free.
   Simulation exposes the risk-free column as required
   `BacktestResult.rf_period_returns` on the same execution basis and effective
   period index.
5. **Compound** — `portfolio_value = start_balance × cumprod(1 + r)`.
6. **Unified derived DataFrames** — one column universe shared by all four
   frames (see Contracts → Output): per-column period returns → compounded
   values → drawdowns (`(v − cummax) / cummax`) → calendar-year compound
   returns (integer-year index). Offensive and defensive sleeve returns use
   each period's shifted `AllocationSeries.chosen_universe_assets` slot 1.

---

## Warmup Truncation — The Invariant

- Market Data, Indicator, Signal, Decision, and Allocation all operate on
  the full window including warmup.
- Truncation happens **once**, here, at `model.start_date`. The dead-zone
  clip (step 3b) is part of the same ownership. Strategy may mark composite
  periods ineligible with all-NaN weights, but does not delete period rows.
- Analytics and Presentation never see warmup data or edge dead zones;
  they read the effective window from `BacktestResult`, never recompute it.
- `period_returns[0]` is a real first-period return, not zero — the last
  warmup period-end price anchors the first `pct_change`. (Exception: when
  the traded universe itself starts mid-window, the first effective period
  has no prior price and compounds as 0.0 via the step-4 rule.)

---

## Layer Decisions

Condensed from `docs/DECISIONS.md` (full rationale there):

- **Warmup truncation owned exclusively here** — a single auditable
  truncation point; upstream layers keep warmup rows for valid indicator
  computation and debugging.
- **Dead-zone clipping owned here too** (2026-07-19) — "asset joins late"
  (preserved: zero-filled per-ticker rows keep the hub-spoke shape) is
  distinct from "the model doesn't exist yet" (whole traded universe dark
  → not a backtest period, clipped). Keeping dead edges was silently
  diluting every metric (GSG: 103 flat months → CAGR −1.99% reported vs
  −2.83% real). See `docs/decisions/2026-07.md` and
  `docs/specs/2026-07-19-fix-effective-window.md`.
- **Resample prices, not returns** — period returns come from
  `pct_change` on period-end prices; resampling daily returns would
  discard intra-period compounding.
- **`signal_close` is the bit-for-bit compatibility path** — it uses the
  legacy signal frame, resample, `pct_change`, and weights-index ffill
  operations verbatim. `next_close` is isolated and never changes signals or
  reporting labels.
- **Weights index is authoritative** — asset returns are reindexed to it
  (ffill) rather than the other way around; calendar authority lives with
  the rebalance schedule, not any one data source.
- **Live-window NaN returns → 0.0, logged at DEBUG** (model portfolio only) —
  a data gap holds the position at prior value rather than poisoning the
  compounded series; the gap is surfaced by the orchestrator `DATA GAP`
  WARNING, so the Simulation-layer restatement stays at DEBUG (2026-07-22).
- **NaN stays NaN in per-asset/universe columns (Decision 7)** — the
  unified frames preserve gaps so Analytics/Presentation see honest
  history; only the model (never-NaN by construction) and benchmark differ.
  Benchmark internal gaps remain 0.0-filled, but a `next_close` trailing
  execution gap stays NaN for Analytics to align explicitly.
- **Universe columns are always-invested hypotheticals** — the offensive/
  defensive columns hold the prior period's #1 universe pick regardless of
  actual possession stance (Option A decision). The shifted picks come from
  Allocation, so each return is realizable with information available before
  that period began.
- **SimulationLayer assembles `BacktestResult`** — not the Orchestrator;
  the layer that computes the series owns the contract construction.
- **`indicator_data` carried on `BacktestResult`** — originally deferred,
  added when Presentation first needed LBP scores; all three signal tabs now
  consume the carried-forward universe frames.
- **Dot-product design absorbs future cash rows** — when Decision's
  TIMEOUT lands, a risk-free-weighted row simulates correctly with no new
  code here.

---

## Deferred / Future

### Membership-aware leading diagnostics (#199)

Leading asset shortfalls begin at a ticker's first membership window inside
the simulation and count only membership-active periods. Pre-membership dates,
gaps between membership windows, and wholly future memberships are silent.
The diagnostic is aggregate per ticker and role across all active membership
periods. A shortfall is membership-explained when the ticker becomes usable at
least once inside that aggregate window; a ticker with no usable score or
availability anywhere remains unexplained. The Orchestrator logs explained
detail at INFO and includes it in one per-run WARNING summary.

- **Transaction costs and slippage** — would deduct at rebalance events
  (detectable as `weights[t] != weights[t-1]`).
- ~~Legacy helpers pending removal decision~~ — removed 2026-07-18: the
  pre-unification `_compute_benchmark_value` and
  `_compute_annual_asset_returns` (and their tests) are gone; the unified
  benchmark column and `annual_returns_df` are the only implementations.
  Same change fixed `annual_returns_df`'s all-NaN-year behavior
  (`prod(min_count=1)` — a column with no valid periods in a year is now
  NaN instead of a fabricated 0.0%).

---

## Debugging

Truncation counts, period-price row counts, asset-return heads, unified
frame column lists all log at DEBUG via
`logging.getLogger("tassall.simulation")` — enable with the CLI `--debug`
flag.
