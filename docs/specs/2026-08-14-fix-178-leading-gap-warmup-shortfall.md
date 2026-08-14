# Leading-edge availability must be score-based, not price-based (#178)

**Type:** fix - the leading data-gap guard is computed from prices in the Market
Data layer, so it is blind to assets that have data at `start_date` but cannot be
selected until their indicator warms up. The user is silently running models with
assets that are not participating for the first N periods.
**Files:** `src/tassall/contracts.py`, `src/tassall/simulation/simulation.py`, `src/tassall/orchestrator.py`, `src/tassall/presentation/excel.py`, `src/tassall/market_data/market_data.py`, and their tests; `docs/layers/simulation.md`, `docs/layers/market-data.md`, `docs/DECISIONS.md`
**Branch:** fix/leading-gap-warmup-shortfall  (this PR closes #178)
**Status:** draft v2 (review #1 folded; direction reworked; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The runtime guard that warns when a universe asset lacks coverage at the start of
the backtest is computed in `market_data._check_coverage()` from **price
availability**: it fires only when an asset's first non-NaN *price* is after
`start_date`. But the property the user actually needs flagged is
**selectability**: whether the asset has a valid *indicator score* at
`start_date`. A score requires the indicator's warm-up to be filled, so an asset
can have a price at `start_date` yet be unselectable for many periods after it.

Concrete example (TDM, VEU data begins 1970-01-30, 12-month LBP):

- `start_date=1970-01-01` -> VEU has a price at the window start, so the current
  price-based check emits **no warning** - even though VEU has no valid 12-month
  score until 1971 and cannot be selected for ~12 months.

Market Data cannot compute selectability without re-deriving the indicator's
effective-lookback math (the monthly-unit `* 21` daily conversion, the
per-(source, unit, trading) frequency matrix in
`src/tassall/indicators/lbp.py`). That re-derivation is exactly what the first
Codex spec review showed does not hold in general (`warmup_periods` is
`max(lbp_lengths)`, unit-agnostic - `model_store.py:933`). So the fix does not try
to compute the threshold up front; it reads the authoritative signal the
Indicator layer already produces.

**One root, two symptoms.** The Excel per-run summary highlights the Start Date
cell from the same price-based `CoverageGap` (`excel.py:1676`,
`has_leading = any(g.gap_type == "leading" ...)`), so it is blind to the warm-up
case too. Both the missing log warning and the missing highlight are the same
defect. The fix sources both from one score-based signal so they cannot diverge.

## Scope

In scope:

- A per-asset leading-shortfall signal derived from indicator scores (or, for
  buy-and-hold strategies with no indicators, from price availability), computed
  in the Simulation layer and carried on `BacktestResult`.
- The orchestrator's leading warning re-sourced from that signal.
- The Excel Start-Date highlight re-sourced from that signal.
- Removal of leading-gap detection from `market_data._check_coverage()`.

Out of scope:

- Trailing-gap and internal-gap detection stay in Market Data unchanged. Trailing
  is a genuine price fact with no warm-up analog (the last valid score sits at the
  last valid price), so it does not move.
- Any change to simulation numeric results, allocation, warm-up truncation, or the
  `shift(1)` look-ahead. This is a transparency fix only.
- The model-level `start_shortfall` / `effective_start` machinery (the asterisked
  effective-date decoration) is unchanged; the new per-asset signal is
  complementary to it.

## Design

### The authoritative signal

`IndicatorData.by_universe[universe]` is a DataFrame indexed at
`trading_frequency` (warm-up rows included, not truncated), with MultiIndex
columns `(ticker, indicator_name)`; scores are read via
`df.xs("lbp_score", axis=1, level=1)`. Per its contract and
`indicators._apply_availability()`, **a NaN score means the ticker is unavailable
that period** - the availability mask is already applied and the effective
lookback is already baked in for every (source, unit, trading) combination. So
"periods an asset is not selectable at the leading edge" is exactly the count of
leading NaN score rows within `[start_date, end_date]`. No threshold, no
`warmup_periods` arithmetic, no ME/monthly gate - correct universally.

Buy-and-hold strategies (`ASSET`, `PORTFOLIO`) produce an empty
`by_universe = {}` (no indicators, `warmup_periods = 0`). For them selectability
equals price availability, so the signal is the leading run of unavailable
periods in `PriceData.availability[ticker]` resampled to `trading_frequency`.
This subsumes today's price-based leading detection for buy-and-hold.

### Where it is computed: the Simulation layer

`SimulationLayer.run()` already receives `IndicatorData` (`simulation.py:112`) and
`PriceData` (with `availability`), and already computes the **model-level**
`effective_start` / `start_shortfall` (`simulation.py:184-192`). The per-asset
leading shortfall is the natural sibling of that model-level signal and belongs in
the same place. This respects layer boundaries: Simulation consumes the contracts
it is already given and produces `BacktestResult`; Presentation does zero
computation and reads the result; Market Data stops doing a calculation it never
had the inputs to do correctly.

### New contract field

On `BacktestResult` (`contracts.py`):

```python
# Per-asset leading-edge unavailability, populated by SimulationLayer.
# ticker -> number of leading trading-frequency periods within
# [start_date, end_date] the asset has no valid indicator score (TAA) or no
# price availability (buy-and-hold). Empty dict = every asset selectable from
# start_date. For a ticker present in multiple universes with different LBP
# lengths, the value is the max (longest) shortfall. Presentation and the
# orchestrator read this; neither recomputes it.
leading_asset_shortfalls: dict[str, int] = field(default_factory=dict)
```

`dict[str, int]` is sufficient for both consumers (the warning iterates items; the
highlight checks non-emptiness). Per-universe granularity is intentionally
collapsed to the worst-per-ticker for the message.

### The per-asset computation (new Simulation helper)

A module-level helper `_leading_asset_shortfalls(model, indicators, availability)
-> dict[str, int]`:

1. Determine the window periods: the `trading_frequency` index restricted to
   `start_date <= period <= end_date` (same plain-bound convention as
   `_truncate_weights`, which drops `date < start_date`).
2. If `indicators.by_universe` is non-empty (TAA): for each universe frame, take
   its `lbp_score` columns; for each ticker column, over the window periods count
   the leading run of NaN (first non-NaN score ends the run; all-NaN in window ->
   count = number of window periods). Keep the max per ticker across universes.
3. Else (buy-and-hold): for each ticker in `model.tickers`, resample
   `availability[ticker]` to `trading_frequency` (`.max()` per period), restrict to
   the window, and count the leading run of unavailable (`False`) periods. A
   ticker absent from `availability` is treated as fully unavailable (count =
   window length).
4. Return only tickers with count > 0.

Benchmark and risk-free tickers are excluded (universe frames already contain only
universe tickers; the buy-and-hold path iterates `model.tickers` only).

Boundary check (ME, VEU, 12-month LBP): `start_date=1970-01` -> VEU score NaN for
the 12 window months 1970-01..1970-12, first valid 1971-01 -> count 12.
`start_date=1969-01` -> NaN for 1969-01..1970-12 -> count 24. The count is the
score-availability period count; the universal one-period `shift(1)` in Allocation
is not folded in (it applies equally to every asset and is not a per-asset
coverage fact).

### Consumers re-sourced

- **Orchestrator warning.** Move the leading warning out of `_log_coverage_gaps()`
  (which runs at `orchestrator.py:341`, before indicators exist) to a new logging
  step after `strategy.run()` (`orchestrator.py:346`), reading
  `result.leading_asset_shortfalls`. Message:
  `[%s] DATA GAP (leading): %s missing %d periods` (label, ticker, count).
  `_log_coverage_gaps()` keeps its **trailing** branch only.
- **Excel highlight.** In `_write_summary_section()` (`excel.py:1676`) derive
  `has_leading` from the result instead of `coverage_gaps`:
  `has_leading = bool(result is not None and result.leading_asset_shortfalls)`.
  The existing precedence is preserved: a model-level `start_shortfall` still wins
  (red asterisked effective date); otherwise a per-asset leading shortfall yellow-
  highlights the plain Start Date. `has_trailing` continues to read
  `coverage_gaps`.

### Market Data change

`_check_coverage()` stops producing `gap_type="leading"` entries:

- Remove the leading branch (`market_data.py:732-748`).
- In the "no valid rows in window" branch (`market_data.py:688-720`), emit the
  **trailing** gap only (the fully-absent ticker's leading unavailability is now
  reported by the Simulation signal, which sees all-NaN scores / availability ->
  full-window count).
- Trailing detection and the internal-gap `DataCoverageError` are untouched.

`CoverageGap.gap_type` keeps the `"leading"` literal in its documented set but it
is no longer produced by Market Data; the docstring records that leading-edge
availability now lives on `BacktestResult.leading_asset_shortfalls`.

### Supersession

`docs/DECISIONS.md` gets a dated addendum (newest-first, no Status field): leading-
edge coverage is now selectability-based and computed in Simulation from indicator
scores; Market Data owns only trailing/internal (price facts); the orchestrator
warning and the Excel highlight are both sourced from the new per-asset signal.
The prior leading-data-gap / flagged-but-kept decision is refined, not deleted.

## Implementation

Single tier, ordered so the suite can be run at each step:

1. `contracts.py` - add `leading_asset_shortfalls` to `BacktestResult`; update the
   `CoverageGap` docstring (leading no longer produced by Market Data).
2. `simulation/simulation.py` - add `_leading_asset_shortfalls()`; call it in
   `run()` alongside the existing shortfall computation; populate the new field on
   the returned `BacktestResult`. Keep the helper under the xenon gate (CC <= 10);
   factor the TAA and buy-and-hold arms cleanly.
3. `orchestrator.py` - strip the leading branch from `_log_coverage_gaps()`; add a
   post-`strategy.run()` step that logs each `result.leading_asset_shortfalls`
   entry with the new message.
4. `presentation/excel.py` - re-source `has_leading` from the result.
5. `market_data/market_data.py` - remove leading emission (leading branch +
   leading half of the empty-window branch); keep trailing + internal.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Synthetic, no network/disk.

New `tests/simulation/test_simulation.py` cases for `_leading_asset_shortfalls()`:

- **TAA warm-up shortfall** - a universe frame whose score column is NaN for the
  first K window periods then valid -> `{ticker: K}`. Include the VEU-style case
  (data present at `start_date`, score NaN K periods) and the data-starts-after-
  `start_date` case (larger K), asserting exact counts.
- **Fully selectable** - score valid from `start_date` -> ticker absent from the
  dict.
- **Never selectable in window** - all-NaN score column -> count == number of
  window periods.
- **Multi-universe max** - same ticker in two universes with different leading NaN
  runs -> the max is reported.
- **Buy-and-hold via availability** - `by_universe = {}`, a `model.tickers` ticker
  unavailable for the first K window periods -> `{ticker: K}`; a ticker absent from
  `availability` -> full-window count.
- **Frequency independence** - a weekly (`W-FRI`) TAA frame with a NaN run ->
  correct period count with no unit/threshold math (this is the case the old
  design could not get right).

`tests/market_data/test_coverage.py` - remove the leading-gap tests
(`TestLeadingGap`, the leading assertions in `TestBothGaps`,
`TestModelTickersChecked`, and the leading half of the empty-window /
warmup-only cases); keep and retain trailing + internal + exclusion tests. Assert
`_check_coverage()` no longer returns any `gap_type == "leading"`.

`tests/test_orchestrator.py` - assert the new leading warning string
(`missing %d periods`) is logged from a run whose result carries a shortfall
(mirror the trailing capture at `test_orchestrator.py:2137`); assert
`_log_coverage_gaps` no longer logs leading.

`tests/presentation/test_excel.py` - update the leading-highlight test to drive
`has_leading` from `result.leading_asset_shortfalls` rather than a leading
`CoverageGap`.

`tests/strategies/test_buy_and_hold.py` - a late-starting ASSET ticker now
surfaces via `leading_asset_shortfalls` (availability path) rather than a
market_data leading gap.

Acceptance criteria:

- Full suite green (`python -m pytest tests/ -v`).
- Real CLI runs at review time confirm the runtime surface: `tassall TDM` with a
  `start_date` that puts VEU in warm-up shortfall logs
  `[TDM] DATA GAP (leading): VEU missing N periods` and the per-run workbook
  yellow-highlights the Start Date cell; a run where every asset is selectable from
  `start_date` logs no leading warning and does not highlight. Verify across TDM
  and TDM-Best (11-month lookback).
- Local CI gate set passes (see Constraints).

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 on touched
  code. Keep `_leading_asset_shortfalls()` within budget by splitting the TAA and
  buy-and-hold arms into small helpers if needed.
- `contracts.py` is the single home for all dataclasses; add the field there.
- Layer boundaries: the signal is computed in Simulation from contracts it already
  receives; Presentation does zero computation (reads the field); Market Data no
  longer computes leading availability. No new cross-layer reach.
- Warm-up truncation stays in Simulation only; `shift(1)` stays in Allocation only
  - neither is touched.
- No em-dashes in prose, comments, or log strings; plain hyphens only.
- `snake_case` functions, `PascalCase` dataclasses.
- Run the full CI gate set locally before the PR.

## Docs

Update on close:

- `docs/layers/simulation.md` - the new per-asset leading-shortfall signal
  (`leading_asset_shortfalls`), how it is computed from indicator scores /
  availability, and its relationship to the model-level `start_shortfall`.
- `docs/layers/market-data.md` -> "Coverage Validation" - Market Data now detects
  trailing + internal only; leading-edge availability moved to Simulation.
- `docs/DECISIONS.md` - the dated addendum described under Design -> Supersession.
- `CoverageGap` and `BacktestResult` docstrings in `contracts.py` (done in
  Implementation).

## Files

- `src/tassall/contracts.py` - `BacktestResult.leading_asset_shortfalls`; docstrings.
- `src/tassall/simulation/simulation.py` - `_leading_asset_shortfalls()` + wiring.
- `src/tassall/orchestrator.py` - leading warning re-sourced; `_log_coverage_gaps`
  trailing-only.
- `src/tassall/presentation/excel.py` - `has_leading` re-sourced from the result.
- `src/tassall/market_data/market_data.py` - remove leading detection.
- Tests as listed above.
- `docs/layers/simulation.md`, `docs/layers/market-data.md`, `docs/DECISIONS.md` -
  on close.

## Deferred

- Making the **trailing** warning frequency-correct / score-based. Trailing has no
  warm-up analog and stays a Market Data price fact; a score-based trailing signal
  is a separate, out-of-scope change.
- Per-universe (rather than worst-per-ticker) reporting of leading shortfalls in
  the message. The `dict[str, int]` carries the max; a richer per-universe
  breakdown is not needed for the warning and is deferred.
