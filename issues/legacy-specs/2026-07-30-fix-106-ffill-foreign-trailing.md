# fix: `_ffill_foreign_rows` fabricates trailing rows, masking stale-source coverage gaps

**Type:** Bugfix (correctness; a stale/short universe source silently completes
instead of clipping-and-flagging)
**Issue:** #106
**Status of this spec:** v3, revised after two Codex spec-review rounds (2026-07-30).
**Files:**
`src/tassall/market_data/market_data.py` (`_ffill_foreign_rows` + its two call
sites + the `has_backfill` guard + one comment), plus docs and tests (listed at
the end).

---

## Problem

A model whose universe ticker has a stale / short data source runs to the model
`end_date` with fabricated trailing rows, and nothing flags the results as
incomplete. Discovered while validating TASSALL against PortfolioVisualizer:

```powershell
tassall CASHX --set "source=PV"
# TASSALL: End Date 2026-06-30, Final Balance 1825   (no shortfall flag)
# PV, same model: Jan 1998 - Jun 2026, Final Balance 1836 (data through Apr)
```

`CASHX.xlsx` (a monthly PV series) actually ends **April 2026**. PV reports the
real data through the last observation; TASSALL silently extends CASHX to June
with flat (0%) months, reports a clean `End Date 2026-06-30`, and carries no
shortfall `*`. The debug workbook shows CASHX frozen at its April value yet
marked `available` in May and June:

```
                CASHX        SPY        CPI
2026-04-30  23.799509  27.368583  33.981629   <- CASHX real last observation
2026-05-31  23.799509  28.808875  34.196221   <- fabricated (frozen)
2026-06-30  23.799509  28.511585  34.076731   <- fabricated (frozen)
```

`CASHX` is a **single-asset ASSET model** — the whole traded universe is that one
ticker. That matters for the acceptance criteria (see D4).

### Root cause

`_ffill_foreign_rows()` (`market_data.py:450-460`), called from inside
`_build_price_matrix` (L319 for prices, L328 for the provenance frame),
forward-fills every row a ticker does not natively have ("foreign" rows) to
repair legitimate calendar mismatches (e.g. FRED publishes rates on market
holidays that equity sources omit). It makes **no distinction between interior
and trailing foreign rows**:

```python
def _ffill_foreign_rows(frame, native_indices) -> None:
    for ticker, native_idx in native_indices.items():
        if ticker not in frame.columns:
            continue
        foreign_mask = ~frame.index.isin(native_idx)
        if foreign_mask.any():
            frame.loc[foreign_mask, ticker] = frame[ticker].ffill()[foreign_mask]
```

The default benchmark `SPY` is a daily series current through today, so the
combined (outer-join) price index carries month-end rows for May and June that
come only from SPY. Those rows are foreign to the monthly CASHX (last native
observation April), so CASHX's April value is copied forward into them. Two
consequences:

1. **Fabricated flat months.** May/June become 0% returns, so the final balance
   freezes at the April value (1825) instead of reflecting the real data end.
2. **The trailing gap is masked.** This fill runs inside `_build_price_matrix`
   (L319), so it precedes both the availability mask (L148) and `_check_coverage`
   (L155). By the time they run, CASHX looks non-NaN through June:
   - availability mask -> `prices.notna()` -> CASHX marked *available* May/June
     (`_build_availability_mask`, L393).
   - `_check_coverage` -> `windowed.dropna()` -> `last_valid = June 30`, so
     `_after_window_end` is False and **no trailing `CoverageGap` is emitted**
     (`market_data.py:660`).
   - `actual_end = prices.index.max()` = June 30, and — because CASHX is the sole
     traded ticker — Simulation's `_clip_dead_periods` (`simulation.py:300`)
     never sees the universe go dark, so `effective_end` stays June 30 and the
     summary date carries no `*`.

### Not a fresh regression — a half-closed old gap

