# Model Exploration Guide

How to search a model's parameter space efficiently and record the trail so it
is reproducible. This is the workflow behind the `; ## Workflow` comment blocks
and the `-Aggressive` / `-Balanced` / `-Conservative` frontier sections you see
in `configs/adm.ini`.

This doc is about **method**. For what each field means and its valid values,
see `docs/MODEL-CONFIG.md`. For the CLI mechanics (`--set`, `--sweep`, `EV`,
brace sets), see `docs/USAGE.md`.

This is exploration, not a statistical-significance exercise. Large in-sample
sweeps on one path are the point. There is no overfit gate and there should not
be one; the discipline lives in how you *read* the results, not in refusing to
run them.

---

## 1. The method in one picture

For each lookback count (arity) you care about:

1. **Pass 1 — full factorial.** Sweep every axis at once: possession x
   defensive x weighting x all length-tuples x weight-symbols. A big grid, but
   bounded to thousands (not millions) because lengths pair with the 13 weight
   *symbols* here, not `EV(5)`.
2. **PIVOT** the results to prune parameter values that are systematically bad.
3. **FILTER** the results down to a shortlist of the best length-tuples.
4. **Pass 2 — refined factorial.** Sweep the pruned space: the surviving lengths
   with full `EV(5)` weights. Large weight spaces get an extra coarse-to-fine
   pass, `EV(10)` before `EV(5)`.
5. **FRONTIER** the results into three picks: Aggressive, Balanced, Conservative.

Then compare the frontier across arities to decide how many lookbacks the model
actually wants.

### Why factorial, not greedy

An earlier version of this guide optimized one axis at a time, carrying the
winner forward (greedy coordinate descent). It is cheaper per pass but **wrong**:
it judges each parameter in a single carried context, so it misses interactions.
On a real model it locked `lbp_weighting=PERF` early, because PERF won at the
default lengths; but co-optimized against the full grid the answer was `RANK`,
and the factorial version beat the greedy `-Best` by roughly 5pp of CAGR at half
the drawdown. **Judge every parameter against the whole grid, and always sweep
`lbp_weighting` inside the factorial rather than fixing it up front.**

---

## 2. PIVOT, FILTER, FRONTIER

All three are Excel reads on a `--excel-summary` sheet. `Score` is the composite
rank the summary already emits (section 5).

### PIVOT — prune bad parameter values

Build a pivot table to read the **main effect** of each parameter:

- Explode the `Variant` column into one column per axis (Possession, Defensive,
  Weighting, Lengths, Weights).
- Rows = a parameter's values; Values = **AVG(Score)** and **MIN(Score)**.
- A value with a bad AVG *and* a bad MIN is weak across every combination. Drop
  it from the next pass.
- **Do not** drop a value on a bad AVG alone when its MIN is strong. That value
  is mediocre on average but excellent in one specific pairing, i.e. an
  interaction. MIN is your interaction guard.

### FILTER — shortlist the best lengths

Flag any row that is top-K on the composite **or** on any single metric, then
keep the surviving lengths:

- Define `TopX = 20` (a Defined Name over the table).
- In the `Status` column:
  `=IF(OR(RANK([@Score],[Score],1)<=TopX, RANK([@CAGR],[CAGR])<=TopX, RANK([@[Sortino Ratio]],[Sortino Ratio])<=TopX, RANK([@UPI],[UPI])<=TopX), "Top X", "")`
  (Score ranks ascending because low is best; CAGR/Sortino/UPI rank descending.)
- Filter out blanks, copy the surviving `Lengths`, sort and de-dupe, and reduce
  to `lbp_lengths={list}` for Pass 2.

The union of top-K across four metrics is deliberate: it keeps a length that is
excellent on any one axis, so a good candidate is not dropped just because its
composite is middling.

### FRONTIER — pick the three corners

Same top-K flag (usually `TopX = 10`), then read the Pareto corners off the
survivors:

- **Aggressive** = highest CAGR.
- **Balanced** = lowest Score.
- **Conservative** = shallowest (least-negative) Max Drawdown.

Flag each in the `Model` column and pin it as its own section. You publish all
three and pick your spot per model; on the frontier there is no single "right"
winner, only a preference (see section 5).

---

## 3. Passes, combinatorics, and coarse-to-fine

The whole point of Pass 1 using weight *symbols* is that they are cheap (13) and
reveal the weight *shape*, while pairing lengths with `EV(5)` up front would
multiply the length count by hundreds. Prune between passes, then spend `EV(5)`
only on the survivors.

