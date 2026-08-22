# Warmup window as a unit-aware calendar span (`warmup_days`) (#220)

**Type:** fix - warmup fetch window is sized by `trading_frequency` instead of the LBP lookback's own unit, starving sub-monthly runs of monthly-unit lookbacks.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/market_data/market_data.py`, `src/tassall/orchestrator.py`, tests, docs.
**Branch:** fix/warmup-days-unit-aware  (this PR closes #220)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Size the market-data warmup fetch window by the LBP lookback's **calendar
reach** (a function of `lbp_lengths` and `lbp_units`), independent of
`trading_frequency`. This fixes the defect where a monthly-unit LBP at weekly
cadence fetches only ~13 weeks of warmup instead of ~13 months, and loses
otherwise-available runway.

Concretely, the warmup requirement is replaced by a single unit-agnostic
calendar-day span carried on the Model as a derived, internal-only field
`warmup_days`. The Model Store computes it unit-aware; Market Data simply
subtracts it from `start_date`. See #220 for the full root-cause analysis and
the proof that a corrected span makes the weekly TDM run start on the same date
as the monthly one.

### Root cause recap

- `_derive_warmup` (`model_store.py:1037`) returns `max(lbp_lengths)`, discarding
  `lbp_units`.
- `_warmup_start` (`market_data.py:326`) converts that bare count to a calendar
  span using `trading_frequency` (`W-*` -> `timedelta(weeks=n)`), which is the
  wrong axis. The unit that mattered (the LBP unit) was thrown away at storage
  and a different unit (rebalance cadence) substituted at consumption.
- The `ME`/`M` case is correct only by coincidence (bar axis and unit axis are
  both months).

## Scope

In scope:

- Replace `Model.warmup_periods` (a bare count with an implicit,
  frequency-guessed unit) with `Model.warmup_days` (an explicit derived calendar
  span in days). Rename, not alias.
- Rework `_derive_warmup` -> `_derive_warmup_days`: compute the max calendar
  reach across every `(length, unit)` term of every universe LBP config,
  unit-aware. This fixes the mixed-unit case (`30 D` + `12 M`) for free by
  reducing over per-term reach instead of raw length.
- Simplify `_warmup_start` to `start_date - timedelta(days=model.warmup_days)`,
  removing all `trading_frequency` branching and the unrecognised-frequency
  fallback warning.
- Make `warmup_days` **non-overridable**: it is a derived internal value. Remove
  the `--set warmup_periods` override surface, remove the LBP-conflict guard that
  existed only because it was overridable, and reject `warmup_days` as a user
  override key.
- Update the PriceData cache key to reference `warmup_days`.
- Correct the pre-existing daily-unit under-fetch (see Design) that falls out of
  the unified calendar conversion.
- Update all touched docs and add a `docs/DECISIONS.md` addendum.

Out of scope (but informs the design):

- Adding LBP units beyond `M`/`D` (e.g. `W`, day-of-week anchored). The
  derivation is structured so those slot in as new unit -> reach cases, but none
  are implemented here.
- Additional indicators beyond LBP. `warmup_days` is defined as the max reach
  across all warmup-requiring indicators; today LBP is the sole contributor, and
  the derivation is structured so a future indicator contributes another
  candidate to the same `max`, but no other indicator is added here.
- The `* 21` monthly-to-daily return approximation in `lbp.py` (intentional,
  PV-confirmed) - untouched.
- Other weekly-cadence gaps tracked separately (activity metrics gated to `ME`;
  Calmar's fixed 36-period window).

## Design

### The field

`contracts.py`: rename `warmup_periods: int = 0` to `warmup_days: int = 0`.
Docstring: "Derived calendar-day span of price history required before
`start_date` to warm up all indicators. Internal, computed by Model Store from
the LBP configuration; never set from INI and not user-overridable."

`warmup_days` is the **max calendar reach across all warmup-requiring
indicators**. Only LBP exists today, so it is derived from the LBP configs; the
derivation must be shaped so another indicator's reach can be folded into the
same `max` later without restructuring.

### Derivation (`_derive_warmup_days`, Model Store)

For each `(length, unit)` pair across all four universe LBP configs
(`default_lbp`, `possession_lbp`, `offensive_lbp`, `defensive_lbp`), compute a
generous calendar-day reach, then take the max. `0` when there are no LBP terms
(ASSET / PORTFOLIO keep `warmup_days = 0`).

Per-term reach (the `+1` covers `pct_change` needing N+1 points; conversions are
deliberately generous because over-fetching leading history is results-neutral
while under-fetching reintroduces the bug):

- `M` (months): `(length + 1) * 31` days.
- `D` (trading days): `ceil((length + 1) * 7 / 5) + 7` days (business-to-calendar
  scaling plus a holiday cushion).

Rationale for generosity being safe: `warmup_days` only controls how far back
leading history is fetched. Every value in the live window (`start_date`
onward) is unchanged - the indicator's first-valid date depends on data
availability plus lookback, and Simulation truncates to `start_date`. So extra
leading history is inert to results; only under-fetch is harmful.

Preserves `ME`/`M`: a `12 M` model yields `(12+1)*31 = 403` days, which reaches
slightly earlier than today's `relativedelta(months=13)` - same or earlier
warmup coverage, so the effective start of existing monthly models is unchanged.

Corrects daily-unit under-fetch (bonus, same fix): today `D`/`B` frequencies use
`timedelta(days=n)`, treating trading days as calendar days and under-fetching
(e.g. a `200 D` lookback needs ~280 calendar days, not 201). The new `D`-term
conversion fixes this. It only fetches more leading history, so it is
results-neutral, but exact-window daily-model tests will change.

### Consumption (`_warmup_start`, Market Data)

Replace the whole body with:

```python
new_start: date = model.start_date - timedelta(days=model.warmup_days)
return new_start
```

No `trading_frequency` branching, no `+1` (folded into the derivation), no
unrecognised-frequency warning. The existing fetch-window floor at
`market_data.py:212` stays: `window_start = min(_warmup_start(model),
start_date - relativedelta(months=1))`, so a `warmup_days = 0` model still
fetches at least one month of lead as before.

### Non-overridable

- Remove the `warmup_periods` branch from `_validate_override_conflicts`
  (`orchestrator.py:1155`).
- In the LBP-override recompute path (`orchestrator.py:1310`), replace
  `warmup_periods=warmup` with `warmup_days=<derived>` and call
  `_derive_warmup_days`.
- Ensure `warmup_days` is **rejected** as a flat `--set` override key (today
  `warmup_periods` was accepted standalone). Implementation must confirm where
  flat override keys are validated/applied and add `warmup_days` to the rejected
  set, with a clear error.

### Cache key

`market_data.py:87`: `model.warmup_periods` -> `model.warmup_days`. The derived
value changes (e.g. 12 -> 403), so cache keys shift and the first post-deploy run
re-fetches; this is benign.

## Implementation

1. `contracts.py`: rename field + docstring.
2. `model_store.py`: `_derive_warmup` -> `_derive_warmup_days`, unit-aware max
   reach; update all three call sites (XDM/BAA branch, the two `= 0` branches
   stay `0`, the `replace(... warmup_periods=...)` becomes `warmup_days=`).
3. `market_data.py`: simplify `_warmup_start`; update the cache-key field.
4. `orchestrator.py`: drop the conflict guard branch, fix the recompute path,
   reject `warmup_days` as an override key.
5. Tests + docs (below).

No tiering; land as one PR.

## Tests

- **Regression (headline):** a monthly-unit LBP model produces the **same**
  `_warmup_start` / fetch-window start regardless of `trading_frequency`
  (`ME` vs `W-FRI` vs `D`). This is the frequency-independence assertion that
  directly encodes the fix. Rewrite the existing frequency-parametrized window
  test (`test_market_data.py:1018`), which currently asserts the old
  frequency-dependent behavior.
- **Effective-start parity:** on shared fixture data, a weekly monthly-unit model
  reaches the same effective start (first live period) as the equivalent monthly
  model - the concrete #220 symptom.
- **Mixed-unit:** a model with `30 D` + `12 M` terms yields
  `warmup_days == max(D-reach(30), M-reach(12))` and the month term wins.
- **Derivation values:** update `test_model_store.py` warmup assertions from
  counts to day spans (e.g. `12 M` -> `403`; `24 M` -> `775`; per-universe max
  still wins).
- **ASSET/PORTFOLIO:** `warmup_days == 0` unchanged.
- **Non-overridable:** `--set warmup_days=...` is rejected; remove the old
  standalone-override and LBP-conflict-raise tests for `warmup_periods`.
- Mechanical: rename `warmup_periods=` -> `warmup_days=` in all fixtures and
  recompute any asserted numbers.

Acceptance criteria:

- `tassall tdm --set "start_date=1998-01-01" --set "trading_frequency=W-FRI"`
  starts cleanly at `1998-01-01` (no leading-gap warnings, no `*` effective-start
  asterisk), matching the `ME` run.
- Full suite green; no `warmup_periods` references remain in `src/`.

## Constraints

- `contracts.py` remains the single home for all dataclasses (rename in place).
- Layer boundaries unchanged: derivation stays in Model Store, window sizing in
  Market Data. `_warmup_start` must not consult `trading_frequency`.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10.
  `_derive_warmup_days` (per-term loop + unit branch) and the trivial
  `_warmup_start` both stay well under.
- Leading-gap warning behavior for genuinely-too-short data
  (`fix-178`) must be preserved - warmup sizing does not suppress it.

## Docs

- `docs/layers/market-data.md` - window fields + step 4: warmup is a
  frequency-independent calendar-day span.
- `docs/layers/model-store.md` - warmup derivation is unit-aware day reach;
  `warmup_days`.
- `docs/USAGE.md` - remove the `warmup_periods` override paragraphs (~363-378).
- `docs/ARCHITECTURE.md:368-375` - drop the `warmup_periods` override wording.
- `contracts.py` field docstring.
- `docs/DECISIONS.md` - addendum: warmup is now a unit-aware, frequency-
  independent, non-overridable calendar-day span. Supersede the "Known limitation
  (deferred): warmup_periods derives from model-level max" note at
  `DECISIONS.md:1467` (per-universe and mixed-unit are now covered); do not edit
  that entry in place, add a superseding addendum.

## Files

- `src/tassall/contracts.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/market_data/market_data.py`
- `src/tassall/orchestrator.py`
- `tests/` (model_store, market_data, orchestrator, and fixtures in conftest /
  integration / indicators / strategies that set `warmup_periods=`)
- `docs/layers/market-data.md`, `docs/layers/model-store.md`, `docs/USAGE.md`,
  `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`

## Deferred

- Non-`M`/`D` LBP units (`W`, day-of-week anchored).
- Non-LBP indicators contributing to `warmup_days`.
- The `* 21` return approximation; other weekly-cadence gaps.
