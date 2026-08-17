# `trade_execution` — realistic execution as a binary next-close switch (#196)

**Type:** feat - a binary Model enum that realizes each period's return at the signal-day close (current, unachievable) or the next session's close (achievable), superseding #113's numeric `execution_offset`.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/orchestrator.py`, `src/tassall/market_data/market_data.py`, `src/tassall/simulation/simulation.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/cli.py`, `src/tassall/presentation/excel.py`, `configs/defaults.ini`, `docs/layers/simulation.md`, `docs/layers/market-data.md`, `docs/layers/analytics.md`, `docs/layers/model-store.md`, `docs/layers/presentation.md`, `docs/MODEL-CONFIG.md`, `docs/USAGE.md`, `docs/DECISIONS.md`, plus tests.
**Branch:** feat/trade-execution  (this PR closes #196)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Fix the trade-execution backtesting bias (you cannot trade a close at its own
close value) with a **binary** realism switch, not a numeric dial. `trade_execution`
is a string enum: `signal_close` (default, current unachievable behavior) or
`next_close` (trade at the next session's close after the signal). This supersedes
#113's `execution_offset` (0..5, sweepable), which was over-scoped: execution
timing is binary, values >1 model no real scenario, and sweeping execution timing
to optimize it is an overfitting trap. The "which timing is robust" question is
the signal day, which is `signal_offset` (#194), a separate axis.

### Reuse, don't rebuild

The architecture for this already exists, fully implemented and reviewed, on the
local `feat/execution-offset` branch (#113, its single implementation commit).
**Port the surviving pieces from there and simplify the offset to a fixed single
session.** Inspect that branch directly (e.g. `git show feat/execution-offset:<path>`
or `git diff main..feat/execution-offset -- <path>`). This is a reuse-and-simplify,
not a fresh build; the branch is cut off `main` (owner decision) and the surviving
code is ported over, not merged.

## Scope

**In:**
- `trade_execution: str = "signal_close"` Model enum (`signal_close` | `next_close`),
  hydrated/validated in Model Store, defaulted in `configs/defaults.ini`, validated
  on the CLI override path, and registered as a scalar-enum sweep field.
- Simulation: `signal_close` runs the verbatim legacy path (bit-for-bit); `next_close`
  samples each ticker's first genuine session after the period boundary, with
  required-set trailing clip and Simulation-owned `rf_period_returns`.
- Market Data: an isolated, fixed one-session execution tail + native-observation
  provenance + a first-post-end terminal proof, built only for `next_close`.
- A window-aware, fail-loud gate: `next_close` on data that is not daily across the
  run window raises `FrequencyCompatibilityError`.
- Analytics: risk-free consumed from the contract; benchmark trailing-NaN alignment.
- PORTFOLIO rejects `next_close`.
- Presentation records the setting in the workbook.
- Docs across the touched layers + a `DECISIONS.md` addendum.

**Out (deferred / non-goals):**
- Any numeric offset, values beyond the two enum members, sweeping execution timing
  as an optimization target, and the generic scalar-int sweep unwrap (and the
  incidental `num_assets` sweepability it enabled) - **not** ported from #113.
- The 401k asymmetric sell/buy out-of-market gap (deferred; per-leg feature).
- The next-session-**open** (OHLC) variant (deferred; a future third enum value).
- `signal_offset` and the day-of-month robustness sweep (#194).

## Design

### The field and its validation

Add to `Model` (`contracts.py`, "Execution — all strategies" block, beside
`trading_frequency`):

```python
trade_execution: str = "signal_close"  # signal_close | next_close
```

Define enum constants and an allow-set in `contracts.py` (mirroring
`POSSESSION_MODE_*` / `ALLOWED_MODEL_STATUSES`):

```python
TRADE_EXECUTION_SIGNAL_CLOSE = "signal_close"
TRADE_EXECUTION_NEXT_CLOSE = "next_close"
ALLOWED_TRADE_EXECUTION = frozenset({TRADE_EXECUTION_SIGNAL_CLOSE, TRADE_EXECUTION_NEXT_CLOSE})
```

Validate the value against `ALLOWED_TRADE_EXECUTION` on **both** entry points
(a shared validator), because CLI overrides bypass Model Store hydration:

1. Model Store hydration (`_hydrate`, near `num_assets`, line ~581) - read the raw
   value (default `signal_close`), validate membership with a per-model `ModelError`.
2. Override resolution - validate `trade_execution` after `--set` / `--sweep` in
   `_resolve_override_value` / a post-override check.

PORTFOLIO exclusion: if `model.portfolio_config is not None` and
`trade_execution != TRADE_EXECUTION_SIGNAL_CLOSE`, raise a clear `ModelError`.
Enforce after overrides too. (ASSET and TAA support `next_close`.)

### Two calendars, one reporting grid

`next_close` decouples the signal calendar (Indicator momentum on period-end closes;
unchanged, `shift(1)` stays put) from the execution calendar. **Reporting stays on
the period calendar** (PV labels `1998-01`, `1998-02`, ...); `next_close` changes only
which price realizes each period's return, not the row's date label. This applies to
all realized columns (model, benchmark, per-asset, sleeves) and to the risk-free.

Values are **signal-relative** by definition: `signal_close` = the close of the day
the signal was computed; `next_close` = the next session's close after it. With the
signal pinned at the period end today, `signal_close` is the period-end close and
`next_close` is the next daily session after it. (When `signal_offset` (#194) later
moves the signal day, `next_close` remains "one session after the signal"; that
wiring is #194's.)

### Price surfaces (port from #113, fixed one-session tail)

Two daily price frames, as in #113:

1. **Signal frame** - `PriceData.prices`, windowed `<= end_date`, unchanged. Indicator
   lookbacks, reporting, and the `signal_close` path read this and only this.
2. **Execution frame** - the signal frame plus a **fixed** post-end tail, built only
   for `next_close`, read only by the sampler. Because the lag is one session, the tail
   horizon is a fixed `end_date + EXECUTION_MAX_NATIVE_GAP_DAYS` (10) calendar days -
   no `execution_offset` factor.

`signal_close` performs **no** overfetch and never materializes the execution frame.

`PriceData` gains (port and keep): the execution frame, per-ticker non-NaN /
validity-bounded native-observation provenance, and a **terminal-status proof** - here
just the **first** genuine native observation strictly after `end_date`, or a
none-exists marker (the #113 first-`MAX_EXECUTION_OFFSET` list collapses to first-one).
The `PriceData` cache key includes `trade_execution` so a `signal_close` and a
`next_close` run at the same window do not share a cached matrix.

### Simulation

- **`signal_close`: legacy fast path.** Run the existing `_compute_period_prices` /
  `_compute_asset_returns` verbatim. Bit-for-bit identical to current behavior by
  construction (this is #113's N=0 path).
- **`next_close`: per-ticker sampling.** For each realized ticker, derive the period
  boundaries and the last in-period anchor from the **signal frame**, then read the
  **next** genuine native observation (one session forward) from the **execution frame**.
  Port #113's sampler with the offset fixed at 1. Reporting index unchanged.
- **Trailing clip on the required set** (held tickers with nonzero weight + risk-free):
  when the final period lacks a next session (e.g. a live run whose last boundary has
  no next daily bar yet), clip the authoritative weights index before the return reindex
  and set `end_shortfall` explicitly. Reference/hypothetical columns that are not held
  go NaN in their own column without shortening the grid.
- **`rf_period_returns`** produced on the `BacktestResult` contract on the same
  execution basis, non-NaN across the effective window (risk-free is in the required set).
- **Benchmark trailing NaN**: fill internal gaps but preserve a trailing `next_close`
  execution gap as NaN (not 0.0-filled).

Look-ahead safety is unchanged from #113: `next_close` settles strictly after the
signal, and Allocation's `shift(1)` is untouched.

### Window-aware fail-loud gate (owner decision: fail loud, not fallback)

`next_close` requires daily bars underneath. If the run window includes monthly-only
data (e.g. `start_date` pushed back into a spliced ticker's pre-daily era), there is no
"next session" to trade. The gate **fails loud** with `FrequencyCompatibilityError` -
it does **not** silently revert to `signal_close`. Silent fallback would yield results
labeled `next_close` that are actually `signal_close` over the monthly stretch, which is
the inconsistency this design rejects; and this is a config-vs-resolution incompatibility
(distinct from a leading-data *gap*, which stays flagged-but-kept). The whole run fails,
not a partial clip of the monthly era - honoring `next_close` on part of the window and
`signal_close` on the rest would be the same inconsistency. The user moves `start_date`
forward or sets `signal_close`.

Add the check inside `validate_frequency_compatibility` (the call site does not move),
gated on `trade_execution == next_close`. Port #113's cadence logic, simplified to the
single-session case:

- **Constraining ticker set:** reuse `_monthly_incompatible_tickers`'s set (traded +
  three universes + risk-free + benchmark; inflation excluded unless independently
  required), using the native provenance, not `availability` or the coarse
  `source_frequencies` primary-only label.
- **Window:** `[start_date - one trading period, end_date]` intersected with each
  ticker's genuine-observation span (exempts leading inception / `valid_from` gaps).
- **Pre-end rule:** fail if any native gap in that window is `> EXECUTION_MAX_NATIVE_GAP_DAYS`
  (10 calendar days; a gap of exactly 10 passes) or if the window holds fewer than
  `EXECUTION_MIN_NATIVE_OBS` (2) observations.
- **Tail rule (via the first-post-end terminal proof):** no genuine observation after
  `end_date` → data genuinely ends → pass (defer to the trailing clip); a first post-end
  observation whose gap from the last pre-end observation is `> 10` days → sparse/monthly
  tail → fail; within tolerance → pass.

Constants live in `contracts.py`: keep `EXECUTION_MAX_NATIVE_GAP_DAYS = 10` and
`EXECUTION_MIN_NATIVE_OBS = 2`; **drop** `MAX_EXECUTION_OFFSET`. The `ExecutionHorizonError`
defensive invariant collapses to a trivial single-session check; keep a minimal
Orchestrator-owned assertion (the proven first-post-end observation is within the fixed
horizon and fetchable) or drop it if it adds no value once the offset is fixed - implementer's
call, documented either way.

### Analytics (port from #113)

Consume the required `rf_period_returns` from the `BacktestResult` contract (delete the
local rf resample); no cross-layer Simulation import. Align the benchmark and
benchmark-relative metrics (correlation/beta) to the common non-NaN span so a trailing
benchmark execution gap does not propagate NaN, while the portfolio's own metrics keep
their full required-set window. At `signal_close` the values equal current behavior.

### CLI

- `--set trade_execution=next_close` works through the existing string-field path; add
  the shared enum validation.
- Register `trade_execution` in `_SCALAR_ENUM_FIELDS` so
  `--sweep trade_execution={signal_close,next_close}` runs a 2-value comparison through
  the existing enum-sweep path. **Do not** port the generic scalar-int sweep unwrap.

### Presentation

Add a `Trade Execution` row to the workbook "Simulation" params table (`excel.py`).

## Implementation

Tiers (each independently testable):

1. **Field + validation + config.** Enum + constants; hydrate/validate; both override-path
   validations + PORTFOLIO exclusion; `trade_execution: signal_close` in `configs/defaults.ini`.
   Default `signal_close` → no behavior change yet.
2. **Market Data.** Fixed one-session execution tail + cache key; native provenance +
   first-post-end terminal proof, built only for `next_close`.
3. **Simulation.** `signal_close` legacy path; `next_close` sampler; required-set trailing
   clip + explicit `end_shortfall`; `rf_period_returns` on the contract. Assert the
   `signal_close` bit-for-bit invariant.
4. **Analytics.** Consume `rf_period_returns`; benchmark common-span alignment.
5. **Gate.** Native-provenance + terminal signal, single-session window-aware fail-loud,
   gated on `next_close`.
6. **CLI + Presentation.** Enum-sweep registration; workbook row.
7. **Docs.**

## Tests

Per `docs/AGENTS.md` -> Testing Conventions.

- **Field/validation:** default `signal_close`; INI value hydrated; an illegal value
  rejected at hydration *and* on `--set` / `--sweep`; PORTFOLIO + `next_close` rejected
  (INI and override).
- **`signal_close` bit-for-bit:** identical to the pre-feature path - direct equality of
  the period-price frame and all final outputs across ME, W-*, D, and B, including labels
  differing from the last trading bar, per-column NaNs/stale fills, and the ffill-alignment
  path.
- **`next_close` sampling:** on a fixture where a ticker's next session price differs from
  its period-end close, the period return uses the next-session price; a union-calendar
  foreign row does not leak a stale price; reporting index unchanged.
- **Trailing clip:** a live-style window whose last boundary has no next session clips on
  the required set (held + risk-free) and sets `end_shortfall`; a non-held reference column
  just goes NaN; no fabricated ffilled return.
- **Gate (Matt's scenario):** `next_close` on a window that includes monthly-only data
  (spliced ticker with `start_date` in the pre-daily era) raises `FrequencyCompatibilityError`;
  the same model with `start_date` in the daily era passes; `signal_close` never triggers the
  gate; a leading inception/`valid_from` gap on otherwise-daily data does not raise; a
  data-genuinely-ends tail passes and clips in Simulation while a sparse tail fails.
- **rf contract:** Analytics consumes `rf_period_returns` (no Simulation import); non-NaN
  across the effective window; `signal_close` unchanged.
- **Benchmark trailing NaN:** a trailing benchmark execution gap does not clip the portfolio,
  keeps portfolio-only metrics on the full window, and does not corrupt benchmark /
  benchmark-relative metrics.
- **Presentation/CLI:** workbook records the value; `--set trade_execution=next_close` sets
  the enum; `--sweep trade_execution={signal_close,next_close}` yields two variants.

## Constraints

- xenon complexity gate: max-absolute **B**, cyclomatic complexity **<= 10**. The sampler,
  the gate, and the Market Data tail/provenance are the risks - keep the ported helpers
  decomposed.
- Full local CI gate set before pushing (ruff format, ruff check, mypy src/, pytest, xenon,
  pip-audit).
- Layer boundaries: `shift(1)` (Allocation) and warmup truncation (Simulation) unchanged; the
  `validate_frequency_compatibility` call site does not move; all dataclasses stay in
  `contracts.py`.
- No `camelCase`; lowercase kebab-case doc filenames; plain hyphens, no em-dashes.

## Docs

Update on close:
- `docs/layers/simulation.md` - `signal_close` legacy path + `next_close` per-ticker sampling
  + trailing clip.
- `docs/layers/market-data.md` - fixed one-session execution tail + native provenance +
  first-post-end terminal proof.
- `docs/layers/analytics.md` - risk-free from the contract + benchmark common-span alignment.
- `docs/layers/model-store.md` - the new validated enum + PORTFOLIO exclusion.
- `docs/layers/presentation.md` - the workbook Parameters row.
- `docs/MODEL-CONFIG.md` - `trade_execution` field row.
- `docs/USAGE.md` - execution timing note + `--set` / enum-sweep example.
- `docs/DECISIONS.md` - addendum: binary `trade_execution` (superseding the #113
  `execution_offset` design), signal-relative values, `signal_close` bit-for-bit invariant,
  fixed one-session tail, PORTFOLIO exclusion, window-aware fail-loud (no silent fallback).
  Do not edit older entries.

## Files

- `src/tassall/contracts.py` - `Model.trade_execution`; `TRADE_EXECUTION_*` constants +
  `ALLOWED_TRADE_EXECUTION`; `PriceData` execution tail + native provenance + first-post-end
  terminal proof; `BacktestResult.rf_period_returns`; keep `EXECUTION_MAX_NATIVE_GAP_DAYS` /
  `EXECUTION_MIN_NATIVE_OBS`, drop `MAX_EXECUTION_OFFSET`.
- `src/tassall/model_store/model_store.py` - hydrate/validate + PORTFOLIO exclusion.
- `src/tassall/orchestrator.py` - window-aware gate; override-path validation; minimal
  `ExecutionHorizonError` (or its removal).
- `src/tassall/market_data/market_data.py` - fixed one-session tail + cache key; native
  provenance + first-post-end terminal proof.
- `src/tassall/simulation/simulation.py` - `signal_close` fast path; `next_close` sampler;
  required-set trailing clip + shortfall; `rf_period_returns`.
- `src/tassall/analytics/analytics.py` - consume `rf_period_returns`; benchmark common-span
  alignment.
- `src/tassall/presentation/cli.py` - enum-sweep registration + override validation (no
  int-sweep unwrap).
- `src/tassall/presentation/excel.py` - workbook Simulation row.
- `configs/defaults.ini` - `[DEFAULT] trade_execution: signal_close`.
- `docs/...` as above; `tests/...` as above.

## Deferred

- Numeric offsets / values beyond the two enum members / execution-timing optimization sweeps.
- The generic scalar-int sweep unwrap and `num_assets` sweepability.
- 401k asymmetric sell/buy out-of-market gap.
- Next-session-open (OHLC) variant (a future third enum value).
- `signal_offset` day-of-month sweep (#194).
