# Kickoff: Inflation Awareness (real-terms metrics + annual inflation column)

Issue: **#101**. Label: `feat`. Branch: `feat/inflation-awareness`. This PR
should close #101.

**Design stance — reference, not mode.** Inflation is added as *reference
context* beside nominal results. The model's own numbers stay nominal; we add a
small, fixed set of real-terms readouts. There is **no** global real/nominal
toggle and **no** proliferation of real variants across every metric. See
"Rejected".

> **Revision 2 — folds Codex spec-review #1 (NO-GO).** Material changes:
> (1) CPI coverage is detected from *genuine* observation bounds, never from the
> post-ffill price matrix, and is emitted as a **nonfatal** warning — the
> existing `_check_coverage` excludes reference tickers and would `raise` on a
> monthly series, so CPI is deliberately kept out of it. (2) `inflation_ticker`
> is excluded from `validate_frequency_compatibility`, which otherwise rejects
> every sub-monthly model the moment a monthly CPI ticker is fetched. (3) Real
> metrics degrade to `NaN` with a *separate full-window-valid flag* while
> `annual_inflation` remains partially populated for covered years. (4) Corrected
> named sites: `_collect_configs` (not `_gather_ticker_configs`), rf helper at
> `analytics.py:286`, annual-table caller is `write_hub_sheet` (not
> `_write_annual_section`). (5) Real pair lands on the dedicated **Metrics sheet**
> (`build_metrics_table`, `excel.py:1261`), decisively — not the hub Performance
> Summary. (6) Dataclass fields are defaulted and placed after the last required
> field; failed-run construction is unchanged. (7) Explicit non-finite handling
> at every write site (hub currency, batch, stdout). (8) Generator seeds a
> baseline row. (9) Added Parameters-sheet reference row, `sync_assets`, model-
> store doc, `custom_data_dir` fallback, and a committed-test impact inventory.

> **Revision 3 — folds Codex spec-review #2 (NO-GO).** Rev 2 resolved blockers 4
> and 6; blockers 1, 2, 3, 5 were only partial. Material changes:
> (1) **Coverage provenance** — `PriceData.availability` is built *after* the
> calendar ffill in `_build_price_matrix`, so it cannot detect a trailing CPI gap
> (post-gap daily rows are filled) and would otherwise be nearly all-`False` for a
> monthly cadence. Rev 3 adds **native observation bounds** to the `PriceData`
> contract, computed from the pre-join `native_indices` (`market_data.py:255`)
> intersected with `valid_from`/`valid_to`; Analytics masks from those, never from
> `prices` or `availability`. Plus a **narrowly-scoped missing-CPI-file catch** in
> `fetch()` (`FileNotFoundError`) → warning + all-`NaN` inflation, since the fetch
> exception otherwise escapes (`market_data.py:94`). (2) **Warmup** — the "no
> warmup change" claim was wrong: a daily/weekly model starting mid-month excludes
> the prior month-end CPI obs. Rev 3 widens the common fetch window to
> `min(warmup_start, start_date − 1 calendar month)`, and the frequency-guard
> exclusion applies only when CPI's bare symbol is not *independently* a
> traded/universe/rf/benchmark ticker. (3) **Annual column plumbing** — the annual
> table hard-codes 5 columns; Rev 3 enumerates every constant/index touched
> (`_ANNUAL_COLS`, `_ANNUAL_TABLE_COLS`, `_CHART_START_COL`, `_write_annual_section`
> col indices, CF ranges, widths) and the Metrics-sheet format maps
> (`_METRIC_PCT_METRICS`). (5) **Batch writer** — Rev 2 named the wrong function;
> the real one is `_write_batch_cell` (`excel.py:2690`). Non-finite guards +
> `_BATCH_PCT_COLS` / `_BATCH_CURR_COLS` membership specified. Exact annual
> NaN-aggregation pattern pinned.

> **Revision 4 — folds Codex spec-review #3 (NO-GO on blocker 1 only).** Rev 3
> resolved blockers 2, 3, 5 and the annual-NaN pattern. Rev 4 closes the last three
> holes in blocker 1: (a) `PriceData.observation_bounds` is a **defaulted**
> `field(default_factory=dict)` so it does not break ~20 existing `PriceData`
> constructors; production `fetch()` still populates it. (b) Bounds are derived
> from **`series.dropna().index` filtered by `valid_from`/`valid_to`** (first/last
> surviving entry; omit the ticker when none survive) — not raw `series.index`
> min/max, which can include NaN rows or synthesize an endpoint that was never an
> observation. The coverage contract is **explicitly limited to leading/trailing**,
> backed by a committed-artifact test that CPI is a complete monthly range (so
> bounds are provably sufficient — no internal-gap masking machinery). (c) The
> missing-file catch is made **role-aware**: swallow `FileNotFoundError` only when
> the inflation `(ticker, source)` key is *not* independently required by a
> traded/rf/benchmark role, else re-raise. Also: the window widening lands at
> **`fetch()`'s `window_start` assignment**, leaving `_warmup_start()` semantics
> (and its exact tests) untouched.

