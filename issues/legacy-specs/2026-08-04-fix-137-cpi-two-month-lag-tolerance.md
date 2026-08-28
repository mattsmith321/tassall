# Kickoff: Tolerate a two-CPI-month trailing lag before escalating to STALE/NaN

Issue: **#137**. Label: `fix`. Branch: `fix/137-cpi-two-month-lag-tolerance`. This
PR should close #137. Refines the #122 CPI-lag work (spec
`2026-08-02-fix-122-inflation-coverage-window.md`); surfaced while validating #124.

**Design stance — widen the tolerated-lag band from one CPI month to two, reusing
`TRAILING_LAG`.** For a run whose window ends in the current (incomplete) month, the
latest published CPI is normally *two* months behind the window end: month X's CPI
releases mid month X+1, and the current month has no CPI yet. #122 tolerates only a
one-month lag, so a routine early-in-the-month run nulls out real metrics (`Real End
Balance`, `Real CAGR` → `n/a`) purely because last month's CPI has not been released.
Widen the grace to two months. **No new enum state, no new code path:** both
downstream consumers (`_compute_real_metrics`, `_compute_annual_inflation`) already
key on `TRAILING_LAG`, so classifying a two-month lag as `TRAILING_LAG` makes real
metrics compute-through-the-last-observation automatically. **Bounded:** at ≥3 CPI
months behind, coverage stays `TRAILING_STALE` (WARNING + `NaN`), so a genuinely
stale figure still never renders as current.

> **Revision 2 — folds Codex spec-review #1 (NO-GO).** Three blockers: (1) the doc
> inventory missed `analytics.md:157`/`:160` and the `_compute_real_metrics` docstring
> at `analytics.py:606`, all of which also pin the old one-month bound — now listed and
> scoped as comment-only. (2) The widened band drops a *two*-month trailing tail, so a
> January-ending run drops Dec+Jan across the year boundary; a cross-year
> `_compute_annual_inflation` regression (Jan- and Feb-ending) is added. (3) The
> stale-test re-point could leave a covered value after `last_obs`; the recipe is
> corrected to keep the series consistent with `last_obs` (mask January onward,
> `window_end=2026-03`, `last_obs=2025-12-31`). Confirmed by Codex: threshold logic
> correct, no downstream code change needed, the five old-boundary tests are the
> complete set, xenon stays B(8), keep the count-bearing log wording.

---

## Objective

`_classify_inflation_coverage` (`analytics.py:482-489`) currently classifies:

- `months_behind <= 0` → `FULL`
- `months_behind == 1` → `TRAILING_LAG` (tolerated publication lag; INFO; real
  metrics computed through the last observation)
- `months_behind >= 2` → `TRAILING_STALE` (WARNING; real metrics `NaN`)

The `== 1` grace was sized for the BLS publication lag alone. It does not account for
running *inside the current incomplete month* on top of that lag, which is the normal
two-month state for a current-month run. Widen the grace to two months so a normal
early-August run keeps its real metrics.

### Repro (2026-08-04)

```
tassall tdm-mjs --set start_date=1975-01-01 --set end_date=2026-08-03
WARNING tassall.analytics - Inflation data for 'CPIAUCSL' is 2 CPI months behind
the window end; real metrics unavailable (NaN). Last observation 2026-06-30,
window ends 2026-08. Refresh CPI to close the gap.
... Real End Balance, Real CAGR = n/a
```

After the fix this run classifies `TRAILING_LAG` → finite real metrics through
`2026-06-30`, INFO (silent under the default `quiet` level).

---

## Scope

### In scope
- `_classify_inflation_coverage`: widen the `TRAILING_LAG` band to `1 <= months_behind
  <= 2`; escalate to `TRAILING_STALE` at `months_behind >= 3`.