The foreign-row fill has lived inside `_build_price_matrix` since backfill chains
landed (`d157387`); the #48 refactor (`a9fd82f`) only extracted the inline loop
into `_ffill_foreign_rows`. The 2026-07-17 coverage-ordering bugfix (commit
`409b59e`) moved `_check_coverage` ahead of the **general** `prices.ffill()`
(L158) and added the comment now at `market_data.py:150-152`:

> "(Calendar-mismatch NaNs were already filled selectively in
> `_build_price_matrix`, so remaining NaNs are real.)"

That assumption is exactly what is violated: the selective foreign-row fill also
fabricates **trailing** rows, so the "remaining NaNs" are not all real — the
trailing ones were already filled in. The ordering fix closed the general-ffill
hole and left the foreign-ffill hole open. (This was a code commit + inline
comment, **not** an ADR — there is no matching `docs/DECISIONS.md` entry to
supersede; the 2026-07-17 ADR entry is about per-universe LBP, unrelated.)
`docs/layers/market-data.md` (fetch-pipeline step 5, lines ~100-106, and the
"Availability mask built before ffill" layer decision, lines ~303-305) inherited
the same blind spot.

### Scope: application-wide, not PV-specific

Any universe ticker whose native data ends before the combined index max gets
its tail fabricated in the mask. Because the daily benchmark sets the index max
to "today" on essentially every run, the affected set is: all monthly-native
sources (PV, LZP, monthly CUSTOM) whose month-end index differs from the daily
benchmark, plus any stale ticker (even daily) not refreshed to the benchmark's
last date. A fresh, current daily ticker shares the benchmark's calendar and
escapes, which is why this went unnoticed.

This is the market-data half of the CASHX investigation. The `model_store`
defaults / fail-loud change was the other half, already shipped as #105/#108.

---

## Design decisions

### D1 — Discriminate foreign rows by position, not source

Restricting the fill to FRED (or any source allowlist) would re-break every
other legitimate calendar mismatch — monthly CPI against daily assets, a monthly
benchmark, differing exchange holidays — the moment a source is added. The
durable rule is positional:

- **Interior foreign rows** (between a ticker's first and last *genuine*
  observation) are true calendar mismatches -> fill them. Handles the
  FRED-holiday case generically, for any source pairing.
- **Leading / trailing foreign rows** (before the first or after the last
  genuine observation) are *absence of data*, not a mismatch -> leave NaN.

Concretely: bound the per-ticker foreign-row fill to that ticker's genuine
observation span. Leading NaNs already survive today (an ffill of a leading NaN
stays NaN — nothing precedes it), so the leading half of the bound is
belt-and-suspenders; the trailing half is the behavioral fix that stops the
fabrication.

### D2 — Bound by the non-NaN native span (`dropna` first/last), *not* validity-filtered and *not* the raw native index

**Corrected across two rounds.** Two candidates were rejected before the final
rule:

- **v1 — raw pre-join `native_indices` (`market_data.py:298`).** Wrong: source
  normalization does **not** drop present-but-NaN rows
  (`base_source.py:_normalize`), so a ticker's raw native index can extend *past*
  its last genuine observation. Counterexample (already exercised by
  `tests/market_data/test_market_data.py:910`,
  `test_bounds_use_non_nan_native_observations`): native rows
  `{…, Nov 30: value, Dec 31: NaN}` give `native_idx.max() = Dec 31`, so daily
  foreign rows throughout December fall inside `[first_native, Dec 31]` and get
  filled — fabricating availability for a month with no genuine data.
- **v2 — the validity-filtered `observation_bounds` (`_observation_bounds`,
  `market_data.py:429`).** Also wrong, subtly: `_observation_bounds` applies
  `valid_from`/`valid_to` *after* `dropna()` (L439-444), so a native non-NaN row
  **after `valid_to`** stays in `prices` (it is native, not foreign) while the
  bound stops at `valid_to`. `_check_coverage` scans unmasked `prices.dropna()`
  (L631), so it still sees that post-`valid_to` native row and treats the whole
  span as valid; the foreign rows this helper now leaves NaN in between become an
  **internal NaN run**, and past 1.5× period it raises a fatal
  `DataCoverageError` (L503-520). Those rows are filled today, so v2 would
  convert a currently-clean run into a fatal abort — a new regression.