Worked sizes (3 lookbacks, from `adm.ini`):

| Pass | Sweep | Count |
|------|-------|-------|
| 1 | poss x def x weighting x `EV([1-12] [1-12] [1-12])` x 13 symbols | 2 x 3 x ... x 220 x 13 ~ 17k |
| — | PIVOT prunes options, FILTER cuts 220 lengths to ~27 | |
| 2 | pruned poss/def x 27 lengths x `EV(5)` (171) | ~9k |

Two coarse-to-fine levers keep the big axes bounded:

- **Lengths** use a stride glob: `EV([1-12:2] [1-12:2] [1-12:2])` samples
  {1,3,5,7,9,11} first to find the neighborhood, then re-sweep full ranges around
  the winners.
- **Weights**, for 4 slots, go `EV(10)` (a coarser grid) to prune lengths again
  before the final `EV(5)`. A 4-LBP search is naturally three passes:
  symbols -> `EV(10)` -> `EV(5)`.

**Keep the cache warm.** Every variant shares the ticker universe, so prices
fetch once and all runs reuse the cache. Do not pass `--no-cache`.

---

## 4. Arity: run the frontier at every lookback count

The number of lookback periods cannot be a `--sweep` axis (different counts need
different lengths / units / weights). So run the whole PIVOT/FILTER/FRONTIER
process at each arity you care about (1 through 4), and compare the frontier
picks across them. This turns "how many lookbacks?" from an agonizing separate
decision into a byproduct of the same process.

More lookbacks usually help, with diminishing returns. Let the results decide.

