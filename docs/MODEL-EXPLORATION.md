# Model Exploration Guide

How to search a model's parameter space by hand without the search exploding,
and how to record the trail so it is reproducible. This is the workflow behind
the `-P1A` / `-P1B` / ... / `-Best` sections you see in `configs/tdm.ini` and
`configs/adm.ini`.

This doc is about **method**. For what each field means and its valid values,
see `docs/MODEL-CONFIG.md`. For the CLI mechanics (`--set`, `--sweep`, `EV`,
brace sets), see `docs/USAGE.md`. The manual carry-forward described here is the
process that issue #147 (greedy pass runner) will eventually automate.

---

## 1. Greedy coordinate descent, not grid search

A full grid over every axis is combinatorially hopeless. For a model with four
lookback periods:

- `lbp_lengths=EV([1-12] [1-12] [1-12] [1-12])` = strictly-increasing 4-tuples
  from 1-12 = C(12,4) = **495** runs.
- `lbp_weights=EV(5)` on 4 slots = compositions of 100 in steps of 5 = **1,771**
  runs.
- Together: 495 x 1,771 = **~877,000** runs. Do not do this.

Instead, optimize **one axis at a time**, carry the winner forward as the
baseline for the next axis, and repeat the whole sequence in passes until a pass
reproduces the prior best (convergence). Greedy cost is additive, not
multiplicative: 3 + 3 + 2 + 495 + 1,771 = **~2,270 per pass**.

This is exploration, not a statistical-significance exercise. Large in-sample
sweeps on one path are the point. There is no overfit gate and there should not
be one.

---

## 2. Structuring the exploration in the INI

The pass structure is pure INI convention (the loader reads only param lines; it
ignores `;` comments and blank fields).

- `[DEFAULT]` holds the base params, the starting guess for the model.
- `[MODELNAME]` is the bare base, inheriting DEFAULT with no delta.
- `[MODELNAME-P1A-...]`, `-P1B-...`, ... are Pass 1 steps. Each step sets its
  **live params to the best carried forward so far**, records the `tassall`
  command that produced its result in a `;` comment, and pastes the result
  block below it. `-P2A` .. `-P2x` are Pass 2, and so on until settled.
- `[MODELNAME-Best]` pins the final winner, its result row fixed to your set
  dates rather than re-swept.

`status: excluded` flags the row in the batch summary without skipping the run.
`status: benchmark` marks a comparison row. Both are the only tool-recognized
statuses; a "winner" is expressed by carrying params forward, not by a status.

Field-value rules for `description:` and `notes:`: **no semicolons** (`;` is the
comment character), **no apostrophes** (they trip editor highlighting), and no
em-dashes. Use periods and commas.

---

## 3. The step sequence: cheap to expensive

Lock the cheap axes before spending anything on the expensive ones, and decide
weighting early because PERF vs RANK changes how the periods combine into a
score, so the best lengths and weights differ under each.

| Order | Step | Sweep | Cost (4 lookbacks) |
|-------|------|-------|--------------------|
| A | Possession | `possession_tickers={,CANARY_A,CANARY_B}` | 3 |
| B | Defensive | `defensive_tickers=EV(DEF_A DEF_B)` | 3 |
| C | Weighting | `lbp_weighting={PERF,RANK}` | 2 |
| D | Lengths | `lbp_lengths=EV([...] ...)` at fixed EQ weights | 495 (or ~15 coarse) |
| E | Weights | `lbp_weights={symbols}` then `EV(5)` | 13 then 1,771 |

Steps A-C are eight runs total and set the baseline for the expensive steps.

Weighting (step C) is a real sweep axis as of #145. Sweep it; do not run PERF
and RANK by hand.

---

## 4. Taming the two expensive axes

### Decouple lengths from weights

Never sweep lengths and weights together (that is the 877,000-run trap). Search
lengths at a **fixed neutral weight** (EQ), pick the best length-tuple, then fix
those lengths and search weights. Pass 2 cleans up the approximation that
best-lengths-at-EQ is not exactly best-lengths-at-optimal-weights.

### Coarse-to-fine on lengths

The length glob supports a stride: `[lo-hi:step]`. Go coarse first:

```
--sweep "lbp_lengths=EV([1-12:2] [1-12:2] [1-12:2] [1-12:2])"
```

That is lengths from {1,3,5,7,9,11} = C(6,4) = 15 runs to find the winning
neighborhood. Then re-sweep full ranges only around the winning values. Turns
the length step from 495 into ~15 plus a small refine. Repeat the glob once per
lookback period (four groups here for four periods).