**Final rule.** Bound the fill by each ticker's **non-NaN native observation
span** — `series.dropna()` first/last, computed pre-join, **without**
`valid_from`/`valid_to` filtering — and enforce validity **exclusively** through
the availability mask (which already applies the bounds, `market_data.py:401-413`).
This keeps two spans for two jobs:

- **Foreign-row membership** uses `native_indices`: a row is foreign iff it is not
  a native row. (An interior native *hole* — a present-but-NaN native row — is
  *not* foreign, so `_ffill_foreign_rows` still leaves it to the general ffill /
  internal-gap `DataCoverageError`, unchanged.)
- **The positional bound** uses `native_observed_bounds[ticker]` — the first/last
  **non-NaN** native observation, *not* validity-trimmed. A ticker with no non-NaN
  observation fills **nothing** — every foreign row stays NaN.

Why non-validity-filtered is correct: a foreign row inside the `dropna` span but
outside `[valid_from, valid_to]` gets filled in `prices` (keeping the series
continuous, so no spurious internal gap forms), while the availability mask still
marks it unavailable. Filling it is harmless — availability, the layer that owns
validity, prevents it from being traded — and it specifically avoids the v2 fatal
gap. This also cleanly handles the trailing present-but-NaN case: `dropna` stops
at the last real observation (Nov 30), so December foreign rows sit past the bound
and stay NaN.

`_ffill_foreign_rows` gains `native_observed_bounds` as a parameter, computed in
the `_build_price_matrix` ticker loop (alongside `native_indices`) as
`series.dropna()` min/max, or omitted when empty. `observation_bounds` (the
validity-filtered dict) is still computed unchanged for the `PriceData` contract
field — the two dicts have distinct jobs and are not merged.

### D3 — Bound the `source_tickers` provenance frame the same way, and tighten the `has_backfill` guard

**Corrected after review.** `_build_price_matrix` calls `_ffill_foreign_rows`
twice — on `prices` (L319) and on the `source_tickers` provenance frame `st`
(L328). The fix lives inside the helper, so bounding both is automatic and keeps
provenance consistent with prices (a row NaN in `prices` is NaN in `st`).

The v1 spec claimed the `has_backfill` guard (`market_data.py:331`,
`any((st[col] != col).any() for col in st.columns)`) was "already `True` in
practice" so the fix was neutral. **That claim is false** for the common
equal-start / unequal-end shape — which includes the core CASHX case's traded
column in a single-asset model, and any multi-ticker model whose tickers share a
start. Today, with the *unbounded* provenance fill, trailing cells hold the
canonical ticker string, so `st[col] != col` is `False` and `has_backfill` is
`False` -> `source_tickers is None`. After bounding, trailing provenance becomes
NaN, and because `NaN != col` is `True`, the guard flips to `True` and populates
`source_tickers` even when no backfill occurred. That violates the `PriceData`
contract (`contracts.py:270`: `source_tickers` is `None` unless a different
source ticker contributed) and can make Presentation add spurious
provenance/Ticker columns (`excel.py:1169`).

Fix: **tighten the guard to ignore nulls** —

```python
has_backfill = any(
    ((st[col] != col) & st[col].notna()).any() for col in st.columns
)
```

This also repairs a pre-existing latent version of the same bug (leading foreign
NaN already produces spurious `True` today for unequal-start models). Add an
unequal-end / no-backfill regression asserting `source_tickers is None`.

### D4 — Chosen behavior: clip to the real data end and flag it — but only the whole-universe-dark case moves `effective_end`/`*`

