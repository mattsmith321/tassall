# Leading-edge availability must be score-based, not price-based (#178)

**Type:** fix - the leading data-gap guard is computed from prices in the Market
Data layer, so it is blind to assets that have data at `start_date` but cannot be
selected until their indicator warms up. The user is silently running models with
assets that are not participating for the first N periods.
**Files:** `src/tassall/contracts.py`, `src/tassall/simulation/simulation.py`, `src/tassall/orchestrator.py`, `src/tassall/presentation/excel.py`, `src/tassall/market_data/market_data.py`, and their tests; `docs/layers/simulation.md`, `docs/layers/market-data.md`, `docs/layers/presentation.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`
**Branch:** fix/leading-gap-warmup-shortfall  (this PR closes #178)
**Status:** GO v5 (approved for implementation; review #3 cleanups folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The runtime guard that warns when a universe asset lacks coverage at the start of
the backtest is computed in `market_data._check_coverage()` from **price
availability**: it fires only when an asset's first non-NaN *price* is after
`start_date`. But the property the user needs flagged is **selectability**:
whether the asset has a valid *indicator score* at `start_date`. A score requires
the indicator's warm-up to be filled, so an asset can have a price at `start_date`
yet be unselectable for many periods after it.

Concrete example (TDM, VEU data begins 1970-01-30, 12-month LBP):

- `start_date=1970-01-01` -> VEU has a price at the window start, so the current
  price-based check emits **no warning** - even though VEU has no valid 12-month
  score until 1971 and cannot be selected for ~12 months.

Market Data cannot compute selectability without re-deriving the indicator's
effective-lookback math (the monthly-unit `* 21` daily conversion, the
per-(source, unit, trading) frequency matrix in
`src/tassall/indicators/lbp.py`). `warmup_periods` is `max(lbp_lengths)`,
unit-agnostic (`model_store.py:933`), so that re-derivation does not hold in
general. The fix reads the authoritative signal the Indicator layer already
produces instead of recomputing a threshold.

**One root, two symptoms.** The Excel per-run summary highlights the Start Date
cell from the same price-based `CoverageGap` (`excel.py:1676`,
`has_leading = any(g.gap_type == "leading" ...)`), so it is blind to the warm-up
case too. Both the missing log warning and the missing highlight are the same
defect. The fix sources both from one score-based signal so they cannot diverge.

## Scope

In scope:

- A per-asset, **per-role** leading-shortfall signal derived from indicator scores
  (or, for buy-and-hold strategies with no indicators, from price availability),
  computed in the Simulation layer and carried on `BacktestResult`.
- The orchestrator's leading warning re-sourced from that signal.
- The Excel Start-Date highlight re-sourced from that signal.
- Removal of leading-gap detection from `market_data._check_coverage()`.

Out of scope:

- Trailing-gap and internal-gap detection stay in Market Data unchanged. Trailing
  is a genuine price fact with no warm-up analog (the last valid score sits at the
  last valid price), so it does not move.
- Any change to simulation numeric results, allocation, warm-up truncation, or the
  `shift(1)` look-ahead. Transparency fix only.
- The model-level `start_shortfall` / `effective_start` machinery (the asterisked
  effective-date decoration) is unchanged; the new per-asset signal is
  complementary to it.
- The all-traded-universe-dark ("all-dead") run: it already raises a clear error
  before any result exists and is not converted to a warning (see Design ->
  Failure path).

## Design

### The authoritative signal

`IndicatorData.by_universe[universe]` is a DataFrame indexed at
`trading_frequency` (warm-up rows included, not truncated), with MultiIndex
columns `(ticker, indicator_name)`; scores are read via
`df.xs("lbp_score", axis=1, level=1)`. Per its contract and
`indicators._apply_availability()`, **a NaN score means the ticker is unavailable
that period** - the availability mask is applied and the effective lookback is
baked in for every (source, unit, trading) combination. So "periods an asset is
not selectable in a role at the leading edge" is exactly the count of leading NaN
score rows within the live window. No threshold, no `warmup_periods` arithmetic,
no ME/monthly gate - correct universally.

Buy-and-hold strategies (`ASSET`, `PORTFOLIO`) produce an empty
`by_universe = {}` (no indicators, `warmup_periods = 0`). For them selectability
equals price availability, so the signal is the leading run of unavailable periods
in `PriceData.availability[ticker]` resampled to `trading_frequency`.

### Per-role, not collapsed

A ticker can appear in more than one universe with different LBP lengths (the
active per-universe LBP-decoupling work). Its offensive score may warm up sooner
than its defensive score; collapsing to a single per-ticker number (a `max`)
would misreport the earlier role as short for longer. The signal therefore keeps
**per-role** granularity: one entry per (ticker, role) that is short, where role
is the `Universe` value ("possession" / "offensive" / "defensive"), or `None` for
a buy-and-hold traded ticker.

**Effective role membership** (not the literal configured list): the possession
universe is *derived* from the offensive tickers when `possession_tickers` is
empty (`lbp.py:372-374`: possession output is `rf + (poss if poss else off)`).
So the reportable members per role are:

- possession: `model.possession_tickers` if non-empty, else `model.offensive_tickers`;
- offensive: `model.offensive_tickers`;
- defensive: `model.defensive_tickers`.

A derived-possession ticker can appear in both the possession and offensive
roles. When possession is derived (`possession_tickers` empty) AND its effective
LBP equals offensive's, the possession-role scores are identical to the offensive
scores, so the possession-role entry would duplicate the offensive one exactly;
in that case the possession role is dropped (the offensive entry already reports
it). The possession entry is kept when `possession_lbp` diverges - the scores
differ, so it is a genuinely separate shortfall. (Post-GO refinement from the
`/code-review` pass, to keep the common TDM/ADM output from double-logging every
warm-up-short asset.) Duplicate `(ticker, role)` pairs within a role are de-duped
so the one-entry-per-(ticker, role) invariant holds (Codex #3).

### Where it is computed: the Simulation layer

`SimulationLayer.run()` already receives `IndicatorData` (`simulation.py:112`) and
`PriceData` (with `availability`), and already computes the model-level
`effective_start` / `start_shortfall` (`simulation.py:184-192`). The per-asset
shortfall is the natural sibling of that model-level signal and belongs there.
This respects layer boundaries: Simulation consumes contracts it already receives
and produces `BacktestResult`; Presentation does zero computation and reads the
result; Market Data stops doing a calculation it never had the inputs to do
correctly.

### New contract types

In `contracts.py`:

```python
@dataclass(frozen=True)
class AssetLeadingShortfall:
    """
    One (asset, role) leading-edge unavailability within the live simulation
    window. Produced by SimulationLayer; consumed by the orchestrator leading
    warning and the Excel Start-Date highlight (neither recomputes it).

    role is the Universe value ("possession"/"offensive"/"defensive") for TAA
    strategies, or None for a buy-and-hold traded ticker (no role).
    periods is the count of leading trading-frequency periods, from start_date,
    that the asset has no valid indicator score (TAA) or no price availability
    (buy-and-hold) in that role.
    """
    ticker: str
    role: str | None
    periods: int
```

On `BacktestResult`:

```python
# Per-asset, per-role leading-edge unavailability, populated by SimulationLayer.
# Empty list = every configured asset selectable in every role from start_date.
leading_asset_shortfalls: list["AssetLeadingShortfall"] = field(default_factory=list)
```

### The live window index (authoritative grid)

The count is measured over Simulation's own period grid, not a re-derived one.
`_truncate_weights(allocation.weights, start_date)` yields the live index
(`date >= start_date`, no upper filter) - the authoritative set of simulated
periods, which correctly preserves a partial trailing period whose resample label
falls after an open-ended `end_date` (Codex #3). Capture that index at truncation
(`simulation.py:152`, before `_clip_dead_periods` reassigns `live_weights`) and
pass it to the helper. Each asset's score / availability series is reindexed onto
it before counting.

### The per-asset computation (new Simulation helper)

`_leading_asset_shortfalls(model, indicators, availability, window_index)
-> list[AssetLeadingShortfall]`:

**TAA path** (`indicators.by_universe` non-empty). For each role universe U in
(possession, offensive, defensive) whose *effective membership* (above) is
non-empty, let `scores` be the U frame's `lbp_score` columns (or empty if the
frame is absent). For each effective member ticker T (this iterates the configured
/ derived universe lists, so the risk-free ticker - emitted into the possession
frame as the absolute-momentum threshold, `lbp.py:373-374` - is excluded unless it
is itself a configured universe member; Codex #2, #4):

- If T is a column in `scores`: `usable = scores[T].reindex(window_index).notna()`;
  `k` = length of the leading `False` run (all-False -> `k = len(window_index)`).
- Else (T absent from `scores`): T is fully unavailable in this role ->
  `k = len(window_index)`. Indicator construction is not possession-mode-dependent
  (BREADTH scores its configured possession tickers exactly as ABSOLUTE does;
  `lbp.py` has no mode branch), so an effective member missing its score column is
  a genuine absence (no price data, dropped from the frame), not a benign
  non-applicable state - treat it as fully unavailable rather than skipping
  (Codex #2, #7).
- If `k > 0`, append `AssetLeadingShortfall(T, U.value, k)`.

**Buy-and-hold path** (`by_universe == {}`). For each ticker T in `model.tickers`:
resample `availability[T]` to `trading_frequency` (`.max()` per period), reindex to
`window_index`, treat missing as unavailable; `k` = leading unavailable run (T
absent from `availability` -> `k = len(window_index)`). If `k > 0`, append
`AssetLeadingShortfall(T, None, k)`.

Benchmark and risk-free tickers are never reported (the TAA path iterates
configured universe lists only; the buy-and-hold path iterates `model.tickers`
only).

Boundary check (ME, VEU offensive, 12-month LBP): `start_date=1970-01` -> VEU
score NaN for the 12 window months 1970-01..1970-12, first valid 1971-01 ->
`periods=12`. `start_date=1969-01` -> NaN 1969-01..1970-12 -> `periods=24`. The
count is score-availability periods; the universal one-period `shift(1)` in
Allocation is not folded in (it applies to every asset equally and is not a
per-asset coverage fact; Codex #8).

### Consumers re-sourced

- **Orchestrator warning.** Move the leading warning out of `_log_coverage_gaps()`
  (which runs at `orchestrator.py:341`, before indicators exist) to a new logging
  step after `strategy.run()` (`orchestrator.py:346`), iterating
  `result.leading_asset_shortfalls`. Message:
  - TAA (role set): `[%s] DATA GAP (leading): %s (%s) missing %d periods`
    (label, ticker, role, periods) -> e.g.
    `[TDM] DATA GAP (leading): VEU (offensive) missing 12 periods`.
  - Buy-and-hold (role None): `[%s] DATA GAP (leading): %s missing %d periods`.
  `_log_coverage_gaps()` keeps its **trailing** branch only.
- **Excel highlight.** In `_write_summary_section()` (`excel.py:1676`) derive
  `has_leading` from the result:
  `has_leading = bool(result is not None and result.leading_asset_shortfalls)`.
  The existing precedence holds (verified against `_summary_date_fmt`,
  `excel.py:1588`, Codex #9): a model-level `start_shortfall` still wins (red
  asterisked effective date); otherwise a per-asset leading shortfall yellow-
  highlights the plain Start Date. `has_trailing` continues to read
  `coverage_gaps`.

### Failure path: the all-dead run

When the entire traded universe is dark in every live period, `_clip_dead_periods`
raises `ValueError("No traded asset has any data in any live period ...")`
(`simulation.py:370-377`) before any `BacktestResult` exists, so the post-run
warning cannot fire (Codex #4). This is intentional and unchanged: that error is a
stronger, clearer signal than a per-asset warning, it is caught per-model in the
Orchestrator so the batch continues, and it is the documented surface for the
all-dead condition. The per-asset leading warning covers every run that produces a
result. The spec does not re-add a Market Data leading gap for this case.

### Market Data change

`_check_coverage()` stops producing `gap_type="leading"` entries:

- Remove the leading branch (`market_data.py:732-748`).
- In the "no valid rows in window" branch (`market_data.py:688-720`), emit the
  **trailing** gap only.
- Trailing detection and the internal-gap `DataCoverageError` are untouched.

`CoverageGap.gap_type` keeps the `"leading"` literal documented but no longer
produced by Market Data; the docstring records that leading-edge availability now
lives on `BacktestResult.leading_asset_shortfalls`.

### Supersession

`docs/DECISIONS.md` gets a dated addendum (newest-first, no Status field): leading-
edge coverage is now selectability-based, per-role, computed in Simulation from
indicator scores; Market Data owns only trailing/internal (price facts); the
orchestrator warning and the Excel highlight are both sourced from the new signal;
the all-dead run stays on the existing `_clip_dead_periods` error. The prior
leading-data-gap / flagged-but-kept decision is refined, not deleted.

## Implementation

Single tier, ordered so the suite can run at each step:

1. `contracts.py` - add `AssetLeadingShortfall`; add
   `leading_asset_shortfalls` to `BacktestResult`; update the `CoverageGap`
   docstring (leading no longer produced by Market Data).
2. `simulation/simulation.py` - add `_leading_asset_shortfalls()` (split TAA and
   buy-and-hold arms into small helpers to stay under the xenon gate, CC <= 10);
   capture `window_index` at truncation; compute and populate the new field on the
   returned `BacktestResult`.
3. `orchestrator.py` - strip the leading branch from `_log_coverage_gaps()`; add
   the post-`strategy.run()` step logging each shortfall with the role-aware
   message.
4. `presentation/excel.py` - re-source `has_leading` from the result.
5. `market_data/market_data.py` - remove leading emission (leading branch +
   leading half of the empty-window branch); keep trailing + internal.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Synthetic, no network/disk.

New `tests/simulation/test_simulation.py` cases for `_leading_asset_shortfalls()`
and for `SimulationLayer.run()` populating the field (Codex #11 requires at least
one run()-level test, not only helper tests):

- **TAA warm-up shortfall** - a role frame whose score column is NaN for the first
  K window periods then valid -> one `(ticker, role, K)`. Include the VEU-style
  case (data present at `start_date`, score NaN K periods) and the data-starts-
  after-`start_date` case (larger K), with exact counts.
- **Per-role, not collapsed** - the same ticker in two universes with different
  leading NaN runs -> two entries, one per role, each with its own K (not a single
  max).
- **Derived possession** - `possession_tickers` empty: assert the offensive
  tickers also receive possession-role entries (effective membership; Codex #1).
- **Duplicate within a role** - a role whose membership / score columns contain a
  duplicated ticker (Model Store permits duplicates) -> exactly one
  `(ticker, role)` entry, not two (the de-dupe invariant; Codex #3).
- **Fully selectable** - score valid from `start_date` -> no entry.
- **Risk-free exclusion** - the possession frame carries the risk-free score
  column; assert no risk-free entry, in both ABSOLUTE and BREADTH possession
  modes. A risk-free symbol also configured as a universe member IS reported.
- **Effective member missing its score column** - an effective role member absent
  from the score frame -> full-window entry (fully unavailable), not skipped
  (Codex #2, #7).
- **Crossing-start regression** - a ticker valid before `start_date`, unavailable
  across the boundary, resuming after -> detected via the masked-NaN leading run
  (Codex #5), not relying on the generic data-starts-late case.
- **Partial trailing period** - open-ended `end_date` mid-period (ME and W-*):
  the window index includes the period-end-labelled simulated period; assert the
  count matches the authoritative grid, not a `<= end_date` truncation (Codex #3).
- **Buy-and-hold via availability** - `by_universe == {}`, a late `model.tickers`
  ticker -> `(ticker, None, K)`; a ticker absent from `availability` ->
  full-window count.
- **Frequency independence** - a weekly (`W-FRI`) TAA frame with a NaN run ->
  correct period count with no unit/threshold math.
- **All-dead run** - the whole traded universe dark -> `SimulationLayer.run()`
  raises the existing `ValueError` (no result, no leading warning); assert the
  error, documenting the failure path.

`tests/market_data/test_coverage.py` - remove the leading-gap tests
(`TestLeadingGap`, the leading assertions in `TestBothGaps`,
`TestModelTickersChecked`, and the leading half of the empty-window / warmup-only
cases); keep trailing + internal + exclusion tests. Assert `_check_coverage()`
returns no `gap_type == "leading"`.

`tests/test_orchestrator.py` - assert the role-aware leading warning strings are
logged from a run whose result carries shortfalls (mirror the trailing capture at
`test_orchestrator.py:2137`); assert `_log_coverage_gaps` no longer logs leading.

`tests/presentation/test_excel.py` - drive the leading highlight from
`result.leading_asset_shortfalls`; keep the `start_shortfall`-wins precedence test.

`tests/strategies/test_buy_and_hold.py` - a late-starting ASSET ticker surfaces via
`leading_asset_shortfalls` (availability path) rather than a market_data leading
gap.

Acceptance criteria:

- Full suite green (`python -m pytest tests/ -v`).
- Real CLI runs at review time: `tassall TDM` with a `start_date` that puts VEU in
  warm-up shortfall logs `[TDM] DATA GAP (leading): VEU (<role>) missing N periods`
  and the per-run workbook yellow-highlights the Start Date; a run where every
  asset is selectable from `start_date` logs no leading warning and does not
  highlight. Verify across TDM and TDM-Best (11-month lookback).
- Local CI gate set passes.

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 on touched
  code. Split `_leading_asset_shortfalls()` into small TAA / buy-and-hold helpers.
- `contracts.py` is the single home for all dataclasses; add `AssetLeadingShortfall`
  and the field there.
- Layer boundaries: the signal is computed in Simulation from contracts it already
  receives; do not import indicator-layer internals (replicate the role ->
  configured-ticker mapping from `model` directly). Presentation does zero
  computation. Market Data no longer computes leading availability.
- Warm-up truncation stays in Simulation only; `shift(1)` stays in Allocation only.
- No em-dashes in prose, comments, or log strings; plain hyphens only.
- `snake_case` functions, `PascalCase` dataclasses.
- Run the full CI gate set locally before the PR.

## Docs

Update on close:

- `docs/layers/simulation.md` - the new per-asset, per-role leading-shortfall
  signal, how it is computed from indicator scores / availability, its live-window
  grid, and its relationship to the model-level `start_shortfall`.
- `docs/layers/market-data.md` -> "Coverage Validation" - Market Data detects
  trailing + internal only; leading-edge availability moved to Simulation.
- `docs/layers/presentation.md` - the yellow Start-Date highlight is now driven by
  `BacktestResult.leading_asset_shortfalls`, not a per-ticker `CoverageGap`
  (Codex #10).
- `docs/ARCHITECTURE.md` - add `AssetLeadingShortfall` to the supporting-contract
  list; identify Simulation as an active `IndicatorData` consumer (not merely a
  carrier to Presentation); in the orchestration narrative, distinguish trailing
  `PriceData.coverage_gaps` (logged after fetch) from leading shortfalls (logged
  after `strategy.run()`) (Codex #11, #5).
- `docs/DECISIONS.md` - the dated addendum under Design -> Supersession.
- Docstrings synchronized (Codex #10): `CoverageGap` and `BacktestResult` in
  `contracts.py`, `PriceData.coverage_gaps` comment, `IndicatorData` consumer note,
  `DataCoverageError`, and the affected Excel / Market Data function docstrings.

## Files

- `src/tassall/contracts.py` - `AssetLeadingShortfall`,
  `BacktestResult.leading_asset_shortfalls`, docstrings.
- `src/tassall/simulation/simulation.py` - `_leading_asset_shortfalls()` + wiring.
- `src/tassall/orchestrator.py` - leading warning re-sourced; `_log_coverage_gaps`
  trailing-only.
- `src/tassall/presentation/excel.py` - `has_leading` re-sourced from the result.
- `src/tassall/market_data/market_data.py` - remove leading detection.
- Tests as listed above.
- `docs/layers/simulation.md`, `docs/layers/market-data.md`,
  `docs/layers/presentation.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` - on
  close.

## Deferred

- Making the **trailing** warning frequency-correct / score-based. Trailing has no
  warm-up analog and stays a Market Data price fact.
- Emitting per-asset leading warnings on an all-dead failed run (no result exists;
  the existing `ValueError` is the surface).
