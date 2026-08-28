# Kickoff: Inflation coverage over the covered window (not all-or-nothing NaN)

Issue: **#122**. Label: `fix`. Branch: `fix/122-inflation-coverage-window`. This PR
should close #122. Companion (independent): #121. Builds on #101.

**Design stance — use the data we have, bounded to one CPI month, on a monthly
grid.** When the backtest runs one CPI month past the last published observation
(the normal ~2-week BLS publication lag), compute real metrics over the *covered*
window instead of voiding them, and stop treating a routine monthly lag as a
per-model `WARNING`. **Inflation is computed on a monthly grid independent of the
model's trading frequency** (as PortfolioVisualizer does), so the frequency never
distorts coverage or the deflated endpoint. **No imputation** — the uncovered
trailing month is excluded, not fabricated. **Bounded:** finite real metrics are
produced only when the run is ≤1 CPI month behind; at ≥2 months (or a leading /
interior gap) real scalars are `NaN` with a `WARNING`, so a stale figure never
renders as current.

> **Revision 5 — folds Codex spec-review #4 (NO-GO); month-space simplification.** Rev
> 4 resolved type-safety, caller inventory, and complexity; three calendar-arithmetic
> bugs remained, all in `_calendar_window`. Rev 5 reformulates that helper in
> **month-space** (`pd.Period("M")`), which removes the exact-timestamp fragility:
> (1) **baseline from the first period's `start_time`** (was `end_time` — a real bug:
> a Q3 run yielded an Aug baseline, so only September CPI entered `cpi_growth`;
> correct is a Jun baseline so Jul-Aug-Sep all enter). (2) **preserve weekly anchors**
> (`W-FRI` stays `W-FRI`; only bare `W` is Sunday) so a week's period end lands in the
> right CPI month. (3) **normalize observation bounds to CPI months** so a
> month-start-labeled source (Aug = 08-01) is not silently excluded by a month-end
> index. All comparisons are year-month, not timestamp. This is the last spec pass —
> remaining risk is calendar edge cases better caught by the real test suite than
> another paper review.

> **Revision 4 — folds Codex spec-review #3 (NO-GO).** Rev 3 closed the `None`-order
> and annual-default blockers but left four issues. Rev 4: (1) **Calendar-window
> normalization (blocker 1).** The monthly grid must not derive its bounds from raw
> period *labels* — a QS Q3 labels July 1 (spans through September) and a Q Q1 labels
> March 31 (spans January-March), so Q and QS would slice different CPI and
> mis-classify staleness. A new `_calendar_window` helper normalizes the first/last
> period labels to a **baseline month** and a **period-end** via `pd.Period`; CPI is
> sliced and classified against those, and a Q≡QS equivalence test locks it.
> (2) **Type-safe signatures (blocker 2).** `_compute_real_metrics` guards
> `None` monthly-series/bounds → `NaN` pair up front (enum state does not narrow an
> Optional for strict mypy); full defaulted signatures specified. (3) **Renamed-caller
> inventory (blocker 3).** Every `_compute_inflation_period_returns` and
> `_compute_metrics(..., inflation_returns=)` caller enumerated, including the omitted
> `test_missing_cpi_under_custom_data_dir_degrades_to_nan`. (4) **`compute()`
> complexity (blocker 4).** The severity switch is extracted to
> `_log_inflation_coverage` so `compute()` stays ≤ B. Also: the interior-NaN guard is
> reframed as defense against a malformed derived series (not native-gap detection),
> and the monthly-equivalence regression asserts against an independently-computed
> Fisher value, not a nonexistent stored golden.

> **Revision 3 — folds Codex spec-review #2 (NO-GO), owner decision A2.** Rev 2
> resolved prior blockers 4 and (most of) 6. Rev 3 closes blockers 1, 2, 3 by a
> design change (owner-approved): **decouple inflation from trading frequency and
> compute it on a monthly grid**, then derive real scalars from the telescoping
> **endpoint growth ratio** `real_growth = nominal_growth / cpi_growth` that #101
> already documents. This dissolves the whole quarterly/period-label problem class
> (blocker 1) rather than patching it: coverage is classified from CPI observation
> **dates vs the backtest window**, not from a model-period NaN pattern, so there is
> no period-end normalization, no quarter-dropping, and no quarter-start
> mis-deflation. It also makes the classifier bounds-driven, which removes the
> `None`-ordering contradiction (blocker 2). New consumer params are defaulted
> (blocker 3). **Monthly models are numerically unchanged** (their monthly grid is
> already the trading grid), so TDM/ADM goldens do not move; only non-monthly models
> change, from wrong/`NaN` to correct and PV-matching.

