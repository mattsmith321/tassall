# PV daily-lookback parity: resolved

**Status: resolved, verified end-to-end (2026-08-24).** Tassall's daily-unit LBP
computation matches PortfolioVisualizer exactly. The historical "~5% of months
diverge" residual was fully explained and eliminated: the custom-series files
uploaded to PV carried a contaminated date spine (non-trading rows leaked from
`PriceData.prices` via the `--excel-dump` `prices` tab). After re-uploading
spine-cleaned files, PV matched a daily-unit Tassall model 344/344 months with
balances to the cent.

Tracked in #225. Related: #223 (clean daily-LBP trading calendar), #226 (excluding
non-trading-calendar rows from `PriceData.prices` - the footgun that caused this),
and the CASHX risk-free-proxy reference finding (see the memory/issue record; its
effect is rarer than previously thought, see below).

---

## 1. The conclusions

1. **PV's daily lookback is `pct_change(N)`: the point-to-point return over N
   trading-day intervals ending at the signal date, counted on a clean NYSE
   calendar.** This is exactly Tassall's daily-unit convention. Verified against
   PV's displayed Model Signals momentum values: 45/45 values matched exactly
   across two snapshots (SPY/VEU/EEM/TLT, windows 30/60/90/120/250, signal date
   2026-08-21). The convention is unambiguous: N-1 and N+1 windows both fail to
   match.
2. **There is no measurable vendor-data difference.** Tassall/Tiingo momentum
   matched PV-native momentum at 2-decimal precision on every window tested.
3. **The historical residual was a contaminated upload spine, not PV plumbing.**
   The MJS custom series uploaded to PV had been extracted from the
   `--excel-dump` `prices` tab, i.e. the raw outer-join `PriceData.prices` frame.
   That frame carries non-trading rows injected by non-NYSE-calendar sources
   (monthly `CPIAUCSL` deflator rows on weekend month-ends and month-boundary
   weekdays; risk-free-chain rows on NYSE holidays, since `BIL`'s FRED backfill
   follows the business/bond calendar), forward-filled with plausible prices -
   210-427 such rows per ticker within each ticker's active range. PV counts N
   rows along the uploaded series' own date spine, so its windows were miscounted
   in exactly the way Tassall's were before #223.
4. **CASHX flips are even rarer than thought.** In the daily verification model,
   all 10 divergences originally attributed to the PV-CASHX-vs-Tassall-BIL gate
   difference were also spine artifacts; with clean uploads CASHX flipped zero
   months over 1998-2026. The CASHX/BIL data difference is real but its
   decision-level effect is an edge case.

## 2. Standing rules

- **Any data exported from Tassall for external use (PV uploads, spreadsheets
  handed to other tools) must use the clean trading-calendar view.** As of #226,
  the `--excel-dump` `prices` tab is already filtered and is safe to re-export
  when a clean calendar is determinable; direct `PriceData.prices` consumers
  must still filter to `PriceData.trading_calendar` themselves. A non-daily
  model with no safe calendar source falls back to the full index, so validate
  that exceptional case before export.
- **Before trusting any daily-lookback number, assert the calendar is clean:**
  `(cal.dayofweek >= 5).sum() == 0`; when the outer join injected rows, also
  expect `len(cal) < len(p.prices.index)`. Market Data now attempts the clean
  calendar for every model. Only a non-daily model with no safe definer or
  benchmark falls back to the full index; a daily-LBP model still fails fast.

## 3. Background: how the PV comparison is set up

- The user replicates a PV "Dual Momentum" model against Tassall. To get matched
  data, Tassall's own daily series are uploaded to PV as custom series named
  `MJS<ticker>` (e.g. `MJSVEU`). Uploading daily *price levels* (not returns)
  keeps PV's Model Signals panel working for the custom symbols, which is what
  exposed PV's internal daily-momentum values.