**Scope corrected after review.** `_clip_dead_periods` treats a period as alive
when **any** traded (weights-column) ticker is available (`simulation.py:357-367`:
`period_avail = availability…any(axis=1)`, `dead = ~period_avail | weights all-NaN`).
`DECISIONS.md:612` explicitly rejects availability-clipping for a *single* early-
or late-ending ticker in an otherwise-covered model — that is deliberate, so the
summary is not decorated in that case.

So the downstream consequences split by universe shape:

- **Always (any stale universe ticker, single- or multi-asset):** with the
  trailing rows left NaN, the availability mask marks the ticker unavailable in
  the dead tail (`prices.notna()`), and `_check_coverage` emits a **trailing
  `CoverageGap`** -> warning log + per-run workbook cell highlight. This is the
  universal correctness win: the incompleteness is now *visible*.
- **Only when the entire traded universe goes dark together** (the single-asset
  CASHX repro, or a multi-asset model where all traded tickers end together):
  `_clip_dead_periods` clips the trailing dead run, `effective_end` becomes the
  last live trading period, the `end_shortfall` flag is set, and the summary date
  gets its `*` (`simulation.py:178-187`). In the CASHX case that is the April
  month-end period.

A single stale ticker among still-live traded tickers therefore gets its
`CoverageGap` and its unavailable-tail in the mask, but does **not** shorten
`effective_end` or decorate the summary. That is the existing effective-window
contract, not a regression, and the spec's acceptance criteria are written to
match (see Tests). No new "louder" escalation is added; a stale trailing source
stays non-fatal (never a `DataCoverageError`).

### D5 — The general ffill still refills trailing NaNs for return math; only the dark-universe clip discards them

