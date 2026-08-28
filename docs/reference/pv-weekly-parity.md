# PV weekly-trading parity: resolved

**Status: resolved, verified end-to-end (2026-08-25).** Tassall's weekly-trading
path matches PortfolioVisualizer to the validation ceiling PV permits: 1482/1491
weeks hold the same asset, with all 9 residual weeks attributed to razor-thin
possession-gate margins where PV's hardwired CASHX cash proxy differs from
Tassall's BIL/DTB3 chain. The monthly-trading phase of the same program
validated to the cent (343/343 months, final balances identical at
$1,787,578.75). Both phases ran the same daily-mix lookback structure
(30/60 D, 6 M, 250 D, RANK-weighted) on identical uploaded price data.

Tracked in #230. The program flushed out and fixed two engine defects on the
way - #203 (stale monthly-unit score at holiday month-ends, monthly trading)
and #232 (monthly-unit window under sub-monthly trading counted raw outer-join
rows) - which closed the #223 calendar-contamination family across all three
LBP window paths. Companion record: `pv-daily-lookback.md` (#225, the daily
and monthly-unit validation this program extended).

---

## 1. The conclusions

1. **PV's weekly rebalance semantics match Tassall's.** Signal at the last
   trading day of the week, executed at that close, held Monday-Sunday. On
   identical data the offensive selection (6 assets, 4 windows, RANK
   weighting, weights 29/27/23/21) agrees byte-for-byte wherever the gate
   agrees.
2. **PV's monthly-unit lookback under weekly trading is `length * 21` clean
   trading days** - exactly Tassall's D/M/W convention ("confirmed with PV
   author, 2019"). Discrimination test across 892 PV offensive picks: a clean
   126-trading-day 6M window matches 890/892 (99.8%); a true-calendar-6-month
   window only 96.2%. The convention was never the problem; Tassall's row
   basis was (#232).
3. **The residual is the risk-free proxy, quantified.** All 9 divergent weeks
   are PV-defensive / Tassall-offensive gate flips at possession-gate margins
   of +0.02 to +0.83 rank points (median across all offensive-gate weeks:
   +2.94) - the bottom 14% of margins. 7 of 9 fall pre-2007, where Tassall's
   BIL series is the FRED/DTB3 backfill. This is a data-vintage difference at
   near-ties, not a logic difference.
4. **The ceiling is structural.** PV's `absoluteMomentumAsset` selects the
   SIGNAL asset (Tassall's `possession_tickers`), not the cash side; CASHX is
   hardwired and cannot be replaced by an uploaded series. For gate-bearing
   models under sub-monthly trading, ~99.4% weekly agreement with an
   attributed near-tie residual IS full marks. Monthly trading samples the
   gate 1/4 as often and hit zero residual flips in this model.

## 2. Standing rules

- **Verify against values and mechanisms, not picks** (carried over from
  #225). Both defects this program caught were found by reproducing stored
  scores exactly under a hypothesized wrong computation - the reproduction to
  the second decimal is the proof, agreement percentages are only the smoke.
- **A weekly gate-bearing model cannot be expected to reach 100% PV
  agreement.** Reconcile, attribute every divergent week to a bottom-quartile
  gate margin, and stop there. A divergence at a WIDE margin, or on the
  offensive selection, is a bug until proven otherwise.
- **Uploads use the `TAS*` prefix** (Tassall-origin): per-ticker price-level
  CSVs named `TAS<ticker>-Prices.csv`, extracted from the `--excel-dump`
  `prices` tab (trading-calendar-filtered as of #226). Anything `TAS*` on PV
  is guaranteed post-#226 clean-spine data. The older `MJS*` series predate
  the clean-calendar era and are legacy.
- **Paired naming, prefix-swap rule.** A parity pair shares a core name; each
  system prefixes with its counterparty: `PV-<core>` stanza in Tassall,
  `TAS-<core>` saved model in PV. Direction lives in the file
  (`pv-source.ini` = PV data into Tassall; `pv-target.ini` = Tassall data
  uploaded to PV) and in the symbols the PV model uses, never in the pairing
  prefix. The stanza's `link:` is the hard pointer that survives renames.

## 3. Background: the two phases

Verification pair: the Super Six ETF universe with daily-mix lookbacks
(`lbp_lengths: 30 60 6 250`, `lbp_units: D D M D`, RANK 29/27/23/21),
possession EEM, defensive TLT, Tiingo source, 1998-01-01 to 2026-07-31,
uploaded to PV as `TAS*` series. Model stanzas live in the lab catalog's
`pv-target.ini`; both carry passing `verify:` baselines.

**Phase 1 - monthly trading (`-MTF`).** First reconciliation: 341/343 months,
balances to the cent until 2010-06. Both divergences (2010-06, 2013-04)
reproduced exactly as #203 (the 6M window went stale at signals whose BME
anchor was a non-trading day: Memorial Day 2010-05-31, Easter/Good Friday
2013-03-29/31). Post-#203: **343/343 months, monthly balances within half a
cent, final balances identical.** Only 8 months in 1998-2026 have a
non-trading BME anchor (4 Memorial-Day Mondays, 4 Good-Friday March-ends);
the model's gate flipped at 2 of them.

**Phase 2 - weekly trading (`-WTF`).** First reconciliation: 1430/1491 weeks,
61 divergent (36 offensive-pick, 25 gate), no holiday-timing correlation, 52
shaped like one-week lags. Diagnosis: raw-row window counting in the D/M/W
branch (34/36 offensive divergences reproduced exactly by counting 126 rows
on the outer-joined index, which held 207 off-calendar rows) - filed and
fixed as #232. Post-#232: **1482/1491 weeks, every residual attributed per
conclusion 3.** Path statistics converged (Best Year 73.76% vs PV 74.21%,
Worst Year -29.34% vs -30.99%, MaxDD -58.17% vs -56.92%); final balances
differ ($419,765 vs $376,351) because the 9 gate weeks compound over 28
years - expected, attributed, and one-sided by construction.

## 4. What the program proved beyond parity

- PV is a to-the-dollar validator for monthly-trading daily-mix models
  (joining pure-monthly and pure-daily models, per `pv-daily-lookback.md`),
  and a ceiling-bounded validator for weekly gate-bearing models.
- The weekly trading machinery (signal timing, weekly buckets, terminal-week
  handling, weekly compounding) is externally validated end to end - the
  weekly capital path's engine questions are closed.
- PV supports weekly/monthly/bimonthly/quarterly rebalance with daily and
  monthly lookback units only; it cannot express weekly lookback units, so a
  future `unit: W` (#222) can never be PV-validated - its ceiling is internal
  verification plus the W-vs-D*5 comparison recorded in that issue.

## 5. Key artifacts

- Reconciliation method: expand PV's Model trades table (export) to per-week
  holdings; compare against the debug dump's `alloc_assets` (weekly labels,
  row period = held period); balances via `sim_portfolio_values` vs PV's
  Monthly Returns table. Detailed reproduction scripts in the #203 issue
  comment and the #232 issue body.
- Gate-margin attribution: `ind_possession` tab, margin = BIL score minus EEM
  score (RANK, lower is better); divergent weeks sit at the bottom 14% of
  offensive-gate margins.
- PV exports used: Model_Backtest_20260825020642.xlsx (monthly golden),
  Model_Backtest_20260825124712.xlsx (weekly golden), in
  `C:\Users\matts\Downloads`.
- Upload files: `C:\Users\matts\Documents\Tassall\clean\TAS*-Prices.csv`.
