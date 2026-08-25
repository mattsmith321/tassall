# Weekly lookback unit (unit: W), anchor-coupled to trading frequency (#222)

**Type:** feat - new LBP lookback unit `W` for weekly-trading models
**Files:** `src/tassall/model_store/model_store.py`,
`src/tassall/model_store/lbp_weights.py`, `src/tassall/indicators/lbp.py`,
`src/tassall/orchestrator.py`, `src/tassall/market_data/market_data.py`,
`src/tassall/contracts.py` (docstring only),
`tests/model_store/test_model_store.py`, `tests/model_store/test_lbp_weights.py`,
`tests/indicators/test_lbp.py`, `tests/test_orchestrator.py`,
`docs/MODEL-CONFIG.md`, `docs/layers/indicators.md`,
`docs/layers/model-store.md`, `docs/layers/market-data.md`, `docs/DECISIONS.md`
**Branch:** feat/weekly-lbp-unit  (this PR closes #222)
**Status:** GO v3 (approved for implementation; review #3, 2026-08-25)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Add a weekly lookback unit `unit: W` so weekly-trading models can measure
momentum in units of their own rebalance cycle - the property `M` gives
monthly traders. A `W` lookback's far end lands exactly on a prior
rebalance-date close; a D-multiple cannot express this: measured on the SPY
trading calendar 2000-2026, a 50-trading-day window's far end misses the
week-aligned day at 97.6% of W-FRI rebalances (79% at 30D, 34% at 10D),
drifting 1-5 trading days inconsistently, and a composite `2 6 10 W` vs
`10 30 50 D` top pick differs at ~9% of rebalances. Full grounding evidence
is recorded on issue #222.

The unit is **anchor-coupled**: it inherits its week boundary from the
model's `trading_frequency`, mirroring how `M` resamples to month boundaries.
`trading_frequency: W-THU` + `unit: W` yields Thursday-to-Thursday lookbacks
with zero extra config.

## Scope

In scope:

- `W` accepted by the LBP unit vocabulary and the Indicator layer.
- Fail-fast rule: `W` units require a weekly `trading_frequency`, enforced at
  the INI parse gate AND on the `--set` override path.
- Bare `trading_frequency: W` normalized to `W-FRI` at parse/override time.
- KW weight-symbol support for `W` terms (`length * 5 / 21` months).
- Clean-calendar fail-fast gate extended from daily-unit to weekly-unit LBP.
- Warmup derivation for `W` terms.
- Test coverage for the existing monthly-native-source guard with `W` units
  (the guard itself already handles `W` - no code change).
- Docs: MODEL-CONFIG field reference, indicators and model-store layer docs,
  DECISIONS addendum.
- Acceptance-level honesty check (full-backtest W-vs-D allocation diff).

Out of scope (see Deferred): PV parity for `W` (PV has no weekly lookback
option - validation ceiling is internal), day-of-week sweep tooling,
bimonthly/quarterly trading, W-SAT/W-SUN aliases.

## Design

### 1. Unit vocabulary

`_VALID_LBP_UNITS` (`model_store.py:121`) becomes `{"M", "D", "W"}`. Update
its comment and the `LbpConfig.units` docstring note in `contracts.py`
(currently `# "M" or "D" per entry`, near line 384). `_validate_lbp` needs no
other change - vocabulary membership flows through both the parse gate and
the `--set` rebuild path (`_seed_and_validate_lbp`) automatically.

The implicit-units fallback (`["M"] * len(lengths)` in `_lbp_from_fields`)
is unchanged; `W` must always be explicit.

### 2. Cross-field rule: W requires weekly trading (decided)

**Bare-W normalization (decided at review #1 fold):** bare
`trading_frequency: W` is an ergonomic alias for `W-FRI` and is normalized
to `"W-FRI"` once, before any validation - in `_parse_core` (INI path) and
in the flat-override resolution of `_apply_overrides`
(`--set trading_frequency=W`). Rationale: pandas reads bare `W` as `W-SUN`,
an undocumented default; normalizing gives every downstream consumer
(anchor inheritance, terminal resample, output labels) one explicit grid.
The normalization applies to ALL models, not only W-unit ones. Behavior
change note: a pre-existing bare-W model's output rows would relabel
Sunday -> Friday with identical bucket contents (weekends hold no canonical
rows); no committed config uses bare `W`, so this is theoretical.

`unit: W` is then valid only when the (normalized) `trading_frequency` is
one of `{"W-MON", "W-TUE", "W-WED", "W-THU", "W-FRI"}`. Anything else fails
fast with `ModelError`: under `ME` there is no week grid to inherit and
"weeks back from period end" degenerates into a weekday-matched D*5 alias;
under `D`/`B` trading the same applies. Decided on the issue (generalized
from "reject under ME" during /write-spec).

Two enforcement seams, both required:

- **Parse gate:** a new ModelStore validator, e.g.
  `_validate_weekly_unit_frequency(model_name, trading_frequency, taa_config)`,
  scanning all four LBP configs (`default_lbp`, `possession_lbp`,
  `offensive_lbp`, `defensive_lbp`), called from `_hydrate` /
  `_parse_strategy_specific` after the TAA config is built
  (`core["trading_frequency"]` is in scope there; see
  `model_store.py:570-576`).
- **Override path:** `_apply_overrides` (`orchestrator.py:1226`) can change
  `trading_frequency` (flat override) and `lbp_units` (LBP alias)
  independently after hydration, so every return path must re-validate the
  final combination - chain a module-level wrapper (delegating to the
  ModelStore validator) alongside the existing
  `_validate_trade_execution_override` calls. All three combinations must be
  caught: weekly-unit model + `--set trading_frequency=ME`, ME model +
  `--set` units to `W`, and the valid weekly + `W` case passing through.

Error message follows house style and must name the offending universe
context, the units, and the fix (use a weekly trading_frequency or D/M
units).

### 3. Indicator branch (the core)

New `elif unit == "W":` in `_compute_period_perf` (`lbp.py:231`), shaped like
the D/M/ME branch:

1. **W units require an explicit canonical calendar, enforced at the
   public `compute_lbp` seam** (revised at review #2 fold): `compute_lbp`
   replaces `trading_calendar=None` with `prices.index` at `lbp.py:183`
   BEFORE dispatching to `_compute_period_perf`, so a None check inside
   the W branch alone can never fire through the public entry point.
   Therefore `compute_lbp` performs an early check, before that legacy
   fallback: if `"W" in config.units` and `trading_calendar is None`,
   raise `ValueError`. The W branch in `_compute_period_perf` keeps a
   defensive equivalent (it must never silently accept a raw index), but
   the seam that closes the hole is `compute_lbp`. Review #1 showed why
   the fallback is unsafe - with `calendar = prices.index` the
   intersection excludes nothing, and a terminal foreign Saturday row
   would form a spurious following weekly bucket that survives relabeling
   and the terminal reindex. The runtime always supplies a clean calendar
   (#226 plus Design 3b below), so the raise is a test-surface/defensive
   contract. `D`'s legacy fallback stays untouched and independent.
2. `clean_index = trading_calendar.intersection(prices.index)`; reindex
   prices to it. Computing from canonical rows only is a hard rule (the
   #232 family); foreign outer-join rows must never enter the buckets.
3. `weekly_prices = clean.resample(trading_frequency).last()` - the
   `trading_frequency` alias is used **verbatim** as the resample rule; that
   IS the anchor inheritance. The parse gate guarantees it is weekly by the
   time this code runs; the existing `else: raise ValueError` remains the
   backstop for unknown units.
4. `weekly_perf = weekly_prices.pct_change(periods=length)`.
5. Relabel every bucket to its **last in-bucket canonical row** (the
   `bucket_anchors` Series-resample-last-dropna pattern from the D/M/ME
   branch) so holiday-shortened weeks compare the last trading day's close -
   exactly the price a weekly rebalance trades on - and the value survives
   the final reindex. No same-week guard analog of the BME same-month guard
   is needed: with the canonical calendar now REQUIRED (step 1), buckets
   form from canonical rows only and every anchor is inside its bucket by
   construction (review #1 confirmed this holds on the clean-calendar path;
   the unsafe raw-index fallback it flagged is eliminated by the step 1
   raise).
6. `return weekly_perf.reindex(prices.index, method="ffill")` - same-index
   contract preserved for mixed-unit accumulation (e.g. `W W W M`).

`_compute_period_perf` already receives `trading_frequency`; no signature
change. Update the module and function docstring frequency matrices with the
new row:

```
D / W / W-<day>  -> canonical rows -> resample W-<day> -> pct_change(N)
                    -> relabel buckets to last canonical row
```

`ME`-native sources never reach this branch (see Design 5), and `W` units
never run under non-weekly trading (Design 2), so D/W/weekly is the only
live cell.

**Complexity note:** review #1 measured `_compute_period_perf` at B(8); a
straightforward W branch lands at B(9), under the CC 10 gate. Helper
extraction (e.g. `_weekly_period_perf`) is optional and gate-driven, not
mandated - if extracted, keep behavior identical and the docstring matrix
at the dispatcher. (Consistent with Constraints.)

### 3b. Clean-calendar gate in Market Data (added at review #1 fold)

`market_data.py` builds the trading calendar and, when no clean calendar
can be determined, falls back to the full outer-join index unless the model
has daily-unit LBP, in which case `_has_daily_lbp` (`market_data.py:78`)
gates a fail-fast `TradingCalendarError` (`market_data.py:633-638`, from
#226). Extend that gate to `W` units: generalize `_has_daily_lbp` to check
`{"D", "W"} & set(units)` (rename accordingly, e.g.
`_has_calendar_dependent_lbp`) **at all of its call sites** - that includes
`_pricedata_key` (`market_data.py:103`), where the helper participates in
the PriceData cache key. Generalizing there preserves the fail-fast
behavior across memo hits and prevents an M-unit full-index result from
being reused by a W-unit model. Update the cache-key comment's current
"daily raise vs non-daily fallback" wording to match. A W-unit model
therefore always reaches the Indicator layer with a clean canonical
calendar, making the Design 3 step 1 raise a defensive backstop, not a
runtime path.

### 4. Terminal-resample guard in compute_lbp

Extend the pre-resample calendar reindex (`lbp.py:214`) from
`if "D" in config.units` to also trigger for `W`
(`if {"D", "W"} & set(config.units)`), with the comment updated: same
rationale - terminal buckets must form from canonical rows so a foreign
weekend row cannot create a spurious following weekly bucket.

### 5. Frequency-compatibility guard: no code change

`_SUB_MONTHLY_LBP_UNITS` (`orchestrator.py:101`) already contains `"W"`, so
`validate_frequency_compatibility` already rejects `W` units against
monthly-native sources. Additionally, `W` requires weekly trading (Design 2),
and monthly-native tickers already reject sub-monthly trading outright, so
`W` can only ever see daily-native data. Change nothing; the existing test
`TestMonthlySourceRestrictions::test_monthly_source_weekly_lbp_unit_raises`
already covers this - retain and confirm it still passes once `W` joins the
unit vocabulary (its match pattern must survive the vocabulary change).

### 5b. KW weight-symbol support (added at review #1 fold; decided)

The named-weight resolver `_months` (`lbp_weights.py:45-53`) converts
lookback terms to approximate months for the KW (inverse-months) symbol and
accepts only `M` and `D`, so `lbp_weights: KW` on a W-unit model fails
before LBP validation. Support `W` there:

```python
if unit == "W":
    return length * 5 / _TRADING_DAYS_PER_MONTH
```

A week is 5 trading days, so this is exactly parallel to `D`'s existing
`length / _TRADING_DAYS_PER_MONTH`. Update the `_months` docstring and
error message (`expected 'M', 'D' or 'W'`). The existing test asserting KW
rejects `W` (`test_lbp_weights.py:168` area) flips to an acceptance test
with hand-computed expected weights.

### 6. Warmup derivation (decided)

`_derive_warmup_days` (`model_store.py:1041`) gains:

```python
elif unit == "W":
    spans.append((length + 1) * 8)
```

Rationale for the docstring: a `W` term needs `length + 1` week-boundary
points; weeks are exact 7-calendar-day periods, so `(length + 1) * 7` is the
exact span and `* 8` adds ~14% margin (mirrors `M`'s 31-vs-30.44 shape) so a
leading holiday week or short first bucket cannot starve the first score.
Surplus leading history is inert - Simulation truncates to `start_date`.

### 7. Conceptual split (documentation)

Document in `docs/layers/indicators.md`: `D` is **anchor-free** (raw
N-trading-day shifts on the canonical calendar); `W` and `M` are
**anchor-coupled** to the rebalance calendar (week grid inherited from
`trading_frequency`; month grid from BME). Day-of-week variation (`W-MON` vs
`W-THU`) comes free but is deliberately not a sweep target.

## Implementation

Single tier, suggested order:

1. `model_store.py`: bare-W normalization, vocabulary, cross-field
   validator, warmup branch.
2. `lbp_weights.py`: KW `W` conversion.
3. `orchestrator.py`: override-path normalization + validation chaining.
4. `market_data.py`: clean-calendar gate extension.
5. `lbp.py`: unit branch (+ helper extraction if the gate bites), terminal
   guard, calendar-required contract, docstrings.
6. `contracts.py` docstring touch.
7. Tests.
8. Docs (`MODEL-CONFIG.md`, layer docs; DECISIONS entry lands at close).

## Tests

Per `docs/AGENTS.md` -> Testing Conventions (shared fixtures in conftest,
`np.allclose` for float frames, NaN by label).

Model Store (`tests/model_store/test_model_store.py`,
`tests/model_store/test_lbp_weights.py`):

- `W` unit parses under `trading_frequency: W-FRI`; LbpConfig carries `"W"`.
- Bare-W normalization: `trading_frequency: W` in the INI hydrates to
  `Model.trading_frequency == "W-FRI"` (with and without `W` units).
- `W` unit under `ME` -> `ModelError`; under `D` -> `ModelError`. Message
  names the universe context.
- Per-universe override field (`offensive_lbp_units` etc.) with `W` obeys the
  same rule.
- Warmup: a `W` term yields `(length + 1) * 8`; mixed-unit config takes the
  max across terms.
- First-live-score regression: a weekly-trading W-unit model gets a
  non-NaN score at its first rebalance on/after `start_date` (no warmup
  starvation), not just the integer formula check.
- KW: `resolve_weight_symbol("KW", ...)` with `W` units resolves to the
  hand-computed `length * 5 / 21`-months inverse weights; mixed `W`/`M`/`D`
  KW resolves consistently. The existing KW-rejects-W assertion is replaced
  by this acceptance coverage.

Override path (`tests/test_orchestrator.py` or the model_store override
tests, wherever `_apply_overrides` coverage lives):

- weekly `W`-unit model + `--set trading_frequency=ME` -> error.
- `ME` model + `--set` lbp_units to `W` -> error.
- weekly model + `--set` lbp_units to `W` -> accepted, `warmup_days`
  rederived.
- `--set trading_frequency=W` normalizes to `"W-FRI"` on the returned Model.

Indicator (`tests/indicators/test_lbp.py`):

- **Anchor inheritance (exact, both grids):** on data where Thursday and
  Friday closes differ, assert the exact hand-computed near-end and
  far-end close pair and the exact return for BOTH `W-FRI` and `W-THU`
  grids, at each grid's own output labels. This pins the inherited anchor -
  a branch hard-coding `W-FRI` must fail the `W-THU` case on the raw
  numbers, not merely on output labels (review #1: label-only assertions
  can pass after the caller's final resample).
- **Holiday week:** a week whose Friday is a holiday scores from Thursday's
  close (last canonical row), not NaN and not a stale value - a separate
  exact assertion, not folded into the equivalence test.
- **Equivalence sanity:** on a synthetic holiday-free calendar, an N-week `W`
  score equals the 5N-trading-day `D` score at week-last rows.
- **Far-end alignment (the point of the unit):** with a holiday inside the
  window, the `W` far end stays week-aligned while the equivalent D-multiple
  drifts - assert the `W` score matches the hand-computed week-boundary
  return.
- **Mixed units:** `W` + `M` accumulate row-by-row without index
  misalignment (extend the existing mixed-unit test family, line 860).
- **Foreign rows:** rows off `trading_calendar` do not affect `W` buckets
  (#232-family regression shape).
- **Missing calendar:** `compute_lbp(..., trading_calendar=None)` with a
  W-containing config raises `ValueError` - the regression MUST exercise
  the public `compute_lbp` entry point, not only the private period helper
  (review #2: the line-183 fallback means a branch-local check never fires
  through `compute_lbp`).
- Unsupported-unit sentinel migration: `"W"` is no longer unknown, so every
  test using it as the rejection sentinel moves to `"Q"`:
  `tests/indicators/test_lbp.py::test_unknown_unit` (line 996),
  `tests/model_store/test_model_store.py::test_unknown_lbp_unit_fails_during_hydration`,
  and
  `tests/test_orchestrator.py::TestApplyOverrides::test_unknown_lbp_unit_override_fails_during_recompute`.

Market Data (`tests/` market_data coverage):

- A W-unit model with no determinable clean calendar raises
  `TradingCalendarError` (gate extension, Design 3b); a D/M-unit model in
  the same position keeps its existing behavior.
- Cache-key invariant: extend the existing equal-warmup cache-key and
  both-fetch-order regressions from D/M to W/M, pinning that an M-unit
  full-index PriceData memo hit is never reused by a W-unit model (a
  direct `_build_trading_calendar` raise alone does not cover this).

Orchestrator guard (`tests/test_orchestrator.py`):

- Retain and confirm the existing
  `TestMonthlySourceRestrictions::test_monthly_source_weekly_lbp_unit_raises`
  (it already covers `_SUB_MONTHLY_LBP_UNITS` containing `W`); verify its
  expectations survive `W` becoming a valid vocabulary unit.

Acceptance:

- Full suite green; ruff format + check; mypy; xenon gate.
- A real CLI run of a weekly-trading model with `W` units completes and
  produces a sane Run Summary (runtime surface -> real run required).
- **Honesty check (record either outcome):** run the same weekly-trading
  model as `2 6 10 W` vs `10 30 50 D` over the full backtest and diff the
  allocations (e.g. via `--set` lbp overrides + excel dump decisions).
  Near-identical: `W` is a semantics win only. Divergent at
  holiday-adjacent rebalances: confirms the pre-implementation measurement.
  The result is recorded on issue #222 at close (this is a findings item,
  not a pass/fail gate).

## Constraints

- xenon complexity gate: max-absolute B, CC <= 10. Review #1 measured
  `_compute_period_perf` at B(8); a straightforward W branch lands at B(9),
  under the gate. Helper extraction stays pre-authorized (not mandated) if
  the final branch logic pushes past it; the xenon acceptance gate is the
  arbiter.
- Layer boundaries: resampling stays Indicator-owned; `shift(1)` untouched
  (Allocation); warmup truncation untouched (Simulation); no computation in
  Presentation.
- `_compute_period_perf` same-index contract: always return the input
  `prices` index, never a resampled index.
- Registry keys and existing unit semantics (`M`, `D`) unchanged.
- Plain hyphens, no em-dashes, in all prose/comments/messages.

## Docs

- `docs/MODEL-CONFIG.md`: `lbp_units` field gains `W` with the
  weekly-trading requirement and the anchor-inheritance behavior; the
  `trading_frequency` field documents the bare-W -> W-FRI alias; KW's
  entry notes the `W` conversion.
- `docs/layers/market-data.md`: the clean-calendar gate now covers weekly
  units.
- `docs/layers/indicators.md`: frequency-matrix row, anchor-coupled vs
  anchor-free split, holiday-week resample-last semantics.
- `docs/layers/model-store.md`: unit vocabulary, warmup formula, the new
  cross-field validation (both seams).
- `docs/DECISIONS.md` (at close): the anchor-coupled `W` unit, the
  W-requires-weekly rule, the `(length + 1) * 8` warmup span, and the
  honesty-check outcome.
- `CLAUDE.md` guardrail refresh (at close): extend the LBP calendar bullet
  with the `W` anchor rule.

## Files

- `src/tassall/model_store/model_store.py` - bare-W normalization,
  vocabulary, validator, warmup.
- `src/tassall/model_store/lbp_weights.py` - KW `W` conversion.
- `src/tassall/orchestrator.py` - override-path normalization + validation
  chaining.
- `src/tassall/market_data/market_data.py` - clean-calendar gate extension.
- `src/tassall/indicators/lbp.py` - `W` branch, terminal guard,
  calendar-required contract, docstrings.
- `src/tassall/contracts.py` - `LbpConfig.units` docstring note only.
- `tests/model_store/test_model_store.py`,
  `tests/model_store/test_lbp_weights.py`, `tests/indicators/test_lbp.py`,
  `tests/test_orchestrator.py`, market_data test coverage.
- `docs/MODEL-CONFIG.md`, `docs/layers/indicators.md`,
  `docs/layers/model-store.md`, `docs/layers/market-data.md`
  (DECISIONS + CLAUDE.md at close).

## Deferred

- PV validation of `W` lookbacks - impossible; PV has no weekly lookback
  option (recorded in `docs/reference/pv-weekly-parity.md`, conclusion 4).
- `W` under monthly trading - rejected by design, not deferred.
- `W-SAT` / `W-SUN` trading aliases - not in the weekly set; nothing trades
  weekends. Bare `W` is NOT deferred: it normalizes to `W-FRI` (Design 2).
- Day-of-week variation as a sweep/optimization target - deliberately out
  (high overfitting risk, low signal).
- Bimonthly/quarterly trading; multiple-asset holding; dynamic stock
  universe - parked separately (see issue #222 Scope).
- Frequency-awareness gaps noted during #220 (activity metrics gated to ME,
  fixed 36-period Calmar window) - separate concern, not touched here.
