# In-flight (incomplete current month) LBP score reuses the prior complete month (#202)

**Type:** fix - the LBP score for the current, incomplete month silently duplicates the previous complete month instead of reflecting the latest available (partial) prices.
**Files:** `src/tassall/indicators/lbp.py`, `tests/indicators/test_lbp.py`, `docs/layers/indicators.md`, `docs/DECISIONS.md`
**Prerequisite:** none
**Branch:** fix/in-flight-lbp-score  (this PR closes #202)
**Status:** GO v6 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

When a run ends mid-month (the common live case: `end_date` defaults to today,
daily prices run through the last trading day), the LBP score for that
incomplete current month must reflect the **latest available (partial) prices**,
exactly the way the month-to-date return already does - not silently reuse the
prior complete month's score.

Today the in-flight score is a byte-for-byte copy of the previous complete
month. Reproduced on TDM (daily TIINGO, 12-month monthly-unit lookback, PERF),
run 2026-08-17 with prices through 08/14:

```
sim_period_returns  2026-08     model return = +3.42%          (correct partial month-to-date)
ind_offensive       2026-07-31  SPY 0.19492313780  VEU 0.27962292566
ind_offensive       2026-08-31  SPY 0.19492313780  VEU 0.27962292566   <- identical to July
```

The same row's return is a genuine partial value while its score is stale: a
within-row inconsistency. The live "what will I be in next?" read (and #112's
Current Model Signal view) depends on this score being faithful.

## Scope

**In scope**
- Fix the **terminal** (final / in-flight) bucket score in the monthly-unit
  branch of `src/tassall/indicators/lbp.py` so it reflects the latest available
  price.
- Tests: terminal-freshness (PERF and RANK), completed-history bit-identity,
  frequency guards, edge cases, and a deterministic, non-vacuous dual-execution
  metric-neutrality test.
- Doc updates: `docs/layers/indicators.md`, a `docs/DECISIONS.md` addendum, and a
  correction to the `_compute_period_perf` comment block.

**Out of scope**
- Any presentation change. The Possession tab renders the corrected data with no
  code change; the as-of / month-to-date labeling note and the three-data-types
  Model Trades surface are #112.
- The Model Trades / Current Model Signal view itself (#112).
- **Interior** buckets whose BME anchor is absent from the trading-day index
  (stale under the current code and NOT metric-neutral to fix) - that is **#203**,
  which generalizes this fix to every bucket. This spec touches only the terminal
  bucket.
- Basis-point parity with PV's Model Signals start anchor (deferred validation
  aid, see Deferred).

## Design

### Root cause (verified against the code)

`compute_lbp` (`lbp.py:150`) accumulates per-lookback performance on the daily
price index, then at `lbp.py:206` does `scores.resample(trading_frequency).last()`
to land one score per trading period. Each monthly-unit lookback is produced by
`_compute_period_perf`. The branch reached for a **daily source, monthly unit,
and any trading frequency not recognized as sub-monthly** (`lbp.py:302`, the
`else` after the `is_sub_monthly_trading` guard) does:

```python
monthly_prices = prices.resample("BME").last()      # one price per business month-end
monthly_perf   = monthly_prices.pct_change(periods=length)
return monthly_perf.reindex(prices.index, method="ffill")
```

`resample("BME").last()` labels each month's value at the last business *weekday*
of the month. BME already steps a **weekend** month-end back to the preceding
trading weekday, so weekend month-ends land on a real trading day and are not a
problem. The anchor is absent from the daily trading-day index only when:

1. the month is **incomplete** - the anchor is a *future* weekday (data through
   08/14 but the August anchor is 08/31); or
2. the BME weekday anchor is itself an **exchange holiday** (e.g. Memorial Day,
   Monday 05/31/2021, while the last May trade is Friday 05/28).

In both cases the `pct_change` value is already correct (the partial-month
reading, or the month's true close off its last available price) but
`reindex(prices.index, method="ffill")` cannot place a non-trading-day label, so
the daily row inherits the prior month's ffilled value and `resample(...).last()`
emits the prior month's number. The `BME` change (comment at `lbp.py:268-301`)
closed the weekend case, but its claim that every anchor "is guaranteed to exist
in prices.index" is inaccurate for these two cases: the holiday case for interior
buckets is #203; the incomplete-current-month case is this fix.

**The index is multi-source.** `prices.index` is the outer join across all
tickers (`market_data.py:424`), so it can contain foreign-source calendar
month-end / holiday rows that equity sources omit - verified: 102 such rows in the
TDM 1998-2026 window (FRED month-ends like 1997-05-31 Sat, 1997-08-31 Sun). A
weekend calendar month-end row sits AFTER that month's BME weekday and pandas
assigns it to the NEXT month's BME bucket. The terminal predicate must therefore
be month-aware (below), not a bare "anchor later than last date", which would fire
on such a spurious next-month bucket and corrupt a completed-month score.

### The fix: relabel the terminal bucket to the last available date

In this branch, after computing `monthly_perf`, relabel the single final entry to
the last available date so its value survives the reindex - but **only when the
terminal bucket's anchor is later than the last available price date AND belongs
to the same calendar month** as it. Both conditions are required: the later-anchor
test excludes ordinary complete months (whose BME anchor equals the last trading
day, so nothing needs relabeling and weekends do not trip it), and the
same-calendar-month test excludes spurious next-month buckets from foreign rows.
Guard the index access so empty input stays empty:

```python
monthly_prices = prices.resample("BME").last()
monthly_perf   = monthly_prices.pct_change(periods=length)
# Relabel the TERMINAL bucket to the last available date so its value survives the
# reindex, but ONLY when that bucket belongs to the same calendar month as the last
# input date. Rationale: BME already steps a weekend month-end back to the preceding
# trading weekday, so the anchor is absent from the index only when (a) the month is
# incomplete - the anchor is a FUTURE weekday in the same month (data through 08/14
# but the August anchor is 08/31), or (b) the BME weekday anchor is itself an
# exchange holiday (same month, later than the last trade). In both cases the
# pct_change value is already correct; the label just cannot be placed by
# reindex(..., ffill), so the month would inherit the prior month's score.
# BOTH conditions are required. The later-anchor test (anchor > last_date) excludes
# ordinary complete months whose BME anchor equals the last trading day (a self-
# rename no-op we must not perform) and weekend month-ends (BME already stepped back
# to the last trading weekday). The same-calendar-month test is REQUIRED because
# prices.index is the outer-joined multi-source index (market_data.py:424) and can
# contain foreign calendar month-end rows (e.g. a FRED month-end that equity omits):
# a weekend month-end row lands in the NEXT month's BME bucket, so anchor > last_date
# alone would fire on that spurious bucket and corrupt a completed month. Only the
# terminal bucket is touched; the same staleness on INTERIOR buckets is #203.
if len(prices.index) and len(monthly_perf.index):
    last_date = prices.index[-1]
    anchor = monthly_perf.index[-1]
    same_month = (anchor.year, anchor.month) == (last_date.year, last_date.month)
    if anchor > last_date and same_month:
        monthly_perf = monthly_perf.rename(index={anchor: last_date})
return monthly_perf.reindex(prices.index, method="ffill")
```

Codex may adjust the exact expression, but the behavior above (relabel only the
final entry, only when its anchor is later than and in the same calendar month as
`last_date`, guarded against empty input, nothing else touched) is the contract.

### Why this is correct and safe

- **Interior completed buckets are untouched.** The relabel only ever moves
  `monthly_perf.index[-1]`, the final bucket. Every prior row is bit-for-bit
  identical to today, including any interior bucket whose BME anchor is absent
  from the trading index (which stays stale here by design - that is #203).
- **The terminal bucket is corrected, not corrupted.** For an incomplete current
  month the terminal score becomes the fresh partial reading; for a complete
  final month whose BME weekday anchor is an exchange holiday it becomes the
  month's true close instead of the prior month's stale value. A weekend
  month-end does not trip the relabel (BME already stepped back to the preceding
  trading weekday). In every triggering case the value was already correct; the
  relabel only changes the *label* so the value is not dropped by the reindex.
- **Safe on the real multi-source index.** `prices.index` is the outer join across
  all tickers and can include foreign-source calendar month-end / holiday rows
  (verified: 102 in the TDM 1998-2026 window, injected by FRED). A weekend calendar
  month-end row lands in the NEXT month's BME bucket, so a bare `anchor > last_date`
  test would fire on that spurious bucket and corrupt a completed month. The
  **same-calendar-month** guard (together with the later-anchor test) prevents
  that - it fires only when the terminal bucket's anchor is later than `last_date`
  and shares its year and month. The relabel target
  (`last_date`) is by construction the terminal row, so it already exists in the
  index; no collision, and monotonicity is preserved for sorted-unique `PriceData`.
- **Weighting-agnostic.** The fix is upstream of `_select_scores`, accumulation,
  and row-local tie-breaking, so ordinary completed rows cannot change under PERF
  or RANK; only the terminal row's value is corrected.
- **Trading-frequency-agnostic.** The relabel operates on the daily reindex
  upstream of the `lbp.py:206` `resample(trading_frequency).last()`, so the fresh
  terminal value is picked up for whatever frequency reaches this branch (ME and
  any other non-sub-monthly alias). Supported trading frequencies remain governed
  by the documented matrix; this fix neither expands nor constrains that set.
- **Metric-neutral (the key acceptance bar).** Changing only the *terminal*
  signal cannot alter any in-range weight, model return, sleeve return, portfolio
  value, allocation statistic, or `RunSummaryRecord` field, because Allocation
  shifts signals/possession/asset/sleeve picks by one period
  (`allocation.py:101`), so the terminal decision maps to an out-of-range period
  under both `signal_close` and `next_close` (`next_close` changes return
  sampling, not that shift). The terminal score does remain visible in carried
  indicator/signal frames (that is the point of the fix) and could in principle
  move a non-metric diagnostic such as `leading_asset_shortfalls` on an
  exactly-at-warmup-boundary series; that is not a Run Summary metric.

### Frequency-matrix scope (verified)

- **Daily source, monthly unit, non-sub-monthly trading (the BME branch):** the
  affected path. Fixed here. The internal `resample("BME")` is monthly; the fix
  is correct for whatever trading frequency the caller resamples to.
- **Monthly source (ME/M/ME):** returns at `lbp.py:251` before the BME code; a
  monthly source has no incomplete-month bucket (its series ends at the last
  complete month-end). Unaffected - must stay unaffected.
- **Daily-unit (D/D/ME) and sub-monthly W paths:** the D/M/W path takes the
  `is_sub_monthly_trading` branch (`lbp.py:253`), and daily-unit lookbacks compute
  `pct_change` directly on daily prices, so the last available date already
  carries a fresh value. Unaffected - must stay unaffected.

## Implementation

Single tier - one localized change in the monthly-unit BME branch of
`_compute_period_perf` plus its comment, then tests and docs. No sequencing.

## Tests

Add to `tests/indicators/test_lbp.py`. Prefer synthetic in-memory fixtures (no
network). Use **exact** (NaN-aware) frame comparison for identity assertions, not
tolerance.

1. **Terminal freshness (positive), PERF.** Daily fixture whose final month is
   incomplete with a known partial move. Assert the terminal score reflects the
   latest available price, is **not** equal to the prior complete month's score,
   and equals the independently computed ratio of the **last available price in
   the terminal bucket** to the **last available price in the bucket `length`
   months back** (use each bucket's last available price, since a month-end anchor
   date may itself be a non-trading day).
2. **Terminal freshness, RANK.** Same fixture with `weighting="RANK"` (construct
   `LbpConfig` directly). Assert the **exact** final ranks, and include a fixture
   that forces a **terminal tie-breaker** so a wrong tie-break cannot pass.
3. **Completed-history bit-identity.** Assert every score row before the terminal
   bucket is exactly equal (NaN-aware frame equality) to the pre-fix expectation,
   under both PERF and RANK.
4a. **Complete final month, weekend month-end (no-op).** A fixture whose final
   complete month ends on a weekend, so BME steps back to the preceding trading
   weekday. Assert the relabel does **not** fire and output is exactly unchanged
   from current behavior.
4b. **Complete final month, absent BME anchor (relabel fires).** A fixture whose
   final complete month's BME weekday anchor is an exchange holiday (last data on
   the prior trading day). Assert the relabel fires and the terminal score is the
   month's true close, not the prior month's stale value.
4c. **Foreign calendar month-end row present (no spurious relabel).** A fixture in
   the real multi-source shape: a normal BME trading Friday followed by a weekend
   calendar month-end row introduced by another source (e.g. a FRED month-end),
   with the computation tickers ffilled onto that row. Cover both (i) the foreign
   row as an interior month-end and (ii) the foreign row as the **terminal** row -
   whose bucket is the spurious next-month bucket. Assert the relabel does NOT fire
   and every completed-month score is exactly unchanged. This is the guard against
   corrupting production `PriceData`.
5. **Interior absent-anchor bucket stays stale (scope fence).** A fixture with an
   interior bucket whose BME anchor is absent from the trading index (e.g. the
   May 2021 Memorial Day pattern) inside a longer series. Assert this fix does
   **not** change that interior bucket (it is #203); documents the deliberate
   scope boundary.
6. **Frequency guards.** ME-source fixture: series ends at the last complete
   month with no fabricated partial row, unchanged by the fix. D/M/W fixture:
   takes the sub-monthly branch, unchanged by the fix. Daily-unit (D/D/ME)
   fixture: last available date already fresh, unchanged by the fix.
7. **Edge cases.** Empty input returns empty (no `IndexError`); non-empty series
   with fewer than `length + 1` buckets safely retains a relabeled all-NaN tail;
   exact first-valid partial tail; index uniqueness/monotonicity preserved;
   timezone-normalized `DatetimeIndex` compares correctly.
8. **Metric-neutrality (deterministic, network-free, dual-execution, non-vacuous).**
   A pipeline test on a synthetic fixture **engineered so the corrected terminal
   score flips the terminal decision**, parameterized over `signal_close` and
   `next_close`. Assert BOTH:
   - **Non-vacuous:** the corrected vs uncorrected runs have a different terminal
     *unshifted* indicator AND a materially different terminal signal / decision /
     sleeve pick. Without this the neutrality assertion could pass vacuously
     because the score change never altered the selected signal.
   - **Neutral:** every in-range allocation is identical, and every
     `RunSummaryRecord` field, model/sleeve period return, portfolio value, and
     allocation statistic is equal, under a NaN-aware comparison.
   For `next_close`, use a **populated executable tail** and assert the terminal
   realized period was **not clipped**, so neutrality genuinely exercises the
   next-close sampling rather than passing because the tail was dropped.

Full suite must stay green (`python -m pytest tests/ -v`).

## Constraints

- Xenon complexity gate, matching CI (`.github/workflows/complexity.yml`):
  `xenon --max-absolute B --max-modules B --max-average A src/` (cyclomatic
  complexity <= 10). The added guarded conditional measures at CC 9 (Radon counts
  both boolean conjunctions), Xenon rank B, within the CC <= 10 budget.
- No em-dashes anywhere (code, comments, logs, docs) - plain hyphens.
- Layer boundary: resampling stays owned by the Indicator layer; this change does
  not move any shift/truncation responsibility.
- Run the full CI gate set locally before pushing (see `docs/AGENTS.md`).

## Docs

- `docs/layers/indicators.md` - document the terminal-bucket relabel (fresh
  partial / true-close endpoint) as part of the resampling contract, and note the
  interior absent-anchor case is tracked in #203; bump "Last synced with code".
- `docs/DECISIONS.md` - add a dated, newest-first addendum recording the decision
  (fresh terminal endpoint, metric-neutral, rejected omit/blank, interior
  absent-anchor staleness split to #203). No Status field; do not edit older
  entries.
- The `_compute_period_perf` comment block (`lbp.py:268-301`) - correct the
  inaccurate "guaranteed to exist in prices.index" claim and document the
  terminal-bucket relabel alongside the existing BME rationale.

## Files

- `src/tassall/indicators/lbp.py` - the terminal relabel in the BME branch + comment.
- `tests/indicators/test_lbp.py` - the tests above.
- `docs/layers/indicators.md` - resampling contract update.
- `docs/DECISIONS.md` - decision addendum.

## Deferred

- **#203** - interior buckets whose BME anchor is absent from the trading-day
  index (a weekday exchange holiday, or a weekend month-end whose preceding BME
  weekday is itself a holiday) are stale under the current BME handling;
  generalizing this relabel to every bucket changes historical
  scores/decisions/metrics (not metric-neutral) and requires regenerating
  `verify:` baselines. Best sequenced after this fix, reusing its relabel
  mechanism.
- PV Model Signals start-anchor parity (validate a TASSALL in-flight score to the
  basis point against a known PV figure) - a validation aid, not a correctness
  requirement of this fix.
- The as-of / month-to-date labeling note and the three-data-types Model Trades
  surface - #112.
- The Model Trades / Current Model Signal view - #112 (which this fix unblocks).