- **Prefix convention change (2026-08-25):** new uploads use the `TAS<ticker>`
  prefix (Tassall-origin) instead of `MJS*`; anything `TAS*` on PV is
  guaranteed post-#226 clean-spine data, while `MJS*` series are legacy from
  the pre-clean-calendar era. See `pv-weekly-parity.md` -> Standing rules for
  the full naming system (prefix-swap pairing, pv-source/pv-target split).
- **Monthly-unit** lookback models were already validated to the dollar against
  PV before this investigation (gate, selection, month-end anchoring, execution,
  compounding all match). Daily-unit window counting was the last unvalidated
  piece; it is now validated to the same standard.
- Verification model: `TDM-PV-DailyLBP` (offensive `SPY VEU`, defensive `BND`,
  risk-free `BIL`, source Tiingo, daily-unit LBP).

## 4. The decisive test: exact match on Model Signals

PV shows per-asset daily momentum on its Model Trades tab -> Model Signals
section. For SPY/VEU/EEM on signal date 2026-08-21, PV displayed (30/60/126/250
day): SPY 1.43/2.29/11.66/19.97, VEU 2.62/2.70/5.88/25.22, EEM
0.33/-1.36/8.21/35.16. Tassall reproduces all 12 exactly on the clean calendar
(total abs error 0.032 pts, i.e. display rounding). A second snapshot with
windows 30/60/90/120/250 and TLT added matched all further values as well.

```python
import pandas as pd
from tassall.orchestrator import Orchestrator, _apply_overrides
o = Orchestrator(); base = o.model_store.load('tdm')
m = _apply_overrides(base, {
        'offensive_tickers': ['SPY','VEU','EEM'],
        'possession_tickers': [], 'defensive_tickers': ['BND'],
        'lbp_lengths': [30], 'lbp_units': ['D'], 'lbp_weights': [100],  # forces daily gate ON
    }, o.model_store)
p = o.market_data.fetch(m); cal = p.trading_calendar
assert (cal.dayofweek >= 5).sum() == 0, "gate must be ON: no weekend days"
i = cal.get_indexer([pd.Timestamp('2026-08-21')], method='ffill')[0]
PV = {'SPY':{30:1.43,60:2.29,126:11.66,250:19.97},
      'VEU':{30:2.62,60:2.70,126:5.88,250:25.22},
      'EEM':{30:0.33,60:-1.36,126:8.21,250:35.16}}
for t in ['SPY','VEU','EEM']:
    s = p.prices[t].reindex(cal)
    for W in (30,60,126,250):
        r = (s.iloc[i]/s.iloc[i-W]-1)*100
        print(f"{t} {W:>3}d  Tassall {r:+.2f}  PV {PV[t][W]:+.2f}  diff {r-PV[t][W]:+.2f}")
```

Notes:
- PV's numbers are a snapshot as of 2026-08-21; if vendor history is later
  revised, expect a few bp of noise rather than exact zeros.
- Convention check: at 2026-08-21, SPY `pct_change(30)` = 1.43 (matches PV) while
  `pct_change(29)` = 2.21 and `pct_change(31)` = 1.86 do not. PV uses N
  intervals, not N-1 or N+1.

## 5. The pre-#226 pitfall: the contaminated-calendar trap

Before #226, if the test model's LBP units were monthly (e.g. ticker overrides
on `tdm` without forcing `lbp_units: D`), `_has_daily_lbp` was false, the #223
gate stayed off, and `trading_calendar == the full contaminated index` (~196
weekend rows plus weekday-dated injections). Counting daily `pct_change` on that
index shifted window counts: 7 of the 12 values below went wrong, manufacturing
a spurious "60-day off-by-one" and a spurious "250-day data-vendor drift". Both
misled the original investigation (section 8).

```python
m2 = _apply_overrides(base, {'offensive_tickers':['SPY','VEU','EEM'],
                             'possession_tickers':[], 'defensive_tickers':['BND']},
                      o.model_store)                      # monthly LBP
p2 = o.market_data.fetch(m2)
print("weekend days in calendar:", int((p2.trading_calendar.dayofweek>=5).sum()))
# Pre-#226: NONZERO. As of #226: zero when a clean calendar is determinable.
```

