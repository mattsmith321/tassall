# In-flight (incomplete current month) LBP score reuses the prior complete month (#202)

**Type:** fix - the LBP score for the current, incomplete month silently duplicates the previous complete month instead of reflecting the latest available (partial) prices.
**Files:** `src/tassall/indicators/lbp.py`, `tests/indicators/test_lbp.py`, `docs/layers/indicators.md`, `docs/DECISIONS.md`
**Prerequisite:** none
**Branch:** fix/in-flight-lbp-score  (this PR closes #202)
**Status:** draft v1 (pre-Codex-review)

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
- Fix the in-flight (incomplete final month) score in the D/M/ME branch of
  `src/tassall/indicators/lbp.py` so it reflects the latest available price.
- Tests: positive (in-flight score is the fresh partial value, not a duplicate),
  regression (completed-month scores and all backtest metrics unchanged),
  frequency-matrix coverage, PERF and RANK weighting, #198 non-interaction.
- Doc updates: `docs/layers/indicators.md`, a `docs/DECISIONS.md` addendum, and
  the `_compute_period_perf` comment block.

**Out of scope**
- Any presentation change. The Possession tab renders the corrected data with no
  code change; the as-of / month-to-date labeling note and the three-data-types
  Model Trades surface are #112.
- The Model Trades / Current Model Signal view itself (#112).
- Basis-point parity with PV's Model Signals start anchor (deferred validation
  aid, see Deferred).

## Design

### Root cause (verified against the code)

`compute_lbp` (`lbp.py:150`) accumulates per-lookback performance on the daily
price index, then at `lbp.py:206` does `scores.resample(trading_frequency).last()`
to land one score per month. Each monthly-unit lookback is produced by
`_compute_period_perf`. Its D/M/ME branch (daily source, monthly unit, monthly
trading; `lbp.py:302`) does:

```python
monthly_prices = prices.resample("BME").last()      # one price per business month-end
monthly_perf   = monthly_prices.pct_change(periods=length)
return monthly_perf.reindex(prices.index, method="ffill")
```

For the **incomplete current month**, `resample("BME").last()` correctly takes
the last available price (08/14) as that month's value, and `pct_change`
correctly produces the fresh partial-month return - **but it is labeled at the
business-month-end anchor (08/31), a date later than the last daily row (08/14)**.
`reindex(prices.index, method="ffill")` cannot place an 08/31-labeled value onto
a daily index that ends 08/14, so 08/14 inherits the prior month's (07/31)
ffilled value, and the caller's `resample("ME").last()` reads 08/14 and emits
July's number as the 08/31 score. The fresh partial value is silently dropped.

The `BME` choice (documented at `lbp.py:268-301`) was introduced to fix a
*different* staleness case - complete months whose calendar month-end is not a
trading day. That fix does not cover the incomplete current month, whose anchor
is a *future* date relative to the available data.

### The fix: relabel the incomplete final month to the last available date

In the D/M/ME branch only, after computing `monthly_perf`, detect an incomplete
final month (its BME anchor is strictly later than the last available price
date) and relabel that single final index entry to the last available date so
its fresh partial value survives the reindex:

```python
monthly_prices = prices.resample("BME").last()
monthly_perf   = monthly_prices.pct_change(periods=length)
# The final month is INCOMPLETE when its business-month-end anchor is later than
# the last available price date (e.g. data through 08/14 but the August anchor is
# 08/31). Its pct_change value is already a correct partial-month reading, but
# reindex(..., ffill) cannot place a future-dated label onto the daily index, so
# the fresh value would be dropped and the month would inherit the prior complete
# month's score. Relabel the final entry to the last available date so the
# partial value survives the reindex and the caller's resample("ME").last()
# selects it.
last_date = prices.index[-1]
if len(monthly_perf.index) and monthly_perf.index[-1] > last_date:
    monthly_perf = monthly_perf.rename(index={monthly_perf.index[-1]: last_date})
return monthly_perf.reindex(prices.index, method="ffill")
```

Codex may adjust the exact expression, but the behavior above (relabel only the
final incomplete entry; touch nothing else) is the contract.

### Why this is correct and safe

- **Completed months are untouched.** The relabel fires only when the final
  anchor is strictly after the last data date. A complete month whose anchor is
  a trading day (or equals the last data date) never triggers it, so every
  completed-month score is bit-for-bit identical to today.
- **No index collision.** The last available date of an incomplete month is not
  itself a business month-end, so the relabeled entry cannot collide with an
  existing `monthly_perf` index entry; the index stays monotonic.
- **Weighting-agnostic.** The fix lives upstream of `_select_scores`, so it is
  correct for both PERF and RANK (each monthly-unit component becomes fresh at
  the last available date before selection and resampling).
- **Metric-neutral (the key acceptance bar).** The in-flight score feeds only
  the *next* period's allocation via `shift(1)` (`alloc_signal_period` shows the
  August row driven by the July-31 signal). That next period is beyond
  `end_date`, and the final partial-month *return* is the held asset's price path
  independent of the score. So no realized trade, and therefore **no Run Summary
  metric, changes for any model**. This holds under both `signal_close` and
  `next_close` (#198): the in-flight signal always decides an out-of-range
  period.

### Frequency-matrix scope (verified)

- **D/M/ME (daily source, monthly unit, monthly trading):** the only affected
  path. Fixed here.
- **ME/M/ME (monthly source, e.g. PV):** returns at `lbp.py:251` before the BME
  code; a monthly source has no incomplete-month bucket (its series ends at the
  last complete month-end). Unaffected - must stay unaffected.
- **D/D/ME (daily unit) and the sub-monthly W paths:** compute `pct_change`
  directly on daily prices, so the last available date already carries a fresh
  value. Unaffected - must stay unaffected.

## Implementation

Single tier - one localized change in `_compute_period_perf`'s D/M/ME branch
plus its comment, then tests and docs. No sequencing.

## Tests

Add to `tests/indicators/test_lbp.py`. Prefer synthetic in-memory fixtures (no
network) with a known partial final month.

1. **In-flight freshness (positive), PERF.** Daily price fixture where the final
   month is incomplete and the partial move is known. Assert the final in-flight
   score reflects the latest available price and is **not** equal to the prior
   complete month's score; assert its value matches the independently computed
   `price(last_available) / price(anchor `length` months back) - 1`.
2. **In-flight freshness, RANK.** Same fixture with `weighting="RANK"` (construct
   the `LbpConfig` directly); assert the final-month ranking reflects the partial
   prices, not a duplicate of the prior month.
3. **Completed months bit-identical.** Assert every score row before the final
   incomplete month is unchanged versus the pre-fix expectation (guard against
   any perturbation of history).
4. **Complete-month-end no-op.** A fixture whose last date IS a business
   month-end: assert the relabel does not fire and output is unchanged.
5. **Frequency-matrix guards.** ME-source fixture: assert the series ends at the
   last complete month with no fabricated partial row and is unchanged by the
   fix. D/D/ME daily-unit fixture: assert the last available date already carries
   a fresh value and is unchanged by the fix.
6. **Metric-neutrality (integration).** Confirm backtest Run Summary metrics are
   identical with and without the fix for a mid-month `end_date` run - via the
   existing TDM `verify:` baseline remaining unchanged, or an equivalent
   sim-level assertion. If any metric moves, the fix is wrong.

Full suite must stay green (`python -m pytest tests/ -v`).

## Constraints

- Xenon complexity gate: `xenon --max-absolute B --max-modules A --max-average A`
  (cyclomatic complexity <= 10). `_compute_period_perf` is already comment-dense;
  keep the added branch minimal so the function stays within budget.
- No em-dashes anywhere (code, comments, logs, docs) - plain hyphens.
- Layer boundary: resampling stays owned by the Indicator layer; this change does
  not move any shift/truncation responsibility.
- Run the full CI gate set locally before pushing (see `docs/AGENTS.md`).

## Docs

- `docs/layers/indicators.md` - document the incomplete-final-month handling
  (fresh partial endpoint) as part of the resampling contract; bump "Last synced
  with code".
- `docs/DECISIONS.md` - add a dated, newest-first addendum recording the
  decision (fresh partial in-flight endpoint, metric-neutral, rejected
  omit/blank). No Status field; do not edit older entries.
- The `_compute_period_perf` comment block (`lbp.py:268-301`) - extend to cover
  the incomplete current month alongside the existing BME rationale.

## Files

- `src/tassall/indicators/lbp.py` - the relabel in the D/M/ME branch + comment.
- `tests/indicators/test_lbp.py` - the tests above.
- `docs/layers/indicators.md` - resampling contract update.
- `docs/DECISIONS.md` - decision addendum.

## Deferred

- PV Model Signals start-anchor parity (validate a TASSALL in-flight score to the
  basis point against a known PV figure) - a validation aid, not a correctness
  requirement of this fix.
- The as-of / month-to-date labeling note and the three-data-types Model Trades
  surface - #112.
- The Model Trades / Current Model Signal view - #112 (which this fix unblocks).