---

## Objective

Make a run's nominal results legible against purchasing power. The motivating
case is the low-return parking models (`CASH`, `CHECKING`, `SAVINGS`, `CD`): a
$1,000 line that "ends" at ~$1,000 nominal is worth roughly $400 in start-year
dollars 28 years later. That erosion belongs on the scoreboard.

Inflation is load-bearing for these low-return lines and for cross-era
comparisons; it is a footnote for a 10%+ momentum model (deflating every
strategy by the same CPI series does not change how they rank). That asymmetry
is why the scope is deliberately small.

---

## Scope

### In scope — three surfaces
1. **Real-terms pair** — Real End Balance and Real CAGR — on the **Run Summary**
   (console + batch workbook) and the per-run workbook's **Metrics sheet**
   (`build_metrics_table`), for both strategy and benchmark.
2. **`Inflation` column** on the Annual Returns table — calendar-year inflation
   rate next to each year's return, matching PortfolioVisualizer.
3. **CPI as an always-available series** from a baked, committed
   `custom_data/CPI.csv`, riding the risk-free *fetch/analytics path* (not the
   RISKFREE indirection token).

### Out of scope / deferred
- A global `--real` / real-nominal transform mode.
- Real variants of any metric beyond the End Balance + CAGR pair.
- Non-US / alternate deflators (`inflation_ticker` override leaves the door
  open; only US CPI ships).
- Full pre-1913 inflation history (see Coverage).
- A visible in-workbook coverage flag for CPI shortfalls (nonfatal log warning
  only for now; visible flag can follow if wanted).

---

## Design

Guiding principle: **CPI is "just another rf-like series"** on the fetch and
analytics path — always fetched, flowing through `PriceData` into Analytics,
where it deflates period returns. Analytics stays zero-I/O; Presentation stays
zero-computation. It does **not** use the RISKFREE indirection token
(`model_store.py:920`) — it is an ordinary single `TickerConfig` field.

### 1. Data file + source (baked CUSTOM CSV)

Reuse the shipped `CUSTOM` source
(`src/tassall/market_data/sources/custom_source.py`) and `custom_data/` root —
no new source plumbing.

- **`custom_data/CPI.csv`** (tracked, committed) — header `date,return`,
  monthly. `return` is the monthly CPI inflation rate. The loader cumprods
  `(1 + return)` into an `adj_close` deflator index, exactly as for `SAVINGS`.
  Coverage begins at the first available CPI month (~1913-01).
- **Series:** FRED **`CPIAUCNS`** (CPI-U, all items, *not* seasonally adjusted)
  so the calendar-year `Inflation` column matches the standard year-over-year
  figure. `CPIAUCSL` is acceptable and differs negligibly over annual spans;
  NSA is the fidelity choice. Generator-only decision; the committed CSV is the
  source of truth and is overrulable.
- **First-row recovery (Codex #6).** `CustomSource` builds its first price as
  `1 + return[0]`, and Analytics later takes `pct_change()`, so the *first CSV
  row's* return is inherently unrecoverable (identical to how rf loses its first
  period). The generator therefore **seeds a leading baseline row**
  (`date = first CPI month`, `return = 0.0`) so the deflator index anchors at
  `1.0` on the first CPI month and the first *actual* inflation change (second
  month) is fully recoverable. The single first CPI month (~1913-01) is thus
  treated as 0% inflation — immaterial: real models start decades later, and the
  `+1` warmup bar (below) guarantees any window starting after ~1913-02 recovers
  its full inflation.
- **Generator (provenance; run once, commit the CSV)** in `utilities/`, mirroring
  the SAVINGS generator:

  ```python
  import os
  import pandas as pd
  from fredapi import Fred

  f = Fred(api_key=os.environ["FRED_API_KEY"])
  cpi = f.get_series("CPIAUCNS").resample("ME").last().dropna()
  monthly_return = cpi.pct_change()
  monthly_return.iloc[0] = 0.0                       # baseline row (see above)
  (monthly_return.round(8).rename("return").rename_axis("date")
   .to_csv("custom_data/CPI.csv"))
  ```

  Refresh = re-run and re-commit (SAVINGS/PV muscle). Data vintage: FRED pull on
  the implementation date.

### 2. Config — `inflation_ticker` in `defaults.ini`

Config home is `configs/defaults.ini`, beside rf/benchmark — not `tassall.toml`.
It rides model-ticker machinery, so it lives where rf/benchmark defaults live.

- **`configs/defaults.ini`** — add `inflation_ticker: CUSTOM|CPI` beside
  `risk_free_ticker` / `benchmark_ticker`. `CUSTOM|` explicit so the default
  `source: Tiingo` never resolves a bare `CPI`.
- **`contracts.py` `Model`** — add `inflation_ticker: TickerConfig` with
  `default_factory=lambda: TickerConfig(ticker="CPI", source="CUSTOM")`,
  mirroring the concrete `risk_free_ticker` dataclass default. Update docstring.