As of #226, Market Data attempts the clean calendar regardless of LBP units, so
this monthly-model shortcut no longer reproduces the contaminated spine. The
example remains here as history because it explains the investigation's false
leads.

## 6. Root-cause diagnosis of the historical residual

Before the fix, a 30-day version of the model agreed with PV's backtest in
321/343 months (1998-01 to 2026-07). Of the 22 divergences, 10 involved BND
(then attributed to CASHX) and 12 were SPY<->VEU offensive flips concentrated in
near-ties (median |SPY-VEU 30d spread| 0.26 pts on divergent months vs 2.00 pts
overall) - but two flips (2002-12 at 1.58 pts, 2012-08 at 0.95 pts) were too
large for rounding noise, pointing at date-spine misalignment.

The smoking gun came from uploading the MJS series as daily price levels, which
made PV's Model Signals computable on the uploaded data: **the MJS momentum
values matched Tassall's contaminated-calendar computation to the penny on all
13 values where the clean and contaminated calendars differ**, while the native
symbols matched the clean calendar. PV was faithfully computing on the
contaminated spine the uploads gave it.

The upload files (extracted from the `--excel-dump` `prices` tab, per-ticker,
trimmed to each ticker's active range) carried 210-427 non-trading rows each:
weekend month-ends and month-boundary weekdays from `CPIAUCSL`, plus
business-calendar rows from the risk-free backfill chain (one file literally
began on 1987-01-01, a holiday). A weekend filter alone is insufficient; the
weekday-dated injections require filtering against `trading_calendar`.

## 7. The fix and the end-to-end result

The files were filtered to `trading_calendar` (kept lines byte-identical, only
non-trading rows removed) and re-uploaded. Results:

- **Model Signals:** every MJS row matched its native twin exactly on all
  windows.
- **Backtest (`TDM-PV-DailyLBP`, 1998-01 to 2026-08):** 344/344 months hold the
  same asset; monthly returns match to <1e-9; worst balance difference over 28
  years is half a cent; final balances identical ($97,517.12).

PV is therefore a to-the-dollar validator for daily-unit models, exactly as it
already was for monthly-unit models. Cleaned upload files:
`C:\Users\matts\Documents\Tassall\clean\MJS*-Prices.csv`.

## 8. Errors made during the investigation (calibration)

The right answer arrived only after wrong turns, each stated too confidently at
the time:

1. "No trailing window from 15-90 days flips the SPY-vs-VEU pick" - from a
   sparse sample that skipped N=29 and N=31, the exact neighbors of N=30. False.
2. "PV uses N=29 (an off-by-one)" - from fitting PV's historical *picks*
   (230/234). Falsified by PV's displayed momentum *values*, which are N=30 to
   the penny. Fitting inequalities instead of values is lossy and overfits.
3. "60-day off-by-one and 250-day vendor drift" - artifacts of the section 5
   contaminated-calendar harness.
4. "The residual is PV-side return-to-price reconstruction rounding" - close but
   wrong mechanism; and the 10 "CASHX" gate flips were also spine artifacts.

The through-line: only PV's displayed momentum values held up as evidence.
Verify against values, not picks, and always assert the calendar is clean.

## 9. Key files and code

- Calendar construction: `src/tassall/market_data/market_data.py`
  (`_build_trading_calendar`, `_has_daily_lbp`, `_pricedata_key`).
- Daily LBP computation: `src/tassall/indicators/lbp.py` (`_compute_period_perf`,
  `unit == "D"` branch).
- #223 spec: `issues/223-fix-daily-lbp-trading-calendar/spec.md`.
- Debug dumps: `tassall <MODEL> --excel-dump` -> `output/*_Debug.xlsx` (tabs:
  `prices`, `prices_off_calendar`, `returns`, `ind_*`, `sig_*`, `dec_*`,
  `alloc_assets`, ...). As of #226, `prices` is the filtered trading-calendar
  view; `prices_off_calendar` preserves the raw rows omitted from it and is
  absent when empty.