### Weights: symbols first, then EV(5)

Sweep the weight symbols to find the **shape** cheaply, then `EV(5)` to refine
the magnitudes:

```
--sweep "lbp_weights={EQ,BC,UC,EX,-EX,FL,-FL,KW,-KW,LL,-LL,LS,-LS}"
--sweep "lbp_weights=EV(5)"
```

### Number of lookback periods (arity): a parsimony check, not a search axis

Arity is not a `--sweep` axis (different counts need different lengths / units /
weights), and `EV(5)` will not collapse it because EV weights exclude zero
(#117), so `[0,0,50,50]` never appears. Do the full greedy search once at your
chosen arity, then at the end compare `-Best` against the best 1/2/3-length
subsets of the winning tuple. If a lower-arity version scores close to the best,
prefer it. Fewer knobs is less to overfit and less to maintain.

### Keep the cache warm

All variants share the same ticker universe, so prices fetch once and every run
reuses the cache. Do **not** pass `--no-cache`, or you will refetch thousands of
times.

---

## 5. Selecting the winner

Do not rank by Final Balance (just CAGR amplified by compounding, so dollar gaps
are endpoint noise), and do not rank by any single risk metric (UPI alone quietly
picks the tamest low-drawdown config). Both share the same failure: the single
top row of a big in-sample sweep is the most overfit point, and any metric that
rewards it hands you a spike, not a robust model.

Use a **composite rank Score**: rank every variant on a few complementary metrics
and sum the ranks. Lowest total wins. Sort the sheet by Score **descending**, so
the winner is the **bottom** row.

Default metrics are **CAGR + Sortino + UPI**, equal weight (return,
downside-vol-adjusted, drawdown-adjusted). Excel:

```
=SUM(RANK([@CAGR],[CAGR]),RANK([@[Sortino Ratio]],[Sortino Ratio]),RANK([@UPI],[UPI]))
```

**Why it works:** to top a composite a variant must rank well on *every* axis, so
an overfit spike (e.g. rank 2 on CAGR but rank 52 on UPI) self-demotes. A cluster
of good-scoring neighbors is robust signal; a lone top row is overfit. Keep the
raw Score visible: the number shows how a row stands and why a non-top-CAGR row
won, without decoding each column.

**The tilt is deliberate.** Sortino's numerator is return, so it correlates with
CAGR: roughly two return votes plus one drawdown vote. That leans the pick toward
return, which suits a slightly-aggressive stance (it prefers ADM over TDM-Best
despite nearly double the drawdown). For more risk discipline, weight UPI up or
swap Sortino for Worst Year.

**Robust to weird assets.** Cash-like holdings blow up UPI (near-zero ulcer), but
in the composite that only earns rank 1 on one axis while poor CAGR and Sortino
ranks drag the total back to mid-pack. So a mixed universe scores without
special-casing.

**Population matters.** Compute Score *within one sweep's rows* to select. Score
across a mixed set of unrelated models (assets, portfolios, strategies) is only a
leaderboard, not a way to select across strategy types.

> **Footnote: tool state.** The batch summary currently ships the older `Best`
> column (band-then-UPI, #146): it bands eligibility to `MAX(CAGR) - 0.003` and
> marks the highest-UPI eligible row with `>>>>`. Because that anchors to the max
> CAGR, which is often the overfit spike, it was superseded by the composite Score
> above. Replacing the `Best` column with a configurable `Score` column (metric
> set, weights, per-metric direction, winner marker) is tracked in #154.

---

## 6. Recording results

Each step's `;` comment block is the lab notebook: the exact `tassall` command,
the column header, and the pasted result rows (including the selection column,
`Best` today and `Score` under #154). The step's live params equal the state
**after** that step, so running the section directly reproduces its best-of-step
config.

In `notes:`, record the finding and what carries forward, and note the metric
weights if they are not the default. In `description:`, record what the step
carries in and what it sweeps. See `configs/tdm.ini` for worked examples.

---

## 7. Starter template

Copy this and replace every UPPERCASE placeholder token. Each token is a single
double-clickable word (underscores, no brackets), so double-click selects the
whole token and you type over it. It is written for four lookback periods; add
or remove `Ln` / `M` / EV groups to match your arity. Fill each `notes:` and
paste each result block after you run the step. Carry each step's winner (the
lowest-Score row) into the next step's live params, replacing the `CARRY_...`
markers.

```ini
[DEFAULT]
strategy: XDM
link: STRATEGY_SOURCE_URL
description: MODEL_DESCRIPTION
notes:
possession_tickers:
offensive_tickers: OFFENSIVE_TICKERS
defensive_tickers: DEFENSIVE_PRIMARY
indicators: LBP
lbp_lengths: L1 L2 L3 L4
lbp_units:   M M M M
lbp_weights: EQ

[MODELNAME]

[MODELNAME-P1A-Possession]
description: Pass 1, step A. Base settings. Sweeps the possession (absolute-momentum) asset.
status: excluded
notes:
possession_tickers: CARRY_WINNER
; tassall MODELNAME-P1A-Possession --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "possession_tickers={,CANARY_A,CANARY_B}" --excel-summary
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste result rows here)

[MODELNAME-P1B-Defensive]
description: Pass 1, step B. Carries P1A best. Sweeps the defensive ticker combinations.
status: excluded
notes:
possession_tickers: CARRY_P1A_WINNER
defensive_tickers: CARRY_WINNER
; tassall MODELNAME-P1B-Defensive --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "defensive_tickers=EV(DEF_A DEF_B)" --excel-summary
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste result rows here)

[MODELNAME-P1C-LBP-Weighting]
description: Pass 1, step C. Carries P1A/P1B best. Sweeps LBP weighting PERF vs RANK.
status: excluded
notes:
possession_tickers: CARRY_P1A_WINNER
defensive_tickers: CARRY_P1B_WINNER
lbp_weighting: CARRY_WINNER
; tassall MODELNAME-P1C-LBP-Weighting --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "lbp_weighting={PERF,RANK}" --excel-summary
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste result rows here)

[MODELNAME-P1D-LBP-Lengths]
description: Pass 1, step D. Carries P1A-P1C best, weights fixed at EQ. Sweeps LBP lengths, coarse then refine.
status: excluded
notes:
possession_tickers: CARRY_P1A_WINNER
defensive_tickers: CARRY_P1B_WINNER
lbp_weighting: CARRY_P1C_WINNER
lbp_lengths: CARRY_WINNER
; coarse: tassall MODELNAME-P1D-LBP-Lengths --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "lbp_lengths=EV([1-12:2] [1-12:2] [1-12:2] [1-12:2])" --excel-summary
; refine: re-run with full ranges around the winning values, e.g. EV([2-4] [4-6] [7-9] [10-12])
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste result rows here)

[MODELNAME-P1E-LBP-Weights]
description: Pass 1, step E. Carries lengths. Sweeps weight symbols, then EV(5) to refine magnitudes.
status: excluded
notes:
possession_tickers: CARRY_P1A_WINNER
defensive_tickers: CARRY_P1B_WINNER
lbp_weighting: CARRY_P1C_WINNER
lbp_lengths: CARRY_P1D_WINNER
lbp_weights: CARRY_WINNER
; shape:  tassall MODELNAME-P1E-LBP-Weights --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "lbp_weights={EQ,BC,UC,EX,-EX,FL,-FL,KW,-KW,LL,-LL,LS,-LS}" --excel-summary
; refine: tassall MODELNAME-P1E-LBP-Weights --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "lbp_weights=EV(5)" --excel-summary
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste result rows here)

[MODELNAME-Best]
description: Best params across all passes. Result pinned to the set date range.
status: benchmark
notes:
possession_tickers: FINAL_WINNER
defensive_tickers: FINAL_WINNER
lbp_weighting: FINAL_WINNER
lbp_lengths: FINAL_WINNER
lbp_weights: FINAL_WINNER
; tassall MODELNAME-Best --set "start_date=START_DATE" --set "end_date=END_DATE" --excel-summary
; Best	Variant	Start Date	End Date	Initial Balance	Final Balance	CAGR	Max. Drawdown	Sortino Ratio	UPI
; (paste the single pinned result row here)
```

**Pass 2 and beyond:** duplicate the `P1A`-`P1E` block as `P2A`-`P2E`, change
each `description:` to "Pass 2 ... Re-sweeps ...", and start each step's live
params from the Pass 1 `-Best` baseline. Stop when a full pass reproduces the
prior best on every step. That settled state is what goes in `-Best`.

---

## See also

- `docs/MODEL-CONFIG.md` — what each field means and its valid values.
- `docs/USAGE.md` — `--set` / `--sweep` / `EV` grammar and CLI flags.
- Issue #147 — the greedy pass runner that will automate this carry-forward.