- **`model_store.py`** — hydrate `inflation_ticker` in `_parse_core` beside the
  other single-ticker fields (near `:495`), `raw.get("inflation_ticker",
  "CUSTOM|CPI")` fallback for parity. Flows through the existing single-ticker
  `_parse_ticker` path — `SOURCE|TICKER`, bounds, `>` backfill all work for free.
- **`orchestrator.py`** — add `"inflation_ticker"` to `_TICKER_SINGLE_FIELDS`
  (`:511`) so `--set inflation_ticker=...` / sweeps resolve through
  `_parse_ticker`. CLI coercion recognises the new `TickerConfig` field
  automatically via `cli.py:197`.

### 3. Fetch — CPI always gathered, excluded from the frequency guard, window widened

- **`market_data.py` `_collect_configs`** (the `all_configs` list, `:153`/`:165`)
  — append `model.inflation_ticker` alongside `risk_free_ticker` /
  `benchmark_ticker`. Dedup by `(ticker, source)` already handles coincidence
  **when both ticker and source match** (frames are keyed by bare ticker at
  `:94`; a same-bare-name/different-source collision with `CPI` is possible but
  vanishingly unlikely — narrow, documented risk, not handled specially).
- **`orchestrator.py` `validate_frequency_compatibility`** (`:465`) — this guard
  rejects **any** sub-monthly model as soon as a monthly-native ticker appears in
  `source_frequencies` (`:472`, and the LBP-unit branch at `:487`). CPI is
  monthly, so exclude it from the `monthly_tickers` scan — **but only when CPI's
  bare symbol is not independently a traded/universe/rf/benchmark ticker** (Codex
  #2): compute the model's tradeable/reference symbol set and drop
  `model.inflation_ticker.ticker` from `monthly_tickers` *only if it is absent
  from that set*, so a genuinely monthly execution ticker that happens to share
  the symbol still trips the guard. Do not move or remove the guard itself
  (CLAUDE.md hard rule). `IndicatorLayer._resolve_source_frequency`
  (`indicators.py:154`) returns daily when any source is daily, so mixing monthly
  CPI with daily assets does not force monthly indicator behavior — no change
  there.
- **Warmup window widening (Codex #2 — Rev 2 was wrong here).** `_warmup_start`
  adds `warmup_periods + 1` bars *in the model's own frequency* (`:202`): one day
  for a daily model, one week for weekly. A daily/weekly model starting mid-month
  therefore excludes the prior month-end CPI observation, producing leading
  `NaN`s in the resampled CPI `pct_change` even when CPI genuinely covers the
  window. Fix: at **`fetch()`'s `window_start` assignment** (`market_data.py:103`,
  `window_start = self._warmup_start(model)`), widen to
  `min(self._warmup_start(model), start_date - relativedelta(months=1))` so at
  least one prior monthly CPI observation is always in the window. **Do not modify
  `_warmup_start()` itself** — its semantics are asserted exactly at
  `tests/market_data/test_market_data.py:839-861` and must stay intact (Codex #3).
  Widening only fetches a little extra warmup data: Simulation is the sole
  truncation point (`simulation.py:150`, effective-window reporting derived after
  at `:182`), and `_check_coverage` reclips to `[start_date, end_date]` internally
  (`:493`, `:524`), so neither asset coverage nor shortfall reporting is
  perturbed. Only a window starting at CPI's very first month still lacks a prior
  obs → graceful `NaN` (below).

### 4. Analytics — real metrics + annual inflation (all computation here)

Add one helper mirroring `_compute_rf_period_returns` (`analytics.py:286`), then
Fisher-deflate.

- **`_compute_inflation_period_returns(price_data, inflation_ticker,
  trading_frequency, weights_index)`** — take the CPI column from
  `price_data.prices`, `resample(trading_frequency).last()`, `pct_change(1)`,
  `reindex(weights_index, method="ffill")` — structurally like the rf helper,
  **but must not raise** (rf raises on NaN; inflation must degrade).
- **Coverage from native observation bounds, NOT `availability` (Codex #1,
  reopened).** Rev 2's fallback to `price_data.availability` is unsound:
  `availability` is built (`market_data.py:117`) *after* `_build_price_matrix`
  already forward-fills foreign-calendar rows (`:266`, `:382`). For monthly CPI
  joined to daily assets, every daily row *after* the last genuine CPI
  observation is filled, so `availability[cpi].last_valid_index()` equals the
  model end date even when CPI ended months earlier — a trailing gap is invisible.
  (Captured strictly before filling, it would instead be nearly all-`False` for
  monthly cadence.) **Use native observation provenance instead:**
  - **New `PriceData` field** (contract change — `contracts.py`):
    `observation_bounds: dict[str, tuple[pd.Timestamp, pd.Timestamp]]` =
    **`field(default_factory=dict)`** (Codex #3 — defaulted so the ~20 existing
    `PriceData` constructors in tests are not broken; production `fetch()` still
    populates it explicitly, inflation tests supply real bounds, unrelated
    fixtures keep `{}`). Per ticker, the first/last **genuine** observation date.
  - **Derivation (Codex #3 — raw `native_indices` min/max is unsound).**
    `native_indices` captures `series.index` (`market_data.py:249-255`), which can
    include rows whose `adj_close` is `NaN` (native-row NaNs are real gaps
    elsewhere in this module), and clamping min/max to `valid_from`/`valid_to`
    could synthesize an endpoint that was never an observation (e.g. a mid-month
    `valid_from` with month-end CPI). Instead derive as: start from
    `series.dropna().index`; keep `valid_from <= idx <= valid_to`; take the
    surviving index's actual first and last entries; **omit the ticker from
    `observation_bounds` entirely when none survive**. Analytics treats a missing
    bound as "unavailable."
  - Analytics reads `price_data.observation_bounds.get(inflation_ticker)` and masks
    any aligned live period whose date falls outside `[first_obs, last_obs]` to
    `NaN` (missing bound → whole series unavailable → all real metrics `NaN`).
  - **Contract scope: leading/trailing only (Codex #3).** Bounds can express a
    leading gap (window starts before first obs) and a trailing gap (window ends
    after last obs) but **cannot** detect an internal missing month between two
    valid endpoints (it would be silently ffilled at `market_data.py:126`). We
    deliberately **limit the supported coverage contract to leading/trailing** and
    guarantee no internal gaps by construction: the committed `custom_data/CPI.csv`
    is a complete monthly series, enforced by an **acceptance test that its
    `PeriodIndex("M")` equals a gap-free monthly range** from first to last month
    (see Tests). This keeps bounds provably sufficient and avoids per-period
    masking machinery for a series we own and commit. Intra-period ffill *within*
    the bounds is legitimate monthly→trading interpolation and is **not** masked.
    Analytics must **not** infer bounds from `prices` or `availability`.
- **Missing-CPI-file degradation — role-aware (Codex #1/#3).**
  `fetch()` currently lets a source fetch exception escape (`market_data.py:94`),
  so a missing `custom_data/CPI.csv` (e.g. a custom `custom_data_dir` without it)
  would abort the run before Analytics runs. Add a **narrowly-scoped catch around
  the inflation ticker's fetch only** — at minimum `FileNotFoundError` from the
  CUSTOM root — that logs a warning and yields an **absent inflation series** (no
  CPI column; ticker omitted from `observation_bounds`), so Analytics degrades
  exactly like a coverage gap. **Role collision guard (Codex #3):** configs are
  deduped by `(ticker, source)` (`:153-179`) and fetched without role provenance
  (`:94`), so if `CUSTOM|CPI` is *also* a traded/rf/benchmark ticker, that key's
  fetch is required by a real model role. Before the loop, compute the set of
  independently-required non-inflation `(ticker, source)` keys; swallow
  `FileNotFoundError` **only** when the inflation key is absent from that set —
  otherwise re-raise (a real role's missing file must still abort). Every other
  ticker's fetch exception always propagates.
- **Nonfatal warning.** When the live window is not fully covered (or CPI is
  absent), emit `logger.warning(...)` naming the shortfall. **Do not** route CPI
  through `_check_coverage` (it excludes reference tickers and `raise`s
  `DataCoverageError` on the monthly cadence, `market_data.py:452`).
- **Two independent outputs from one aligned series:**
  - `annual_inflation: dict[int, float]` — calendar-year rate from the masked
    aligned series. **A year containing any masked (`NaN`) period yields `NaN`**;
    pandas `prod()` skips NaN by default, so pin the exact pattern:

    ```python
    annual = inflation_returns.resample("YE").apply(
        lambda s: float("nan") if s.isna().any()
        else float((1.0 + s).prod() - 1.0)
    )
    ```

    keyed by `.index.year`. Boundary partial years *within* coverage compute
    normally (matches the annual-return partial-year treatment). Set on the
    top-level model `MetricsResult` only (identical across tabs).
  - `full_window_valid` flag — true only when no live period is masked. Gates the
    two real scalars.
- **Real period returns (Fisher):** where valid, `real_r = (1 + r) / (1 + infl)
  - 1`.
- **`real_cagr`** — the **existing** CAGR helper on `real_r` (period-return
  geometric annualisation, consistent with the "NOT elapsed-calendar-days"
  rule). `NaN` when `full_window_valid` is false.
- **`real_end_balance`** — `start_balance * (1 + real_r).prod()`, i.e. the end
  balance in **start-date dollars**. `NaN` when `full_window_valid` is false.
  (Endpoints are what matter: `∏(1+real_r) = ∏(1+r)/∏(1+infl) =
  nominal_growth / CPI_growth`, so a daily model's step-function inflation still
  yields the correct real endpoints and CAGR.)
- **Shared helper reuse:** `real_cagr` / `real_end_balance` are computed in the
  same `_compute_metrics()` path used for model and benchmark, so the benchmark
  gets them free (Metrics sheet needs both columns). Universe/asset results may
  carry them too (harmless). `annual_inflation` is top-level only.

**`contracts.py` `MetricsResult`** — add three fields **after the last required
field** (`information_ratio`, `:752`), in the defaulted block (Codex #4):

```python
real_cagr: float = float("nan")            # inflation-adjusted CAGR (start-date dollars)
real_end_balance: float = float("nan")     # end balance in start-date dollars
annual_inflation: dict[int, float] | None = None  # calendar-year CPI inflation rate
```

Document the `NaN`/`None` = "inflation unavailable for this window" convention.

### 5. Presentation — three display points (zero computation)

- **Annual Returns `Inflation` column (Codex #3 — enumerate every hard-coded
  constant; adding it to the builder DataFrame alone will NOT render it).**
  Position: immediately **after `Year`** to match PV ("Inflation column next to
  the Year column"). The following all change together in `excel.py`:
  - `build_annual_hub_table` (`:691`) — gains an `annual_inflation` parameter and
    emits an `Inflation` column (reindexed to the table's year index; missing
    years `NaN`/blank).
  - `_ANNUAL_COLS` (`:166`) → `["Year", "Inflation", "Return", "Cumulative
    Return", "Compound Return", "Balance"]`.
  - `_ANNUAL_TABLE_COLS` (`:126`) `5 → 6`; `_CHART_START_COL` (`:130`, `=
    _ANNUAL_TABLE_COLS + 2`) `7 → 8` (charts shift one column right).
  - `_write_annual_section` (`:1648`) — Year col 0; **Inflation col 1 (percent,
    blank on NaN)**; Return col 2, Cumulative col 3, Compound col 4 (percent);
    **Balance moves col 4 → col 5** (currency). Sign-CF range moves from cols
    `(1, 2, 3)` to `(2, 3, 4)`; Inflation (col 1) gets the plain percent style,
    no sign CF.
  - `_add_table` picks up the widened `_ANNUAL_COLS` automatically; verify
    `_set_hub_column_widths` covers the new column and the shifted Balance.
  - Thread the top-level `annual_inflation` dict through the **actual caller
    `write_hub_sheet` (`:2106`)** — *not* `_write_annual_section` directly, and
    *not* `tab_metrics` (per-tab; wrong for off/def `:368` and asset `:2170`).
    Add the parameter to `write_hub_sheet`; the renderer passes
    `metrics.annual_inflation` to **every** hub/asset sheet call.
- **Real pair on the Metrics sheet (`build_metrics_table`, `:1261`).** Add:
  - `"Real End Balance"` immediately after `"End Balance"`.
  - `"Real CAGR (inflation-adjusted)"` immediately after
    `"Annualized Return (CAGR)"`.
  Both use the existing `_bm()` helper for the Benchmark column. **Register their
  formatting (Codex #3):** add `"Real End Balance"` to `_METRIC_CURRENCY_METRICS`
  (`:218`) and `"Real CAGR (inflation-adjusted)"` to `_METRIC_PCT_METRICS`
  (`:191`) — otherwise the rows default to ratio formatting. This is the
  dedicated Metrics sheet; the hub Performance Summary is intentionally left
  unchanged (single, unambiguous workbook home).
- **Parameters sheet** — add an `"Inflation Ticker"` row to the
  "Reference Tickers" section (`:865`) beside Benchmark / Risk-Free.
- **Run Summary / batch summary.** **Append** `Real End Balance`, `Real CAGR`
  after the current last metric column (column-order stability, per the UI/UPI
  precedent): `_SUMMARY_HEADER`, `_print_summary_block` (`orchestrator.py:902`),
  and `write_batch_summary` (`_BATCH_SUMMARY_COLS`, `:234`). Populate in
  `_build_summary_record`. **Register batch formatting (Codex #5):** add
  `Real End Balance` to `_BATCH_CURR_COLS` (`:259`) and `Real CAGR` to
  `_BATCH_PCT_COLS` (`:256`). Batch color scales: both higher-is-better (mirror
  Final Balance / CAGR).

**`RunSummaryRecord`** — add `real_end_balance` and `real_cagr` as **defaulted
`NaN` floats** (after `upi`, within the defaulted block) so `_build_failure_record`
(`orchestrator.py:524`) needs **no change** (Codex #4). The failed-run console
branch (`:896`) already omits numeric columns.

**Non-finite rendering (Codex #5 — Rev 2 named the wrong batch writer).** `NaN`
real values must render blank/`n/a`, not literal `nan`. `_write_summary_cell`
(`excel.py:1546`) writes the *hub Performance Summary*, which no longer carries
the real fields — the real cells are written by different functions. Add explicit
`math.isfinite` guards at:
- **`_write_metric_cell`** — the Metrics-sheet cell writer (blank or `n/a` for
  non-finite real rows in the currency/percent branches),
- **`_write_batch_cell`** (`excel.py:2690`) — the *actual* batch writer; its
  currency branch (`:2708`) and percent branch call `write_number`/`_write_pct`
  without a finiteness check (only `is None` is guarded at `:2700`). Extend to
  non-finite,
- console `_print_summary_block` (`orchestrator.py:902`) — a small formatter that
  prints `n/a` for non-finite instead of `{x:.4f}`.

### 6. Coverage (deep history)

CPI coverage starts ~1913. A window starting earlier (or ending after the CSV's
last month) keeps **all nominal results**; `real_cagr` / `real_end_balance`
become `NaN` (via `full_window_valid`), `annual_inflation` covers only the
genuinely-covered years, and a nonfatal `logger.warning` names the shortfall. No
raise, no partial-window real scalar (a partial real figure would mislead). Full
pre-1913 history is a non-goal.

If a configured `custom_data_dir` (`config.py:146`) lacks `CPI.csv`, the fetch of
`CUSTOM|CPI` fails to find data — this must resolve to the **same graceful path**
(real metrics `NaN` + warning), never a fatal per-run error. The shipped default
`custom_data/CPI.csv` makes this a non-issue for standard runs.

---

## Files

### Create
- `custom_data/CPI.csv` — monthly CPI inflation returns, baseline-seeded
  (committed).
- `utilities/<cpi-generator>.py` — one-time generator (provenance).
- Test module(s) per Tests.

### Modify
- `src/tassall/contracts.py` — `Model.inflation_ticker`; three `MetricsResult`
  fields; two `RunSummaryRecord` fields; **new defaulted
  `PriceData.observation_bounds = field(default_factory=dict)`**; docstrings.
- `src/tassall/model_store/model_store.py` — hydrate `inflation_ticker`.
- `src/tassall/orchestrator.py` — `_TICKER_SINGLE_FIELDS`; exclude
  `inflation_ticker` in `validate_frequency_compatibility` (only when its symbol
  isn't independently traded/reference); populate real fields in
  `_build_summary_record`; `_SUMMARY_HEADER` + `_print_summary_block` (append +
  non-finite formatter).
- `src/tassall/market_data/market_data.py` — `_collect_configs` includes
  `inflation_ticker`; **`_build_price_matrix` computes and returns
  `observation_bounds`** from `series.dropna().index` filtered by
  `valid_from`/`valid_to` (omit ticker if none survive); `fetch()` attaches it,
  adds the **role-aware `FileNotFoundError` catch** around the inflation fetch
  (swallow only when the inflation key isn't independently required), and **widens
  the common fetch window** at the `window_start` assignment (`:103`) to
  `min(_warmup_start, start_date − 1 month)` — **`_warmup_start()` unchanged**.
- `src/tassall/analytics/analytics.py` — `_compute_inflation_period_returns`
  (nonfatal; masks from `price_data.observation_bounds`, not `prices`/
  `availability`); real metrics + `annual_inflation` (exact NaN-safe pattern) +
  `full_window_valid` gating in `_compute_metrics` / `compute`.
- `src/tassall/presentation/excel.py` — annual `Inflation` column at col 1
  (`build_annual_hub_table`, `_ANNUAL_COLS`, `_ANNUAL_TABLE_COLS`,
  `_CHART_START_COL`, `_write_annual_section` index shifts + CF range,
  `_set_hub_column_widths`, `write_hub_sheet` threading); Metrics-sheet real rows
  (`build_metrics_table`) + `_METRIC_CURRENCY_METRICS` / `_METRIC_PCT_METRICS`
  registration; Parameters "Inflation Ticker" row (`:865`); batch columns
  (`_BATCH_SUMMARY_COLS`, `_BATCH_CURR_COLS`, `_BATCH_PCT_COLS`) + color scales;
  non-finite guards in `_write_metric_cell` and `_write_batch_cell` (`:2690`).
- `configs/defaults.ini` — `inflation_ticker: CUSTOM|CPI`.
- `utilities/sync_assets.py` — add `inflation_ticker` to the ticker-field
  inventory (`:12`); treat CPI like the other reference tickers so it is not
  scraped as a tradeable asset (mirror rf/benchmark handling).
- Docs: `docs/layers/analytics.md`, `docs/layers/presentation.md`,
  `docs/layers/market-data.md`, `docs/layers/model-store.md` (core-field list
  `:118`), `docs/DECISIONS.md` addendum, `docs/USAGE.md`.

### Leave unchanged
- `CustomSource` / `custom_data_dir` plumbing (already shipped).
- Simulation and the unified-frame assembly — CPI is **not** a frame column;
  Presentation gets only precomputed `annual_inflation` + the real scalars.
  (Keeps nominal analytics goldens unchanged.)
- The RISKFREE indirection registry (`model_store.py:920`) — not used here.
- Hub Performance Summary table (real pair goes on the Metrics sheet only).

---

## Tests / Acceptance

- **Data:** `custom_data/CPI.csv` loads with no network, cumprods to a rising
  deflator; monthly cadence → `frequency_for == "ME"`; first row is the `0.0`
  baseline.
- **Config / hydration:** a model inherits `inflation_ticker: CUSTOM|CPI`;
  `--set inflation_ticker=CUSTOM|CPI` resolves via `_parse_ticker`; `Model`
  dataclass default is `TickerConfig("CPI", "CUSTOM")`.
- **Fetch + frequency guard:** `_collect_configs` includes the inflation ticker;
  CPI in `PriceData.prices`; **a daily/weekly model with a monthly CPI ticker
  does NOT raise `FrequencyCompatibilityError`** (regression-critical), while a
  genuinely monthly *universe* ticker still does; and a monthly *execution*
  ticker sharing the `CPI` symbol still trips the guard (the exclusion is
  symbol-set-aware).
- **Window widening (Codex #2):** a **daily and a weekly model starting
  mid-month** with full CPI coverage produce **no leading `NaN`** in the aligned
  inflation series and a finite `real_cagr` (regression that would have failed
  before the widening).
- **Observation bounds (Codex #1/#3):** `PriceData.observation_bounds[cpi]`
  equals the CPI series' genuine first/last **non-NaN** dates (derived from
  `series.dropna().index` filtered by valid dates); a series with a trailing
  `NaN` row does not extend the bound; a ticker with no surviving observations is
  **omitted** from the dict. **A CPI series that ends before the daily asset data
  still reports the true trailing bound despite calendar ffill** (the core Rev 2
  defect) → `full_window_valid == False`, real metrics `NaN`. Default-constructed
  `PriceData` has `observation_bounds == {}`.
- **Committed CPI is a complete monthly series (Codex #3 — makes bounds
  sufficient):** loading `custom_data/CPI.csv` and taking its month `PeriodIndex`
  yields a **gap-free monthly range** from first to last month (guards the
  no-internal-gap invariant the leading/trailing contract depends on).
- **Missing-file role collision (Codex #3):** when `CUSTOM|CPI` is *only* the
  inflation ticker, a missing file degrades gracefully; when the *same*
  `(ticker, source)` is *also* a traded/rf/benchmark role, the missing file
  **still aborts** the run (the catch is role-aware, not blanket).
- **Analytics — real metrics:** on a fixture with known CPI, `real_cagr` matches
  Fisher-deflated period returns and `real_end_balance == start_balance *
  (1 + real_r).prod()`; benchmark `MetricsResult` also carries them. Add a golden
  if a PV real figure is available.
- **Analytics — annual inflation + mixed-year NaN (Codex):**
  `annual_inflation[year]` equals the calendar-year compounded CPI return for a
  known fixture; a year with **11 valid monthly returns + 1 masked → `NaN`**; a
  partial boundary year whose included periods are all covered → a finite
  compounded value.
- **Coverage degradation (no raise):** a window before CPI coverage → nominal
  metrics intact, `real_cagr` / `real_end_balance` `NaN`, a warning logged, no
  exception; `annual_inflation` omits/`NaN`s uncovered years (no silent
  under-compounding). **A missing `CPI.csv` under a custom `custom_data_dir`
  degrades the same way** (the `FileNotFoundError` catch fires; the run
  completes with `NaN` real metrics), while a non-inflation ticker's
  `FileNotFoundError` still aborts the run.
- **Presentation:** Annual Returns gains a populated `Inflation` column on every
  hub/asset tab; Metrics sheet shows `Real End Balance` after `End Balance` and
  `Real CAGR` after CAGR (strategy + benchmark); Run Summary / batch gain two
  appended columns; `NaN` renders blank/`n/a` in hub currency, batch, and stdout;
  Parameters sheet shows the Inflation Ticker row; openpyxl round-trip.
- **Nominal goldens unchanged** (CPI stays out of Simulation).
- Full suite green: `python -m pytest`.

## Committed-test impact (flag; update, do not silently rewrite goldens)

Necessarily change (fetch set / headers / columns):
- `tests/conftest.py:66`, `tests/market_data/test_market_data.py:41` & `:125` —
  central fetch fixture/map and exact fetched-ticker set (CPI now fetched).
- `tests/test_integration.py:124`, `tests/test_orchestrator.py:1355` — registries
  must include `CUSTOM`; one-fetch expectations shift.
- `tests/test_orchestrator.py:934` & `:997` — exact console output +
  `RunSummaryRecord` fixtures (two appended columns).
- `tests/presentation/test_excel.py:535` — direct `build_annual_hub_table`
  callers (new parameter / Inflation column); `:1687` & `:1799` — batch columns
  and conditional-format maps.
- `tests/analytics/test_analytics.py:1333` — direct `_compute_metrics` callers
  (new fields; provide/allow CPI or accept `NaN` real fields).

Should NOT change: `TestPVVerification` nominal golden constants (CPI out of
Simulation).

---

## DECISIONS.md addendum (draft)

`## [YYYY-MM-DD] Inflation awareness — reference, not mode`

Record: reference context (real End Balance + real CAGR pair, annual `Inflation`
column) rather than a global transform, and why (ranking-invariant; value
concentrated in low-return lines / cross-era; PV confines real to one chart).
CPI baked to `custom_data/CPI.csv` via `CUSTOM` not live FRED, and why (needed on
every run; a live fetch would make network + `FRED_API_KEY` mandatory to run any
model; freshness irrelevant to historical backtests). Config home
`defaults.ini` `inflation_ticker` beside rf/benchmark. Real metrics via
Fisher-deflated period returns reusing the existing CAGR helper. CPI kept out of
`_check_coverage` and `validate_frequency_compatibility` (reference series, not
tradeable/frequency-binding); coverage detected from **native observation
bounds** (new `PriceData.observation_bounds`, from pre-join `native_indices`),
not the post-ffill matrix or `availability`, and degraded nonfatally
(`full_window_valid` gates real scalars; partial `annual_inflation` retained;
missing `CPI.csv` caught narrowly). Fetch window widened by one month so
mid-month daily/weekly starts keep a prior CPI observation. `CPIAUCNS` (NSA) for
annual-column fidelity.

---

## Verification (Windows / PowerShell)

```powershell
.venv\Scripts\Activate.ps1
python -m pytest tests/ -x -q
tassall CASH --excel-results        # real end balance << nominal; the $1000 -> ~$400 story
tassall CHECKING --excel-results
tassall TDM ADM                     # Run Summary shows Real End Balance / Real CAGR
tassall TDM --excel-results         # Annual Returns has Inflation column; Metrics sheet real rows
tassall TDM --set start_date=1900-01-01 --excel-results  # real metrics NaN + warning, nominal intact
```

---

## Rejected / not done

- **Global `--real` mode** — high cost, ranking-invariant payoff; PV confines
  real to one chart.
- **Live FRED CPI per run** — would force network + `FRED_API_KEY` on every run
  of every model.
- **CPI as a unified-frame column** — would touch Simulation for a deflator, not
  a portfolio value; precomputed `annual_inflation` + real scalars keep the blast
  radius in Analytics/Presentation.
- **Routing CPI through `_check_coverage`** — excludes reference tickers by
  design and `raise`s on monthly cadence; replaced by a nonfatal genuine-bounds
  check.

---

## Definition of Done

- [ ] `custom_data/CPI.csv` generated (`CPIAUCNS`, baseline-seeded) and
      **committed**; generator in `utilities/`.
- [ ] `Model.inflation_ticker` (default `CUSTOM|CPI`); `defaults.ini`;
      hydration + `--set`/sweep resolution.
- [ ] `_collect_configs` fetches CPI; `inflation_ticker` excluded from
      `validate_frequency_compatibility` (symbol-set-aware); sub-monthly models no
      longer raise; fetch window widened at `fetch()`'s `window_start` to
      `min(warmup, start − 1 month)` with `_warmup_start()` (and its tests)
      unchanged.
- [ ] `PriceData.observation_bounds` added as a **defaulted** field, populated
      from `series.dropna().index` ∩ valid dates (ticker omitted if none survive);
      committed CPI proven gap-free monthly by test; `fetch()` has the
      **role-aware** inflation `FileNotFoundError` catch (a shared real role still
      aborts; other tickers propagate).
- [ ] Analytics: `_compute_inflation_period_returns` (nonfatal; masks from
      `observation_bounds`, never `prices`/`availability`); `real_cagr`,
      `real_end_balance` (gated by `full_window_valid`), `annual_inflation`
      (partial, exact NaN-safe pattern) on `MetricsResult`; model + benchmark
      real fields.
- [ ] Presentation: annual `Inflation` column at col 1 with **all shifted
      constants/indices** (`_ANNUAL_COLS`, `_ANNUAL_TABLE_COLS`,
      `_CHART_START_COL`, `_write_annual_section`, widths) threaded via
      `write_hub_sheet` to all hub/asset tabs; Metrics-sheet real rows +
      `_METRIC_*` format registration; Run Summary + batch columns
      (`_BATCH_*`) + color scales; Parameters "Inflation Ticker" row; non-finite
      → blank/`n/a` in `_write_metric_cell`, `_write_batch_cell`, stdout.
- [ ] `RunSummaryRecord` real fields defaulted; failed-run construction
      unchanged.
- [ ] Coverage < ~1913 or missing `CPI.csv`: nominal intact, real `NaN`, warning,
      no raise.
- [ ] `utilities/sync_assets.py` inventory updated (CPI not scraped as an asset).
- [ ] Layer docs (analytics, presentation, market-data, model-store), DECISIONS
      addendum, USAGE updated same session.
- [ ] Committed-test fixtures/goldens updated per the impact list; nominal
      `TestPVVerification` constants unchanged.
- [ ] Full suite green: `python -m pytest`.
```