**The floor-weight signal, corrected.** When the best config parks a period at
the 5% `EV` floor, that is a flag to **test** dropping it, not a verdict that it
is useless. The floor means "the optimizer wanted to go lower but could not"
(EV excludes zero, #117), and 5% is not 0. On a real model a floor-weighted
period still added ~0.75pp of CAGR versus dropping to the lower arity. So when
you see a slot at the floor, compare the full-arity frontier against the
(N-1)-arity frontier head to head, and let the numbers rule. Do not eyeball the
config and assume.

---

## 5. The composite Score

Do not rank by Final Balance (just CAGR amplified by compounding, so dollar gaps
are endpoint noise), and do not rank by any single risk metric (UPI alone
quietly picks the tamest low-drawdown config). Both share the same failure: the
single top row of a big in-sample sweep is the most overfit point, and any metric
that rewards it hands you a spike, not a robust model.

The `--excel-summary` sheet emits a **composite rank `Score`**: for each variant,
rank it on CAGR, Sortino, and UPI, and sum the ranks. Lowest total wins, so rows
sort with the winner at the **bottom**.

**Why it works:** to top a composite a variant must rank well on *every* axis, so
an overfit spike (rank 2 on CAGR but rank 52 on UPI) self-demotes. A cluster of
good-scoring neighbors is robust signal; a lone top row is overfit. The raw Score
stays visible so you can see how a row stands and why a non-top-CAGR row won.

**The tilt is deliberate.** Sortino's numerator is return, so it correlates with
CAGR: roughly two return votes plus one drawdown vote (UPI). That leans the pick
toward return, which suits a slightly-aggressive stance. For more risk discipline,
weight UPI up or bring Max Drawdown in (as its own rank, or folded into a MAR
ratio), but a single drawdown metric is usually enough — stacking several
double-counts drawdown and quietly swings the whole pick to the risk rail.

**The last inch is yours.** On the frontier the top handful are near-equivalent,
and no weighting picks your spot for you — that is a value judgment, not a
computation. The Score's job is to shortlist and to feed FRONTIER's Balanced
corner; the final choice among Aggressive / Balanced / Conservative is a manual
Pareto call, and worth a one-line rationale in `notes:`.

> **Tool state.** The batch summary ships this composite `Score` (CAGR + Sortino
> + UPI, equal weight) as a live Excel formula, with the same value computed
> upstream for the initial row order. Configurable metrics/weights, a CAGR floor,
> and a winner marker remain deferred.

---

## 6. Recording in the INI

The pass structure is pure INI convention: the loader reads only param lines and
ignores `;` comments and blank fields, so the workflow, commands, and results all
live in comments.

- `[DEFAULT]` holds the base params, the starting guess.
- `[MODELNAME]` is the bare base, inheriting DEFAULT.
- A `; ## Workflow` comment block records the PIVOT/FILTER/FRONTIER steps and the
  literal Pass 1 / Pass 2 `tassall` commands, with the reference `.xlsx` each
  produced. This is the lab notebook: anyone can re-run the passes from it.
- `[MODELNAME-Aggressive]`, `-Balanced`, `-Conservative` pin the three frontier
  picks as live sections. A `;` comment above each records the winning variant
  string it came from.
- Keep the previous winner as `[MODELNAME-Old-Best]` with `status: benchmark` as
  a regression anchor.

Field-value rules for `description:` and `notes:`: **no semicolons** (`;` is the
comment character) and **no apostrophes** (they trip editor highlighting). Use
periods and commas. In `notes:`, record the finding and, for the picked corner,
a one-line rationale (for example, "same return as the top-Score row at 3pp
shallower Max DD").

---

## 7. Starter template

Copy this and replace every UPPERCASE placeholder token. Each is a single
double-clickable word (underscores, no brackets). Run the passes, apply
PIVOT/FILTER between Pass 1 and Pass 2, FRONTIER after Pass 2, and paste the
three corner configs into the sections. It is written for three lookbacks; add
or remove `Ln` / `M` / EV groups to match the arity you are testing, and repeat
the whole block per arity when comparing lookback counts.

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
lbp_weighting: RANK
lbp_lengths: L1 L2 L3
lbp_units:   M M M
lbp_weights: EQ

[MODELNAME]
; Uses DEFAULT.

; ## Workflow
; PIVOT   after Pass 1: pivot AVG(Score) and MIN(Score) per exploded Variant
;         column. Drop options that are weak on AVG and MIN both (MIN guards
;         interactions). See docs/MODEL-EXPLORATION.md section 2.
; FILTER  after Pass 1: TopX=20; flag rows top-X on Score/CAGR/Sortino/UPI;
;         de-dupe the surviving Lengths into the Pass 2 length set.
; FRONTIER after Pass 2: TopX=10; pick Aggressive (highest CAGR), Balanced
;         (lowest Score), Conservative (shallowest Max DD).

; Pass 1 (full factorial). PIVOT, FILTER.
; tassall MODELNAME --set "start_date=START_DATE" --set "end_date=END_DATE" --sweep "possession_tickers={,CANARY_A,CANARY_B}" --sweep "defensive_tickers=EV(DEF_A DEF_B)" --sweep "lbp_weighting={PERF,RANK}" --sweep "lbp_lengths=EV([1-12] [1-12] [1-12])" --set "lbp_units=M M M" --sweep "lbp_weights={EQ,BC,UC,EX,-EX,FL,-FL,KW,-KW,LL,-LL,LS,-LS}" --excel-summary
; docs/reference/MODELNAME-Pass1.xlsx

; Pass 2 (pruned; FILTERed lengths x EV(5) weights). FRONTIER.
; tassall MODELNAME --set "start_date=START_DATE" --set "end_date=END_DATE" --set "possession_tickers=POSS_KEEP" --sweep "defensive_tickers={DEF_KEEP}" --sweep "lbp_weighting={WEIGHTING_KEEP}" --sweep "lbp_lengths={FILTERED_LENGTHS}" --set "lbp_units=M M M" --sweep "lbp_weights=EV(5)" --excel-summary
; docs/reference/MODELNAME-Pass2.xlsx

[MODELNAME-Aggressive]
; VARIANT_STRING_FROM_FRONTIER
possession_tickers: FRONTIER_POSS
defensive_tickers:  FRONTIER_DEF
lbp_weighting: FRONTIER_WEIGHTING
lbp_lengths: FRONTIER_LENGTHS
lbp_units:   M M M
lbp_weights: FRONTIER_WEIGHTS

[MODELNAME-Balanced]
; VARIANT_STRING_FROM_FRONTIER
possession_tickers: FRONTIER_POSS
defensive_tickers:  FRONTIER_DEF
lbp_weighting: FRONTIER_WEIGHTING
lbp_lengths: FRONTIER_LENGTHS
lbp_units:   M M M
lbp_weights: FRONTIER_WEIGHTS

[MODELNAME-Conservative]
; VARIANT_STRING_FROM_FRONTIER
possession_tickers: FRONTIER_POSS
defensive_tickers:  FRONTIER_DEF
lbp_weighting: FRONTIER_WEIGHTING
lbp_lengths: FRONTIER_LENGTHS
lbp_units:   M M M
lbp_weights: FRONTIER_WEIGHTS
```

---

## See also

- `docs/MODEL-CONFIG.md` — what each field means and its valid values.
- `docs/USAGE.md` — `--set` / `--sweep` / `EV` grammar and CLI flags.
- `configs/adm.ini` — the authoritative worked example of this workflow.