- `_log_inflation_coverage`: generalize the `TRAILING_LAG` INFO message so it reads
  correctly for a one- *or* two-month lag (it currently hardcodes "one CPI month
  behind").
- `_compute_real_metrics` **docstring** (`analytics.py:606`): "no more than one month
  stale" → "no more than two months stale". Comment-only; the helper body does not
  change (it already keys on the `{FULL, TRAILING_LAG}` enum set, not a count).
- Update the committed tests that pin the old one-month boundary (enumerated below).
- Doc sync: `docs/layers/analytics.md`, `contracts.py` field docstring, a
  `docs/DECISIONS.md` addendum refining the 2026-08-02 bound.

### Out of scope / deferred
- No new `_InflationCoverage` state. The two-month case is `TRAILING_LAG`, not a
  distinct class — the whole value of reusing it is that the compute-through-last-obs
  behavior falls out of the existing `{FULL, TRAILING_LAG}` whitelist for free.
- No named publication-lag constant. A fixed threshold of 3 is simplest and is the
  owner-chosen approach (issue open question #1).
- No current-month / wall-clock awareness. The threshold is flat: any run ≤2 CPI
  months behind is tolerated, regardless of when its window ends. A window ending in a
  *past* month that happens to be two CPI months stale is now also tolerated as LAG.
  This is accepted — two months is within normal CPI publication reality irrespective
  of the window end, and it keeps the classifier a pure month-space comparison with no
  clock dependency (owner decision; see Rejected).
- No change to the endpoint-growth-ratio math, the monthly grid, `_calendar_window`,
  `_compute_real_metrics` body, or `_compute_annual_inflation` body. Only the
  classifier threshold and one log string move.
- No `excel.py` / `orchestrator.py` / `market_data.py` change.
- No `contracts.py` **schema** change — docstring wording only.

---

## Design (all in `src/tassall/analytics/analytics.py` unless noted)

### 1. Classifier threshold — `_classify_inflation_coverage` (`analytics.py:482-489`)

```python
    months_behind = (window_end_month - last_observation_month).n
    if months_behind <= 0:
        return _InflationCoverage.FULL
    return (
        _InflationCoverage.TRAILING_LAG
        if months_behind <= 2
        else _InflationCoverage.TRAILING_STALE
    )
```

Only the `== 1` → `<= 2` comparison changes. Everything downstream keys on the enum,
not the count:

- `_compute_real_metrics` (`analytics.py:611`) already computes for `{FULL,
  TRAILING_LAG}` and slices CPI through `last_observation_month`, so a two-month lag
  now produces finite real scalars deflated through the last published month — exactly
  the compute-through-last-obs behavior the issue asks for (open question #2), with no
  new branch.
- `_compute_annual_inflation` (`analytics.py:556`) already drops trailing NaNs for
  `{FULL, TRAILING_LAG}`. Under the widened band it drops up to **two** trailing NaN
  months (was one). `_drop_trailing_nans` removes the maximal contiguous trailing NaN
  run of any length, so this is already correct. The one edge worth noting: a run
  ending in month M whose only two months of a calendar year (e.g. a Jan+Feb-ending
  run) are both the dropped trailing lag leaves that year absent — the same, correct
  "no covered CPI for it yet" outcome the existing zero-covered-trailing-year test
  already locks for the one-month case.

### 2. Log message — `_log_inflation_coverage` (`analytics.py:502-511`)

The `TRAILING_LAG` branch currently hardcodes "is one CPI month behind". Generalize it
to state the actual count with correct singular/plural (no em-dashes, keep INFO):

```python
    if coverage is _InflationCoverage.TRAILING_LAG:
        assert inflation_bounds is not None
        months_behind = (window_end_month - inflation_bounds[1].to_period("M")).n
        logger.info(
            "Inflation data for '%s' is %d CPI %s behind the window end "
            "(within the publication-lag tolerance); real metrics use CPI "
            "through %s (window ends %s).",
            ticker,
            months_behind,
            "month" if months_behind == 1 else "months",
            inflation_bounds[1].date(),
            window_end_month,
        )
        return
```

This reuses the same `(window_end_month - last_obs.to_period("M")).n` expression the
`TRAILING_STALE` branch already computes (`analytics.py:515`), so both severity
branches report the count the same way. The singular/plural word is a single inline
expression — no new complexity tier; the helper stays ≤ B.

> **Open wording choice (for spec review):** the recommended message keeps the count
> ("is 2 CPI months behind … within the publication-lag tolerance") because at two
> months the run is at the edge of tolerance and the number is an honest soft
> heads-up. A count-free alternative ("is within the CPI publication lag of the window
> end …") reads cleaner but is slightly less precise. Recommendation: keep the count.

### 3. `_compute_real_metrics` docstring — `analytics.py:606`

The one-line docstring "Return real CAGR and end balance when CPI is no more than one
month stale." becomes "... no more than two months stale." **Body unchanged** — the
helper already admits `{FULL, TRAILING_LAG}` and slices CPI through
`last_observation_month`; only the prose was pinned to the old bound.

### 4. No other analytics change

`_InflationCoverage`, `_calendar_window`, `_period_alias`,
`_compute_monthly_inflation`, the `_compute_real_metrics` **body**,
`_compute_annual_inflation`, `_drop_trailing_nans`, and `compute()` are untouched.

---

## Files

### Create
- `docs/specs/2026-08-04-fix-137-cpi-two-month-lag-tolerance.md` — this spec.

### Modify
- `src/tassall/analytics/analytics.py` — classifier threshold (`482-489`);
  `TRAILING_LAG` log message (`502-511`); `_compute_real_metrics` docstring (`606`).
- `src/tassall/contracts.py` — `MetricsResult.real_cagr` / `.real_end_balance`
  docstring (contract comment at `~774`): change the tolerated bound wording from "one
  CPI month" to "up to two CPI months" and the stale escalation from "≥2" to "≥3".
  Docstring only; no schema change.
- `docs/layers/analytics.md` — update every spot that pins the old one-/two-month
  bound: `71-73` ("one-CPI-month publication lag" → "up-to-two-CPI-month";
  "at-least-two-month-stale" → "at-least-three-month-stale"), `99-101` (same), `157`
  (FULL/one-month LAG → FULL/up-to-two-month LAG; "at-least-two-month STALE" →
  "at-least-three-month STALE"), `160` ("one-month LAG notice" → "up-to-two-month LAG
  notice"), and the `193` note.
- `docs/DECISIONS.md` — addendum (draft below) refining the 2026-08-02 one-month bound.

### Leave unchanged
- `src/tassall/presentation/excel.py`, `src/tassall/orchestrator.py`,
  `src/tassall/market_data/*`, all `MetricsResult` / `RunSummaryRecord` schemas.

---

## Tests / Acceptance (`tests/analytics/test_analytics.py`)

### New / widened coverage
- **Classifier boundary (widen `TestInflationCoverage::test_trailing_severity_uses_
  cpi_months`, `:1439-1461`):** with `window_end = 2026-09`, add/adjust cases so
  `last_observation` `2026-08-31` → `TRAILING_LAG` (1 behind), `2026-07-31` →
  `TRAILING_LAG` (2 behind, **was STALE**), `2026-06-30` → `TRAILING_STALE` (3
  behind). This is the headline behavior change; assert both the new-LAG and the
  new-STALE boundary explicitly.
- **Two-month lag is finite (new behavioral):** a monthly run two CPI months behind
  yields finite `real_cagr` / `real_end_balance` deflated through `last_observation`
  and logs **INFO, not WARNING**. Mirror `test_one_month_lag_is_finite_at_every_
  trading_frequency` for the two-month case.
- **Message states the count (new / fold into the logging test):** the `TRAILING_LAG`
  INFO record for a two-month lag contains "2 CPI months"; for a one-month lag contains
  "1 CPI month" (singular/plural correct).
- **Two-month trailing tail across a year boundary (new):** the widened band drops up
  to two trailing NaN months, so a **January-ending** two-month-lag run drops both
  December and January — the prior year is a partial compounded through November and
  the new year is **absent** (not `NaN`, not a crash). Add a `_compute_annual_inflation`
  regression under `TRAILING_LAG` for this cross-year case, and a **February-ending**
  companion (drops January + February → new year absent, prior year unaffected). This
  extends the existing one-month `test_zero_covered_trailing_year_is_absent`
  (`:1797`) to the two-month tail.

## Committed-test impact (flag; do not silently rewrite)

The two-month lag is exactly the scenario several #122 tests built as the STALE / NaN
case. Each must be **re-pointed to a ≥3-month gap** to keep testing STALE, and their
"2 CPI months behind" text assertions become "3 CPI months behind":

- `TestInflationCoverage::test_trailing_severity_uses_cpi_months` (`:1439-1461`) — the
  `2026-07-31 → TRAILING_STALE` row flips to `TRAILING_LAG`; add a `2026-06-30 →
  TRAILING_STALE` row (see New coverage above).
- `TestInflationCoverage::test_coverage_logging_severity` (`:1487-1512`) — the STALE
  arm builds `last_obs=2026-07-31`, `window_end=2026-09` (2 behind → now LAG).
  Re-point to `last_obs=2026-06-30` (3 behind) and update the assertion from
  `"2 CPI months behind"` to `"3 CPI months behind"`. The LAG arm asserts
  `"one CPI month behind"` (`:1499`) — update to the new message text (e.g.
  `"1 CPI month"`).
- `test_stale_coverage_has_nan_real_and_nan_affected_year` (`:1734-1761`) — builds
  `last_obs=2026-01-31`, `window_end=2026-03` (2 behind → now LAG). Re-point so it stays
  ≥3 behind **and the series stays consistent with `last_obs`** (no covered value after
  the declared last observation): keep `window_end=2026-03`, move `last_obs=2025-12-31`,
  and mask January onward — i.e. `inflation = [0.01, nan, nan, nan]` over the same
  `2025-12-31 … 2026-03-31` index. Then `months_behind = 3` → `TRAILING_STALE`,
  `covered` (≤ 2025-12) is the single finite `0.01` (guard passes), `annual[2025]`
  finite, `annual[2026]` `NaN`. (An alternative — extend the fixture through April and
  mask every post-December month — also works; the point is that no finite value may
  sit after `last_obs`.)
- `test_compute_stale_warns_and_nan_for_strategy_and_benchmark` (`:1878-1891`) — the
  `_compute_with_cpi_last_observation` helper uses model end `2026-09-30`; calling it
  with `last_observation=2026-07-31` is 2 behind → now LAG (finite). Re-point to
  `last_observation=2026-06-30` (3 behind) to keep STALE + NaN, and update
  `"2 CPI months behind"` → `"3 CPI months behind"`.
- `test_compute_threads_lag_to_strategy_benchmark_and_annual` (`:1857-1876`) — uses
  `last_observation=2026-08-31` (1 behind), still LAG. Only the asserted message text
  (`"one CPI month behind"`, `:1873`) changes to the new wording.

No nominal `TestPVVerification` change (monthly goldens do not move — this touches only
the trailing-lag classification, not the growth-ratio math).

Full suite green: `python -m pytest -q`.

---

## DECISIONS.md addendum (draft)

`## [2026-08-04] CPI trailing-lag tolerance widened from one to two CPI months`

Refines the [2026-08-02] "bounded to one CPI month" decision. For a run whose window
ends in the current incomplete month, the latest published CPI is normally **two**
months behind the window end (BLS releases month X's CPI mid month X+1, and the current
month has no CPI yet), so the one-month grace nulled real metrics on routine
early-in-the-month runs. Widen the tolerated `TRAILING_LAG` band to **two CPI months**;
escalate to `TRAILING_STALE` (WARNING + `NaN`) at **three**. No new coverage state and
no new code path — both downstream consumers already key on `TRAILING_LAG`, so a
two-month lag computes real metrics through the last published month automatically; the
deflator now trails the nominal end by ≤2 CPI months by design. The threshold stays a
flat month-space comparison with no wall-clock dependency: a past-month window that is
two CPI months stale is likewise tolerated (accepted — two months is within normal CPI
publication reality regardless of window end). Bound preserved at the new edge: a
genuinely stale (≥3-month) figure still renders `NaN` + WARNING, never as current.
Contained to Analytics (+ a `contracts.py` docstring). Independent of #121.

---

## Verification (Windows / PowerShell) — full CI gate set

```powershell
.venv\Scripts\Activate.ps1
python -m ruff format --check .
python -m ruff check .
python -m mypy src/
python -m xenon --max-absolute B --max-modules B --max-average A src/
python -m pytest -q
# Motivating case (two CPI months behind, current-month run):
tassall tdm-mjs --set start_date=1975-01-01 --set end_date=2026-08-03
#   -> no WARNING; Run Summary shows Real CAGR / Real End Balance (not n/a)
tassall tdm-mjs --set start_date=1975-01-01 --set end_date=2026-08-03 --info
#   -> single INFO line: "is 2 CPI months behind ... within the publication-lag tolerance"
```

---

## Rejected / not done

- **A new `_InflationCoverage` state for the two-month case** — needless; reusing
  `TRAILING_LAG` is exactly what makes compute-through-last-obs free.
- **A named publication-lag constant driving the threshold** — a fixed 3 is simplest
  and reads clearly at the one call site (issue open question #1).
- **Current-month / wall-clock–aware tolerance (only forgive current-month runs)** —
  more machinery (compare against today), nondeterministic across the calendar, and
  the flat two-month bound is defensible on its own. Rejected in favor of the flat
  threshold.
- **Finite real scalars at ≥3 CPI months** — unbounded, un-flagged staleness; stays
  `NaN` + WARNING.

---

## Definition of Done

- [ ] `_classify_inflation_coverage`: `TRAILING_LAG` for `1 <= months_behind <= 2`,
      `TRAILING_STALE` for `>= 3`; `FULL` unchanged.
- [ ] `_log_inflation_coverage` `TRAILING_LAG` message states the count with correct
      singular/plural; INFO; no em-dashes; helper stays ≤ B under xenon.
- [ ] No other analytics behavior change (math, grid, `_calendar_window`,
      `_compute_real_metrics`/`_compute_annual_inflation` bodies untouched); the only
      non-test edit beyond the classifier + log message is the `_compute_real_metrics`
      docstring at `:606`.
- [ ] Tests: classifier boundary widened (2-behind → LAG, 3-behind → STALE),
      two-month-lag finite + INFO behavioral case, message count/plural asserted,
      cross-year two-month-tail regression (Jan- and Feb-ending → new year absent);
      every committed test that pinned the old one-month boundary re-pointed to a
      ≥3-month gap with a `last_obs`-consistent series and updated "N CPI months behind"
      text. Nominal `TestPVVerification` untouched.
- [ ] `contracts.py` field docstrings (`~774`), `docs/layers/analytics.md`
      (`71-73`/`99-101`/`157`/`160`/`193`), and a newest-first `docs/DECISIONS.md`
      addendum updated the same session; no schema change.
- [ ] Full gate set green: ruff format/check, mypy, xenon, pytest.
```
