# Warmup window as a unit-aware calendar span (`warmup_days`) (#220)

**Type:** fix - warmup fetch window is sized by `trading_frequency` instead of the LBP lookback's own unit, starving sub-monthly runs of monthly-unit lookbacks.
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`, `src/tassall/market_data/market_data.py`, `src/tassall/orchestrator.py`, tests, docs.
**Branch:** fix/warmup-days-unit-aware  (this PR closes #220)
**Status:** GO v3 (approved for implementation)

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
the proof that a corrected span lets the weekly TDM run honor its requested
start (no warmup shortfall) instead of losing ~9 months. The weekly and monthly
runs keep their own first live bars (different cadence grids); parity is on the
*requested* window, not on identical first dates - see Tests.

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
deliberately conservative calendar-day reach, then take the max. `0` when there
are no LBP terms (ASSET / PORTFOLIO keep `warmup_days = 0`). An **unknown unit**
(anything other than `M`/`D`) must raise `ModelError` here (see below), not be
silently coerced.

Per-term reach (the `+1` covers `pct_change` needing N+1 points; conversions are
deliberately large because surplus leading history beyond the required lookback
is inert to results, while under-fetching reintroduces the bug):

- `M` (months): `(length + 1) * 31` days. `31` per month exceeds the ~30.44
  calendar average, so this always reaches at least `length + 1` month-ends.
- `D` (trading days): `(length + 1) * 2` days. A deliberately large fixed factor
  of 2, chosen over a fine-grained business-to-calendar formula because
  `lbp_lengths` has no configured upper bound and a proportional-plus-fixed
  cushion (e.g. `ceil((length+1)*7/5)+7`) falls behind holiday accumulation for
  long lookbacks - Codex's review showed a `200 D` window under that formula can
  land ~6 observations short on a real holiday-bearing calendar. `* 2` clears the
  worst-case calendar-to-trading-day ratio (~365/251, plus local holiday
  clustering) with wide margin at every length; the only cost is fetching more
  inert leading history.

Rationale, precisely (narrowed per review): the reach only controls how far back
leading history is fetched. Fetching **surplus** history *beyond* what the
lookback requires is results-neutral - LBP uses fixed-period `pct_change`, and
Simulation is the sole truncation point at `start_date`, so extra earlier rows
change nothing in the live window. This neutrality does **not** extend to
*correcting an under-fetched run*: making previously-missing first-live scores
available is exactly the intended bugfix and legitimately changes
selection / effective-window behavior and returns for the affected
weekly-monthly and daily-unit models. That change is desired, not a regression.

Preserves `ME`/`M`: a `12 M` model yields `(12+1)*31 = 403` days, which reaches
slightly earlier than today's `relativedelta(months=13)` - strictly >= today's
monthly coverage, so the effective start of existing monthly models is unchanged.

Corrects daily-unit under-fetch (same fix, confirmed in-scope by review): today
`D`/`B` frequencies use `timedelta(days=n)`, treating trading days as calendar
days and under-fetching (a `200 D` lookback needs ~290+ calendar days, not 201).
Leaving it unfixed would make `warmup_days` knowingly non-unit-aware, so it stays
in this fix. It is not results-neutral for genuinely under-fetched daily models
(see above) and exact-window daily-model tests will change.

### Unknown-unit handling

`_derive_warmup_days` introduces the first Model Store branch on `lbp_units`
value (today Model Store validates list arity and weight sum but not the unit
token; the Indicator layer is what rejects an unknown unit, later). To avoid a
silent wrong-coercion, an unrecognised unit must raise `ModelError` at derivation
(hydration and override-recompute), with a clear message naming the bad token.
This moves the failure earlier and is covered by a test.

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

- Reject `warmup_days` as a direct override in **`_partition_overrides()`'s
  `derived_fields`** set - this is the correct choke point, not
  `_validate_override_conflicts()`. Every direct `warmup_days` override is then
  rejected before flat replacement, whether or not an LBP override accompanies
  it. Note: `_partition_overrides()`'s current derived-field error is hard-coded
  for `open_run`, so the implementation must emit a `warmup_days`-specific clear
  error (do not reuse the `open_run` wording).
- With rejection moved to `derived_fields`, **remove** the now-redundant
  `warmup_periods` branch from `_validate_override_conflicts`
  (`orchestrator.py:1155`) entirely; it is safe to drop because the
  derived-field rejection covers the standalone and LBP-combination cases alike.
- In the LBP-override recompute path (`orchestrator.py:1310`), replace
  `warmup_periods=warmup` with `warmup_days=<derived>` and call
  `_derive_warmup_days`.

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
4. `orchestrator.py`: add `warmup_days` to `_partition_overrides()`'s
   `derived_fields` (with a `warmup_days`-specific error), drop the redundant
   `_validate_override_conflicts` branch, fix the recompute path.
5. Tests + docs (below).

No tiering; land as one PR.

## Tests

- **Regression (headline):** a monthly-unit LBP model produces the **same**
  `_warmup_start` / fetch-window start regardless of `trading_frequency`
  (`ME` vs `W-FRI` vs `D`). This is the frequency-independence assertion that
  directly encodes the fix. Rewrite the existing frequency-parametrized window
  test (`test_market_data.py:1018`), which currently asserts the old
  frequency-dependent behavior.
- **Requested-window parity (was "effective-start parity"):** the two cadences do
  NOT share a first live period - an `ME` model's first period is the month-end
  (`1998-01-31`) while a `W-FRI` model's is the first weekly bar (`1998-01-02`),
  because `_window_shortfalls()` compares `ME` by calendar month and `W-*` by ISO
  week. So do not assert equal first dates. Instead assert *requested-window
  parity*: for each cadence, the first live period equals its own expected bar,
  `start_shortfall is False`, the run summary shows the same **undecorated**
  requested start date (no `*`), and the weekly run emits no leading-gap warning
  attributable to insufficient warmup.
- **Long-`D` holiday sufficiency (behavioral, not formula):** a long daily-unit
  lookback (e.g. `200 D`) on a **holiday-bearing** daily index has its first live
  score **populated** (not NaN) at the requested start. Assert the realized score
  availability, not just the derived `warmup_days` number - this is what proves
  the `* 2` factor actually clears holidays.
- **Mixed-unit:** a model with `30 D` + `12 M` terms yields
  `warmup_days == max(D-reach(30), M-reach(12))` and the month term wins
  (`403 > (30+1)*2 = 62`).
- **Unknown-unit:** a config with an `lbp_units` token other than `M`/`D` raises
  `ModelError` at hydration (and at override-recompute), with the bad token named.
- **Derivation values:** update `test_model_store.py` warmup assertions from
  counts to day spans (`12 M` -> `403`; `24 M` -> `775`; per-universe max still
  wins).
- **ASSET/PORTFOLIO:** `warmup_days == 0` unchanged.
- **Non-overridable:** `--set warmup_days=...` is rejected via `derived_fields`
  with a `warmup_days`-specific message; remove the old standalone-override and
  LBP-conflict-raise tests for `warmup_periods`.
- Preserve the existing fix-178 leading-shortfall tests green (warmup sizing does
  not mask a genuine too-short-data shortfall). An integration assertion with
  genuinely late-starting data strengthens the weekly no-warning regression but
  is not required.
- Mechanical: rename `warmup_periods=` -> `warmup_days=` in all fixtures and
  recompute any asserted numbers.

Acceptance criteria:

- `tassall tdm --set "start_date=1998-01-01" --set "trading_frequency=W-FRI"`
  honors the requested start: no leading-gap warnings, no `*` effective-start
  asterisk in the summary. (The weekly first live period is `1998-01-02`, not
  the `ME` run's `1998-01-31`; the point is that neither is decorated with a
  warmup shortfall.)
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
  independent, non-overridable calendar-day span. Add a **superseding addendum**
  (do not edit the old entry in place) for the "Known limitation (deferred):
  warmup_periods derives from model-level max" note at `DECISIONS.md:1467`, but
  record the factual sequence accurately: `_derive_warmup` **already** traverses
  all four universe configs for lengths (that note is already stale w.r.t.
  per-universe traversal), and this change newly fixes the lost *units* and adds
  correct mixed-unit calendar comparison. Do not claim this change alone closes
  a per-universe-traversal gap that current code already handled.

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