> **Revision 2 — folds Codex spec-review #1 (NO-GO).** (1) Severity counts CPI
> months from the last native observation, not the last covered model period.
> (2) Bounded-to-`NaN` policy at ≥2 months (owner decision). (3) Empty/all-NaN
> guards. (4) Scope corrected to "no contract *schema* change" (docstring update
> only). (5) Committed-test impact rewritten against the actual tests (additive; no
> existing trailing-scalar-NaN assertion to flip). (6) CI gate set (ruff/mypy/xenon)
> added; real computation extracted to keep blocks ≤ B(10). (7) Zero-covered year
> renders blank/`NaN`. *(Superseded in part by Rev 3's monthly-grid restructure.)*

---

## Objective

Two defects surface on every run whose end date is one CPI month past coverage
(e.g. an Aug-2026 run ending `2026-07-31` while CPI is published through
`2026-06-30`):

1. **All real metrics are voided wholesale.** The real gate in `_compute_metrics`
   (`analytics.py:1046`) is `if not aligned_inflation.isna().any()`. A single
   uncovered trailing period makes `real_cagr` and `real_end_balance` `NaN`
   across the whole backtest, and `_compute_annual_inflation` (`:411`) `NaN`s the
   whole calendar year. PV still reports real figures through the last published
   month. We are currently **stricter than the reference tool**.
2. **A routine monthly condition logs as a per-model `WARNING`.** An 8-model
   config prints 8 identical warnings; a grid search buries the run output under
   dozens. The lag is expected and self-healing, not a warning.

Fix both, entirely within `analytics.py` (plus a `contracts.py` docstring).

---

## Scope

### In scope
- Compute inflation on a **monthly grid** regardless of `trading_frequency`.
- Compute `real_cagr` / `real_end_balance` from the endpoint growth ratio when the
  run is ≤1 CPI month behind (`TRAILING_LAG`) or fully covered (`FULL`).
- At **≥2 CPI months** behind (`TRAILING_STALE`) or a **leading / interior** gap
  (`BROKEN`), real scalars are `NaN` (bounded-mismatch policy).
- `annual_inflation`: compound monthly CPI per calendar year; for `FULL`/`LAG` the
  current year shows a ≤1-month-short partial; for `STALE`/`BROKEN` affected years
  are `NaN`; a year with zero covered months renders blank/`NaN`.
- Reclassify log severity by **CPI months behind** (last native observation →
  normalized `window_end`): 1 → `INFO` (silent under default `quiet`); ≥2 →
  `WARNING`; leading/interior gap → `WARNING`.

### Out of scope / deferred
- The CPI live-FRED backfill chain and NSA→SA switch (**#121**, independent). This
  fix does not remove the one-month lag; it changes how we *handle* it.
- Imputing / nowcasting the missing month (rejected).
- Real over a covered **suffix** for a leading gap — leading gaps are `BROKEN`.
- Any presentation change. Real fields already exist and render finite-or-blank;
  this fix only makes them finite more often, within the bound. **Zero `excel.py` /
  `orchestrator.py` edits.**
- Any `contracts.py` **schema** change — only the existing field docstring updates.

---

## Design (all in `analytics.py` unless noted)

### 0. Principle — monthly inflation, endpoint growth ratio

`real_end_balance` and `real_cagr` depend only on total nominal growth and total CPI
growth over the window (#101's own note, spec §4: `∏(1+real_r) = ∏(1+r)/∏(1+infl) =
nominal_growth / CPI_growth`). So we do **not** need per-period Fisher deflation at
the trading frequency. Compute CPI growth on a **monthly** grid — the grid CPI is
natively published on — and combine with the nominal total growth. This is
frequency-independent by construction and matches PV, which always reports inflation
monthly/annually irrespective of the run's frequency.

### 1. `_calendar_window` — normalize labels to calendar bounds (blocker 1)

The nominal growth is `∏(1+period_returns)` over the actual simulated periods; the
CPI deflator must span the **same calendar interval**. Period *labels* are not that
interval: for `QS`, Q3 labels `2026-07-01` but represents the quarter through
`2026-09-30`; for `Q`, Q1 labels `2026-03-31` but spans Jan-Mar. Slicing/classifying
off raw labels makes Q and QS disagree and mis-measures staleness. Normalize the
first/last labels to calendar bounds:

All boundary arithmetic is **month-space** (`pd.Period("M")`) — inflation is monthly,
so only the *month* a boundary falls in matters. This is what removes the
exact-timestamp fragility.

```python
def _period_alias(trading_frequency: str) -> str:
    """Map a resample rule to a pd.Period base freq, PRESERVING weekly anchors.
    Helper-only aliases (M, QE) are accepted here even though _PERIODS_PER_YEAR
    does not list them. Unknown -> raise (fail loud)."""
    if trading_frequency.startswith("W"):
        return trading_frequency            # 'W' (Sun) or 'W-FRI' etc., kept as-is
    return {"ME": "M", "MS": "M", "M": "M", "QE": "Q", "Q": "Q", "QS": "Q",
            "D": "D", "B": "D"}[trading_frequency]


def _calendar_window(
    portfolio_index: pd.DatetimeIndex, trading_frequency: str
) -> tuple[pd.Period, pd.Period]:
    """(baseline_month, window_end_month) as pd.Period('M'): the CPI deflator baseline
    (start-date dollars) and the calendar month of the last simulated period's end.
    cpi_growth then telescopes to CPI(window_end_month) / CPI(baseline_month)."""
    pfreq = _period_alias(trading_frequency)
    first = pd.Period(portfolio_index[0], freq=pfreq)
    last = pd.Period(portfolio_index[-1], freq=pfreq)
    baseline_month = first.start_time.to_period("M") - 1   # month BEFORE the start
    window_end_month = last.end_time.to_period("M")
    return baseline_month, window_end_month
```

- `baseline_month` derives from the first period's **`start_time`** (not `end_time`):
  for a Q3 run (Q or QS) `start_time = Jul 1` → baseline `Jun`, so `cpi_growth` spans
  `Jul, Aug, Sep`. For a monthly model this equals the month before
  `portfolio_value.index[0]`, so `cpi_growth = CPI(window_end)/CPI(baseline)` matches
  #101's Fisher deflator **exactly** (Fisher-equality test, §Tests).
- `window_end_month` derives from the last period's `end_time` (Sep for both Q and QS
  Q3; the correct CPI month for a `W-FRI` week that ends late in a month), used for
  staleness — so Q≡QS and weekly anchors classify correctly.
- Weekly anchors are preserved; only bare `W` defaults to Sunday.

### 2. `_compute_monthly_inflation` (replaces `_compute_inflation_period_returns`)

Rename and re-aim the helper (`analytics.py:~372-408`) to produce a **monthly**
inflation-returns series over the backtest window, independent of
`trading_frequency`:

- From `price_data.prices[[inflation_ticker]]`, `resample("ME").last().ffill()`,
  `pct_change(1)` → month-end-indexed monthly returns.
- Restrict to months in `(baseline_month, window_end_month]` from `_calendar_window`,
  selecting by **year-month** (`series.index.to_period("M")`), so a quarter
  contributes all three of its months. #101's fetch-window widening already
  guarantees the `baseline_month` observation; keep it.
- Mask months **after** `last_observation`'s month to `NaN`, comparing in month-space
  (`series.index.to_period("M") > last_obs.to_period("M")`), so a month-start-labeled
  source (Aug = `08-01`) does not drop the Aug month-end return. Months before
  `first_observation` fall to the leading-gap branch of the classifier.
- Return the monthly series (`name="inflation_return"`). **Do not** reindex to the
  trading-frequency `weights_index`. **Emit no log here** — logging moves to the
  `_log_inflation_coverage` helper (below) so severity is computed once, from dates.

### 3. Coverage classifier — bounds/date driven (resolves blockers 1 and 2)

```python
class _InflationCoverage(enum.Enum):
    FULL = "full"                      # CPI covers through the window end
    TRAILING_LAG = "trailing_lag"      # 1 CPI month behind the window end
    TRAILING_STALE = "trailing_stale"  # >= 2 CPI months behind
    BROKEN = "broken"                  # absent CPI, leading gap, or interior gap


def _classify_inflation_coverage(
    monthly_inflation: pd.Series,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    baseline_month: pd.Period,
    window_end_month: pd.Period,
) -> _InflationCoverage:
    """Classify CPI coverage from observation months and the normalized calendar
    window (from `_calendar_window`), all in month-space — frequency-independent, so
    daily/weekly/monthly/quarterly (Q and QS) classify identically for the same lag."""
    if inflation_bounds is None:
        return _InflationCoverage.BROKEN            # no CPI at all / missing file
    first_obs_month = inflation_bounds[0].to_period("M")
    last_obs_month = inflation_bounds[1].to_period("M")
    if baseline_month < first_obs_month:
        return _InflationCoverage.BROKEN            # leading gap: no deflator baseline
    months_index = monthly_inflation.index.to_period("M")
    covered = monthly_inflation[months_index <= last_obs_month]
    if covered.empty or covered.isna().any():
        return _InflationCoverage.BROKEN            # malformed derived series (guard)
    months = (window_end_month - last_obs_month).n   # CPI months behind
    if months <= 0:
        return _InflationCoverage.FULL
    return (
        _InflationCoverage.TRAILING_LAG
        if months == 1
        else _InflationCoverage.TRAILING_STALE
    )
```

`_cpi_months_behind` is folded into the Period subtraction `(window_end_month -
last_obs_month).n`; reuse that expression in `_log_inflation_coverage` for the STALE
`%d`.

Notes:
- **Blocker 1 dissolved:** `window_end` is the normalized calendar end (Sep 30 for
  both Q and QS Q3), so a quarterly run one CPI month behind is `TRAILING_LAG` and
  gets a finite real endpoint ≤1 month stale — no quarter-dropping, no Q/QS hazard.
- **Blocker 2 dissolved:** the `None`/absent path returns `BROKEN` up front; coverage
  is not derived from a NaN scan, so there is no "FULL-before-None" ordering.
- The `covered.isna().any()` check is a **defensive guard against a malformed derived
  series**, not native-gap detection: `resample("ME").last().ffill()` cannot see a raw
  missing CPI month, so no-internal-gap still rests on #101's committed-CPI invariant.
  The guard keeps the existing interior-gap test `NaN` and stops `.dropna()` in §5
  from silently under-deflating past an injected `NaN`.
- Complexity ≈ B(7); under ceiling.

### 4. Logging — extracted severity switch (`_log_inflation_coverage`)

`compute()` classifies once, then delegates the severity switch to a helper so
`compute()` (currently B(7)) stays under budget (blocker 4):

```python
def _log_inflation_coverage(
    ticker: str,
    coverage: _InflationCoverage,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    baseline_month: pd.Period,
    window_end_month: pd.Period,
) -> None: ...  # STALE %d = (window_end_month - inflation_bounds[1].to_period("M")).n
```

Messages (**no em-dashes**; name the covered-through date):
- `FULL` — no log.
- `TRAILING_LAG` — `logger.info`:
  `"Inflation data for '%s' is one CPI month behind the window end (publication lag); real metrics use CPI through %s (window ends %s)."`
- `TRAILING_STALE` — `logger.warning` (`%d` = `(window_end_month - last_obs_month).n`):
  `"Inflation data for '%s' is %d CPI months behind the window end; real metrics unavailable (NaN). Last observation %s, window ends %s. Refresh CPI to close the gap."`
- `BROKEN` — `logger.warning` (bounds may be `None` — format defensively):
  `"Inflation data for '%s' does not cover the backtest window (observation bounds %s, window %s to %s); real metrics unavailable (NaN). Nominal metrics remain valid."`

Default level is `quiet` = `WARNING` (`cli.py:948`), so `TRAILING_LAG` `INFO` is
silent on normal runs, reappearing under `--info`. This is the per-model spam fix.
`compute()` passes the resulting coverage + monthly series + bounds into the
metric/annual helpers so they never re-derive severity.

### 5. Real scalars — endpoint growth ratio, bounded, type-safe (`_compute_real_metrics`)

Extract a helper (keeps `_compute_metrics`, already B(9), under the ceiling). The
`None` guard is explicit — enum state does **not** narrow the Optional bounds/series
for strict mypy (blocker 2):

```python
def _compute_real_metrics(
    period_returns: pd.Series,
    monthly_inflation: pd.Series | None,
    coverage: _InflationCoverage,
    inflation_bounds: tuple[pd.Timestamp, pd.Timestamp] | None,
    periods_per_year: float,
    start_balance: float,
) -> tuple[float, float]:
    """(real_cagr, real_end_balance). NaN pair unless FULL or a 1-CPI-month lag; the
    CPI deflator then trails the nominal end by <= 1 month by design."""
    nan_pair = (float("nan"), float("nan"))
    if (
        monthly_inflation is None
        or inflation_bounds is None
        or coverage not in (_InflationCoverage.FULL, _InflationCoverage.TRAILING_LAG)
    ):
        return nan_pair
    last_obs_month = inflation_bounds[1].to_period("M")  # bounds narrowed by the guard
    months_index = monthly_inflation.index.to_period("M")
    covered = monthly_inflation[months_index <= last_obs_month].dropna()
    cpi_growth = float((1.0 + covered).prod())
    nominal_growth = float((1.0 + period_returns).prod())
    real_growth = nominal_growth / cpi_growth
    n = len(period_returns)
    real_cagr = float(real_growth ** (periods_per_year / n) - 1.0) if n >= 1 else 0.0
    real_end_balance = float(start_balance * real_growth)
    return real_cagr, real_end_balance
```

- `cpi_growth` telescopes to `CPI(last_obs) / CPI(baseline)` (the `_calendar_window`
  baseline) — the same start-date-dollar deflator #101 uses, so **a monthly model
  reproduces #101's current values exactly** (its trading grid *is* monthly). Assert
  this against an **independently-computed Fisher value** in tests (the current #101
  unit test *derives* its expected value rather than storing a constant, so capture a
  pre-change value or recompute the Fisher product in-test — §Tests).
- `real_cagr` uses the nominal `n` and `periods_per_year` (same horizon as nominal
  CAGR), mirroring `_compute_cagr`'s `∏(1+r)^(ppy/N)-1` with the `N<1 → 0` guard, so
  the two are directly comparable despite the ≤1-month-shorter CPI endpoint.
- For `TRAILING_LAG` the deflator runs through `last_obs` (≤1 CPI month short of the
  nominal end) — the accepted, bounded mismatch. For `STALE`/`BROKEN`, `NaN` pair.
- **`_compute_metrics` full signature:** add `monthly_inflation: pd.Series | None =
  None`, `coverage: _InflationCoverage = _InflationCoverage.BROKEN`, `inflation_bounds:
  tuple[pd.Timestamp, pd.Timestamp] | None = None` (all defaulted, so universe/asset
  and test callers are unaffected → `NaN` real, unchanged). The `inflation_returns=`
  keyword used by current callers is **renamed** to `monthly_inflation` (see the
  committed-test inventory for every call site). The benchmark call (`:210`) passes
  the same trio, so benchmark parity is free.

### 6. Annual inflation — monthly compounding, trailing-partial only within bound

```python
def _compute_annual_inflation(
    monthly_inflation: pd.Series,
    coverage: _InflationCoverage = _InflationCoverage.BROKEN,
) -> dict[int, float]:
    """Compound monthly CPI by calendar year. For FULL/LAG the current year compounds
    over its covered months (partial); for STALE/BROKEN affected years are NaN. A
    year with zero covered months renders blank/NaN."""
    series = monthly_inflation
    if coverage in (_InflationCoverage.FULL, _InflationCoverage.TRAILING_LAG):
        series = _drop_trailing_nans(series)  # <= 1 trailing month; never a whole year
    annual = series.resample("YE").apply(
        lambda values: (
            float("nan") if values.isna().any() else float((1.0 + values).prod() - 1.0)
        )
    )
    return {int(timestamp.year): float(value) for timestamp, value in annual.items()}
```

- `coverage` defaults to `BROKEN` (**blocker 3**): the existing one-arg call
  (`test_analytics.py:1407`) keeps today's behavior (no trailing drop → interior-gap
  years `NaN`, covered years finite) with no signature break.
- `_drop_trailing_nans` removes only the maximal contiguous tail NaN run. Under
  `FULL`/`LAG` that is ≤1 month, so it can never delete a whole calendar year; a
  January-ending run whose sole current-year month is the dropped lag simply has that
  year absent (correct — no covered CPI for it yet).
- Non-monthly models now get **monthly-compounded** annual inflation (more correct
  and PV-matching); monthly models are unchanged.

### 7. Contract docstring (no schema change) — `contracts.py`

`MetricsResult.real_cagr` / `.real_end_balance` / `.annual_inflation` already exist
(`contracts.py:~769-771`). **No schema change.** Update their docstring from
"NaN = inflation unavailable" to: *finite = computed on a monthly CPI grid over the
covered window, the CPI deflator trailing the nominal end by ≤1 month by design;
`NaN` = coverage broken (leading/interior gap or absent CPI) or ≥2 CPI months stale.*
Comment-only; the single-file contract rule is unaffected.

### 8. No presentation / market_data change

- `excel.py` / `orchestrator.py` — unchanged; finite renders, `NaN` renders blank.
- `market_data.py` — unchanged; `observation_bounds` already supplies the native
  first/last CPI dates (`market_data.py:309`).

---

## Files

### Create
- `docs/specs/2026-08-02-fix-122-inflation-coverage-window.md` — this spec.

### Modify
- `src/tassall/analytics/analytics.py` — `_InflationCoverage`, `_period_alias`,
  `_calendar_window`, `_classify_inflation_coverage`,
  `_log_inflation_coverage`, `_drop_trailing_nans`, `_compute_real_metrics`;
  rename `_compute_inflation_period_returns` → `_compute_monthly_inflation` (monthly
  grid over `(baseline, window_end]`, mask to bounds, no trading-freq reindex, no
  log); `compute()` derives `(baseline, window_end)` via `_calendar_window`, reads
  `inflation_bounds`, classifies once, calls `_log_inflation_coverage`, threads
  coverage + monthly series + bounds into both `_compute_metrics` calls (renamed
  `monthly_inflation=` keyword) and `_compute_annual_inflation`; `_compute_metrics`
  real gate → `_compute_real_metrics` (defaulted params); `_compute_annual_inflation`
  monthly compounding + defaulted `coverage`.
- `src/tassall/contracts.py` — **docstring only** for the three `MetricsResult`
  fields.
- `docs/layers/analytics.md` — document the monthly-grid principle, endpoint
  growth-ratio real scalars, date-based coverage classes, CPI-months-behind severity,
  and the ≤1-month deflator lag.
- `docs/DECISIONS.md` — addendum (draft below).

### Leave unchanged
- `src/tassall/presentation/excel.py`, `src/tassall/orchestrator.py`,
  `src/tassall/market_data/*`, all `MetricsResult` / `RunSummaryRecord` schemas.

---

## Tests / Acceptance (`tests/analytics/test_analytics.py`)

**Calendar-window unit** (`_calendar_window` / `_period_alias`): for `ME`, `MS`, `Q`,
`QS`, `D`, `window_end_month`/`baseline_month` are the correct year-months; an unknown
frequency raises. **Q ≡ QS equivalence (assert the exact tuple):** a Q3 run (Q *and*
QS) over Jul-Sep yields `(baseline_month=2026-06, window_end_month=2026-09)` for both,
and **all three of Jul/Aug/Sep enter `cpi_growth`** (not just September — the Rev-4
baseline bug). **Weekly anchor:** a `W-FRI` run whose last period ends `2026-01-30`
gives `window_end_month=2026-01` (not `2026-02`, which bare `W`/Sunday would give).

**Classifier unit cases** (`_classify_inflation_coverage`, month-space):
`bounds=None` → BROKEN; `baseline_month < first_obs_month` (leading) → BROKEN; interior
NaN ≤ `last_obs_month` → BROKEN; `window_end_month ≤ last_obs_month` → FULL; 1 month
behind → TRAILING_LAG; ≥2 → TRAILING_STALE. **Month-start-native bound:** a source
whose `last_observation` is `2026-08-01` still covers the `2026-08-31` return (FULL,
not a spurious July stop).

**Behavioral cases:**
- **Monthly-model regression (critical):** a monthly fixture with full coverage
  yields `real_cagr` / `real_end_balance` equal to an **independently-computed Fisher
  value** (`∏((1+r)/(1+infl))`) — the current #101 test *derives* its expected value
  rather than storing a constant, so recompute the Fisher product in-test (or capture
  a pre-change value) and assert equality, proving the monthly grid + growth-ratio is
  a no-op for monthly models. No INFO/WARNING.
- **TRAILING_LAG — monthly (headline):** run ends one CPI month past `last_obs` →
  finite real (assert `real_end_balance == start_balance * nominal_growth /
  cpi_growth`); log record is **`INFO`, not `WARNING`**; current-year
  `annual_inflation` is a finite partial.
- **TRAILING_LAG — quarterly & daily (the A2 win):** a **quarterly** run (Q and QS)
  one CPI month behind and a **daily** run one CPI month behind both classify LAG →
  **finite** real with the CPI deflator ≤1 month short of nominal, **INFO** (proves
  frequency-independence and that quarterly no longer drops a whole quarter).
- **TRAILING_STALE:** ≥2 CPI months behind → real scalars **`NaN`**; **`WARNING`**;
  affected trailing year(s) `NaN`; prior covered years finite.
- **BROKEN — interior gap:** an interior masked month ≤ `last_obs` → real `NaN`;
  `WARNING`; affected year `NaN`, others finite. (Existing interior-gap test remains
  `NaN`.)
- **BROKEN — leading gap (regression of #101):** window starts before CPI history →
  real `NaN`; `WARNING`; pre-coverage years `NaN`.
- **BROKEN — absent CPI:** `bounds=None` → real `NaN`; `WARNING`.
- **Benchmark parity:** benchmark `MetricsResult` carries the same real metrics in
  LAG, `NaN` in STALE/BROKEN.
- **Annual monthly compounding for a quarterly model:** `annual_inflation[year]`
  equals the monthly-compounded CPI for that calendar year regardless of the model's
  quarterly frequency (PV-matching).
- **Zero-covered trailing year:** a January-ending LAG run whose only current-year
  month is dropped → that year absent/blank (no crash).
- Full suite green: `python -m pytest -q`.

## Committed-test impact (accurate inventory — flag; do not silently rewrite)

Monthly models are numerically unchanged, so nominal + #101 monthly goldens do not
move. These existing #101 tests:
- `test_real_metrics_are_nan_when_any_inflation_period_is_masked` — interior gap →
  still `NaN` (BROKEN); if it relied on the trading-frequency series shape, update it
  to construct the interior gap on the monthly series (still expects `NaN`).
- `test_annual_inflation_mixed_year_nan_and_partial_year_finite` — interior gap;
  unchanged via the defaulted `coverage=BROKEN` path (no trailing drop).
- `test_inflation_returns_mask_trailing_native_coverage_gap` — asserted the
  trading-frequency helper's returned series shape; **update** to the monthly helper
  (`_compute_monthly_inflation`) returning a monthly series masked to bounds.
- `TestInflationWindowWidening::test_midmonth_start_has_complete_inflation_and_finite_real_cagr`
  — full coverage → still finite (now via growth ratio); confirm the value.
- `TestInflationObservationBounds::test_bounds_use_non_nan_native_observations` —
  bounds only → unchanged.

**Renamed-caller updates (blocker 3 — mechanical, enumerate all; Codex-verified line
numbers):**
- Helper rename `_compute_inflation_period_returns` → `_compute_monthly_inflation` —
  update the call sites at `tests/analytics/test_analytics.py:1322` and
  `tests/market_data/test_market_data.py:1099` & `:1153`, **and the import symbols** at
  `tests/analytics/test_analytics.py:47` and `tests/market_data/test_market_data.py:22`.
- Keyword rename `_compute_metrics(..., inflation_returns=...)` → `monthly_inflation=`
  — update every keyword caller: `tests/analytics/test_analytics.py:1348`, `:1370`,
  `:1391` and `tests/market_data/test_market_data.py:1175`. These callers keep the
  defaults for `coverage` / `inflation_bounds` unless they exercise coverage.

New work is otherwise additive (calendar-window + classifier matrix, Q≡QS
equivalence, quarterly/daily LAG, STALE, severity). Direct `_compute_metrics` callers
that keep the defaults get `NaN` real (unchanged). Do not touch nominal
`TestPVVerification`.

---

## DECISIONS.md addendum (draft)

`## [2026-08-02] Inflation coverage — monthly grid, endpoint growth ratio, bounded to one CPI month`

Record: real metrics and the annual `Inflation` column are computed on a **monthly
CPI grid independent of `trading_frequency`** (as PortfolioVisualizer does), with
real scalars derived from the telescoping **endpoint growth ratio** `real_growth =
nominal_growth / cpi_growth` #101 already documents. This decouples inflation from
the model frequency, so coverage is classified from CPI observation **dates vs the
backtest window** — no per-period masking, period-end normalization, or
quarter-dropping — and quarterly/weekly runs get correct, PV-matching real metrics.
When the run extends past the last published CPI month (BLS publication lag), real
figures use CPI **through the last published month** rather than being voided; the
missing month is excluded, not imputed. **Bounded (owner decision):** finite real
scalars only within **one CPI month** (`TRAILING_LAG`); at **≥2 months**
(`TRAILING_STALE`) or a leading/interior gap (`BROKEN`) the scalars are `NaN` + a
`WARNING`, so a stale figure never renders as current. Severity counts CPI months
from the last native observation; the 1-month lag logs `INFO` (silent under the
default `quiet` level, killing per-model warning spam on grid searches). **Monthly
models are numerically unchanged.** Contained to Analytics (+ a `contracts.py`
docstring); no schema, presentation, or market-data change. Independent of #121.

---

## Verification (Windows / PowerShell) — full CI gate set

```powershell
.venv\Scripts\Activate.ps1
python -m ruff format --check .
python -m ruff check .
python -m mypy src/
python -m xenon --max-absolute B --max-modules B --max-average A src/
python -m pytest -q
# Real relief on the motivating case (run ends one CPI month past coverage):
tassall tdm.ini                 # no per-model WARNING; Run Summary shows Real CAGR / Real End Balance (not n/a)
tassall tdm.ini --info          # the single INFO coverage line reappears
tassall TDM --excel-results     # Annual Returns shows a partial current-year Inflation cell
```

---

## Rejected / not done

- **Impute the missing month** (ffill / duplicate / zero) — fabricates a deflator
  reading as real data; the exact thing the reference tools avoid.
- **Finite real scalars at ≥2 CPI months** — unbounded, un-flagged staleness in a
  future UI; `NaN` + `WARNING` instead (owner decision).
- **Inflation at the trading frequency** (A1: period-end normalization,
  quarter-dropping) — patches a frequency coupling the monthly grid removes at the
  root; would still deny quarterly runs the real metrics PV provides.
- **45-day / wall-clock recency heuristic** — nondeterministic; severity counts CPI
  months from the last native observation.
- **Covered-suffix real metrics for a leading gap** — shifts the window start and
  misleads; leading gaps stay `BROKEN`.

---

## Definition of Done

- [ ] Inflation computed on a monthly grid (`_compute_monthly_inflation`) over
      `(baseline, window_end]`, independent of `trading_frequency`; no reindex.
- [ ] `_period_alias` + `_calendar_window` normalize labels to `(baseline,
      window_end)`; **Q ≡ QS equivalence tested**; unknown frequency raises.
- [ ] `_InflationCoverage`, `_classify_inflation_coverage` (month-space, bounds/date
      driven), `_log_inflation_coverage`, `_drop_trailing_nans`, `_compute_real_metrics`
      added; every new block ≤ B under xenon; `compute()` stays ≤ B after extracting
      the log switch.
- [ ] Real scalars via endpoint growth ratio, finite only for FULL / TRAILING_LAG;
      `NaN` for TRAILING_STALE / BROKEN; **type-safe `None` guard** (no reliance on
      enum for narrowing); benchmark parity; **monthly-model values equal an
      independently-computed Fisher value**.
- [ ] Severity counts CPI months from the last native observation to the normalized
      `window_end`; frequency-robust (quarterly Q/QS + daily one-month lags →
      LAG/INFO/finite).
- [ ] `compute()` classifies once, delegates logging to `_log_inflation_coverage`
      (INFO/WARNING by class, no em-dashes, covered-through named), threads coverage +
      monthly series + bounds downstream.
- [ ] `_compute_annual_inflation` monthly compounding; partial current year for
      FULL/LAG, `NaN` for STALE/BROKEN; defaulted `coverage`; zero-covered year
      blank/`NaN`.
- [ ] `contracts.py` field docstrings updated; **no schema change**.
- [ ] No `excel.py` / `orchestrator.py` / `market_data.py` changes.
- [ ] Tests per the matrix, incl. calendar-window + Q≡QS, monthly-regression Fisher
      equality, quarterly/daily LAG, STALE, leading/interior/absent BROKEN, benchmark
      parity, annual monthly compounding, zero-covered year. **All renamed
      `_compute_inflation_period_returns` / `inflation_returns=` callers updated**
      (incl. `test_market_data.py:1099`, `:1162`, `test_analytics.py:1338`); nominal
      `TestPVVerification` untouched.
- [ ] `docs/layers/analytics.md` + `docs/DECISIONS.md` addendum updated same session.
- [ ] Full gate set green: ruff format/check, mypy, xenon, pytest.
```