The general `prices.ffill()` (L158) runs after the mask and coverage check and
still forward-fills the trailing NaNs so `pct_change` has values. That is
intentional and consistent with the single-truncation design (dead-period
clipping is Simulation's job). Its interaction with universe shape:

- **Whole-universe-dark (e.g. single-asset CASHX):** Simulation clips using the
  separately captured **availability** mask (`simulation.py:178,187`), not the
  ffilled prices, so `effective_end` is derived from the clipped index and the
  fabricated flat periods are **gone from the effective window**.
- **Mixed live universe:** no clip occurs, and per-asset period returns are still
  computed from the generally-ffilled prices (`simulation.py:505,719`), so a
  stale ticker can still contribute flat trailing per-asset periods *if held*.
  This fix does **not** change that; it only makes the stale ticker correctly
  **unavailable** in the mask and **flagged** via `CoverageGap`. Whether/how a
  mixed-universe strategy should treat a flat trailing tail (e.g. exclude it from
  selection) is **explicitly out of scope** here — the chosen behavior is
  clip-and-flag for the dark-universe case plus flag-only for the mixed case.

---

## The change (`market_data.py`)

**1. Compute `native_observed_bounds`** in the `_build_price_matrix` ticker loop
(alongside `native_indices[ticker] = series.index`, L298):

```python
observed = series.dropna().index
if len(observed):
    native_observed_bounds[ticker] = (observed.min(), observed.max())
```

**2. `_ffill_foreign_rows`** — add the `native_observed_bounds` parameter, the
non-NaN native-span bound, and a no-observation skip:

```python
def _ffill_foreign_rows(
    frame: pd.DataFrame,
    native_indices: dict[str, pd.Index],
    native_observed_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]],
) -> None:
    """Forward-fill interior calendar-mismatch rows in place for each ticker.

    A row is *foreign* to a ticker when it is not one of the ticker's native
    rows (`native_indices`). Only foreign rows inside the ticker's non-NaN
    native span (`native_observed_bounds` — first/last non-NaN observation,
    NOT validity-trimmed; validity is enforced solely by the availability
    mask) are filled. Leading foreign rows already stay NaN (nothing precedes
    them); trailing foreign rows are left NaN so absence of data is not
    fabricated into flat periods. A ticker with no non-NaN observation fills
    nothing. (issue #106)
    """
    for ticker, native_idx in native_indices.items():
        if ticker not in frame.columns:
            continue
        bounds = native_observed_bounds.get(ticker)
        if bounds is None:
            continue  # no non-NaN observation → leave every foreign row NaN
        first_obs, last_obs = bounds
        interior = (frame.index >= first_obs) & (frame.index <= last_obs)
        foreign_mask = ~frame.index.isin(native_idx) & interior
        if foreign_mask.any():
            frame.loc[foreign_mask, ticker] = frame[ticker].ffill().loc[foreign_mask]
```

**3. Both call sites** (`market_data.py:319`, `:328`) pass
`native_observed_bounds`.

**4. Tighten the `has_backfill` guard** (`market_data.py:331`) to ignore nulls
(D3):

```python
has_backfill = any(
    ((st[col] != col) & st[col].notna()).any() for col in st.columns
)
```

**5. Correct the misleading comment** in `fetch()` (`market_data.py:150-152`):
state that only **interior** calendar-mismatch rows are filled selectively, so
remaining NaNs — including leading/trailing foreign rows — are genuine gaps,
which is why the availability mask and coverage check must run before the general
ffill.

No change to `_build_availability_mask`, `_check_coverage`, `_clip_dead_periods`,
the general ffill, the `PriceData` assembly, or `_observation_bounds`.

---

## Considerations / impact

- **No happy-path behavior change.** A universe of fresh, current daily tickers
  shares the benchmark calendar, has no trailing foreign rows, resolves exactly
  as today. The change only bites when a ticker's native data ends before the
  combined index max.
- **Interior fills unchanged.** FRED-on-holiday rows and any other interior
  calendar mismatch still fill, because they lie inside the genuine-observation
  span. This is the explicit no-regression requirement (tested via the
  availability mask, not final prices — see Tests).
- **Interior native holes unchanged.** A present-but-NaN native row is not
  foreign and is untouched by this helper before and after — handled by the
  general ffill and, if large enough, the internal-gap `DataCoverageError`.
- **Leading behavior unchanged.** Leading foreign rows were already left NaN.
- **`valid_to` does not create a fatal internal gap (review round-2 #1).**
  Because the fill bound is the non-validity-filtered `dropna` span (D2), foreign
  rows between two native observations that straddle `valid_to` are still
  **filled**, so no internal NaN run forms and `_check_coverage` cannot escalate
  it to a `DataCoverageError`. The availability mask still marks the
  out-of-validity region unavailable. A dedicated regression pins this (Tests).
- **`valid_to` / coverage-reporting asymmetry remains out of scope (review
  round-1 #2).** A native non-NaN row *after* `valid_to` stays in `prices` and is
  masked by availability, but `_check_coverage` reads `prices.dropna()`, not
  `availability`, so it may not *emit a trailing `CoverageGap`* for a
  validity-limited ticker. That is a reporting gap, not a fatal path, pre-exists
  the fix, and is orthogonal to the foreign-row fabrication; **not** addressed
  here.
- **Complexity.** The helper gains a bound + a skip; xenon must stay <= rank B.

---

## Tests

Assert on the **availability mask** (captured before the general ffill) or on the
helper directly — **not** on final `PriceData.prices`, because the general
`prices.ffill()` (L158) repairs interior *and* trailing NaNs and would mask a
broken selective fill (existing calendar-mismatch tests inspect final prices and
would pass even if interior filling stopped — `test_market_data.py:516`).

**Regression — the core stale-source case (single-asset / whole-universe-dark):**
a monthly (or otherwise stale) single-asset universe ticker ending before a daily
benchmark, run through `MarketData.fetch(model)` -> Simulation. The fixture's
last genuine observation must be a real **month-end** (so `effective_end`'s
period label is unambiguous — `simulation.py:187` yields the trading-period label,
not an arbitrary timestamp). Assert:

1. a trailing `CoverageGap` is emitted for the stale ticker,
2. availability is `False` in the fabricated tail (the stale ticker is unavailable
   past its genuine last observation),
3. `effective_end` equals the last live trading period (the real last month-end),
4. the summary date carries its shortfall `*` — assert this at the formatter /
   summary-record level (`format_effective_window` / `_build_summary_record`),
   **not** on the `SimulationResult`, which only carries `end_shortfall`, not the
   decorated string (review round-2 #5),
5. the fabricated flat periods are gone from the effective window.

Build this deterministically (a synthetic monthly series + daily benchmark), not
from the live `data/custom/PV/CASHX.xlsx`.

**No-regression — interior calendar mismatch:** a FRED-style interior foreign row
(a holiday inside a ticker's genuine span) is still filled — assert the interior
foreign cell is `True` in `PriceData.availability` (or drive `_ffill_foreign_rows`
directly and inspect the frame before the general fill). Guards against the bound
reintroducing interior NaNs.

**Trailing native NaN beyond the genuine end (the D2 counterexample):** a ticker
whose raw native index extends one period past its last non-NaN observation (the
`test_bounds_use_non_nan_native_observations` shape) with daily foreign rows in
that trailing dead period — assert those foreign rows are **unavailable** (not
fabricated), proving the bound uses `observation_bounds`, not `native_idx.max()`.

**`valid_to` mid-series does not become a fatal internal gap (review round-2 #1):**
a ticker with a native non-NaN observation *after* its `valid_to`, with daily
foreign rows in the straddling gap, run through `fetch()` -> assert **no**
`DataCoverageError` is raised, the in-gap foreign rows are filled in `prices`, and
availability is `False` across the out-of-validity tail. This pins the choice of a
non-validity-filtered fill bound (D2).

**All-NaN nonempty native series:** a ticker present in `native_indices` but with
no non-NaN observation (no `native_observed_bounds` entry) fills nothing and raises
no error (the `bounds is None` skip).

**Leading unchanged:** a ticker starting later than the combined index keeps its
leading foreign rows NaN.

**Provenance guard (D3):**
- unequal-end, no real backfill -> `source_tickers is None` (the tightened guard
  ignores the new trailing NaN);
- a real backfill chain -> `source_tickers` is populated with correct **interior**
  provenance (the splice ticker still shows through inside the genuine span).

**Mixed-universe stale ticker (documents deliberate scope, D4/D5):** a stale
ticker alongside a still-live traded ticker emits its `CoverageGap` and is
unavailable in its tail, but does **not** clip the model or decorate the summary
(`effective_end` unchanged). Locks in the "flag-only for mixed universes" scope.

**Full suite + xenon:** `python -m pytest tests/ -v` green; xenon <= rank B.

---

## Verification

```powershell
python -m pytest tests/ -v

# The repro now clips-and-flags instead of silently completing (single-asset):
tassall CASHX --set "source=PV" --excel-results
# Expect: End Date = CASHX's real last month-end (Apr 2026) with a shortfall *,
# a trailing-CoverageGap WARNING in the log, and the workbook cell highlighted;
# no fabricated May/June flat months in the effective window.

# Interior mismatch still fills, results unchanged vs main:
tassall TDM --excel-results
```

---

## Docs to update (same session)

- **`docs/layers/market-data.md`**
  - Fetch-pipeline **step 5** (lines ~100-106): the selective forward-fill
    repairs **interior** calendar-mismatch rows only, bounded by each ticker's
    genuine observation span; leading and trailing foreign rows are left NaN as
    genuine absence of data.
  - Layer decision **"Availability mask built before ffill"** (lines ~303-305):
    same correction — the selective fill is interior-only, so the mask and
    coverage check see real leading/trailing gaps.
- **`docs/DECISIONS.md`** — newest-first addendum (no Status field, narrative
  supersession per the ADR conventions) recording the positional
  interior-vs-edge rule for `_ffill_foreign_rows`, the genuine-observation bound,
  and the clip-and-flag-vs-flag-only split by universe shape. It **refines the
  inline assumption** from commit `409b59e` (there is no prior ADR to supersede);
  do not reference a nonexistent 2026-07-17 coverage-ordering entry. `Refs #106.`

---

## Hard constraints

- `shift(1)` stays in Allocation; warmup + dead-period truncation stay in
  Simulation; **indicator resampling stays in Indicator** (Simulation still
  resamples prices for return math — `simulation.py:450` — so the constraint is
  scoped to indicator resampling); Presentation computes nothing. This fix
  touches none of those boundaries — it only changes which NaNs survive into the
  mask/coverage stage.
- `validate_frequency_compatibility` call site and ordering unchanged.
- The internal-gap `DataCoverageError` threshold and leading-gap handling are
  unchanged (out of scope). The `valid_to`/coverage asymmetry (review #2) is
  unchanged (out of scope).
- No new escalation for stale trailing sources — clip-and-flag (dark universe) or
  flag-only (mixed universe) via the existing non-fatal edge-gap contract.
- `contracts.py` and layer boundaries untouched; registry keys untouched.

## Files to modify

- `src/tassall/market_data/market_data.py` — compute `native_observed_bounds`
  (non-validity-filtered `dropna` span) in the `_build_price_matrix` loop; add it
  to `_ffill_foreign_rows` and bound the fill to that span with a no-observation
  skip; pass it at both call sites; tighten the `has_backfill` null handling;
  correct the `fetch()` "remaining NaNs are real" comment. (`observation_bounds`
  for the `PriceData` contract field is unchanged.)
- `tests/market_data/…` (+ a simulation-level test for the clip/`*`) — the
  regression, interior no-regression, trailing-native-NaN, all-NaN-native,
  leading-unchanged, provenance-guard (both directions), and mixed-universe tests
  above.
- `docs/layers/market-data.md` — fetch-pipeline step 5 + availability-mask
  decision.
- `docs/DECISIONS.md` — addendum.

## Files to leave alone

- `_build_availability_mask`, `_check_coverage`, `_clip_dead_periods`, the
  general `prices.ffill()`, `_observation_bounds`, and `PriceData` assembly.
- `data/custom/PV/CASHX.xlsx` and any `configs/private/` content.
- `model_store` defaults / fail-loud behavior (#105/#108, already shipped).

---

## Open questions for review — resolved

1. **Bound source (Open Q1 / round-2 #1).** RESOLVED — use the **non-validity-
   filtered** `dropna` span (`native_observed_bounds`) for the positional bound
   and `native_indices` for foreign-row membership. The raw-index bound (v1) was
   unsound on trailing present-but-NaN rows; the validity-filtered
   `observation_bounds` (v2) opened a fatal internal-gap path when a native row
   survives past `valid_to`. See D2.
2. **`has_backfill` NaN interaction (Open Q2).** RESOLVED — not neutral; tighten
   the guard to ignore nulls, and add an unequal-end/no-backfill
   `source_tickers is None` regression. See D3.
3. **Universe-shape scope of `effective_end`/`*` (round-1 #4/#5).** RESOLVED —
   only the whole-traded-universe-dark case clips and decorates; a lone stale
   ticker in a live universe is flag-only. Core regression is the single-asset
   CASHX shape. See D4/D5.
4. **`valid_to` interactions (round-1 #2 / round-2 #1).** RESOLVED — the fatal
   internal-gap path is closed by the non-validity-filtered bound (D2, with a
   regression test); the separate coverage-*reporting* asymmetry is explicitly
   out of scope. See Considerations.
5. **Test placement / fixtures.** OPEN (non-blocking) — confirm the best existing
   market-data + simulation fixture harness to host the fetch->sim assertions vs.
   a new minimal one; use a genuine month-end last observation (round-1 #8).
