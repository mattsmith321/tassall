# Possession tab must faithfully represent the possession decision (#174)

**Type:** fix - the Possession tab shows tickers and highlights that are not part
of the possession decision, and mis-formats RANK scores as percentages.
**Files:** `src/tassall/presentation/excel.py`, `docs/layers/indicators.md`,
`tests/presentation/` (possession-sheet tests), `tests/indicators/` or
`tests/model_store/` (inheritance lock-in test).
**Branch:** fix/possession-tab-fidelity  (this PR closes #174)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Possession tab documents the **possession decision** - offensive vs defensive
posture - which ranks the possession-universe candidates against the risk-free
asset under the possession weighting. Today the tab misrepresents that decision:
it shows every universe's tickers, highlights the finally-selected asset rather
than the possession winner, and renders RANK scores with a `0.00%` format that
reads as percentages (a rank of `7.98` shows as `798.00%`). This last symptom
caused a real misdiagnosis (MJS-Great-Eight, RANK weighting).

Make the tab faithful to the possession decision:

1. **Composition** - show only the possession universe's score columns: the
   risk-free asset plus the possession assets (which are the offensive assets when
   `possession_tickers` is blank). Drop the separately-declared offensive and the
   defensive score columns.
2. **Winner highlight** - highlight the winner of the possession ranking (row
   extremum across the shown score columns), gated on the period's Possession
   Signal, including when the risk-free asset wins.
3. **Number format** - with the tab reduced to a single universe, format is
   tab-wide and keyed off the possession weighting: percentage under PERF, plain
   `0.00` under RANK. Disable the positive/negative sign CF under RANK (all ranks
   are positive, so it is meaningless there).
4. **Inheritance lock-in** - confirm and pin (test + doc) that the possession
   universe inherits offensive **tickers** but scores them under the model-level
   `default_lbp` config when `possession_lbp` is absent - never under
   `offensive_lbp`. This is already the code's behavior; the work is a regression
   test and a doc clarification, **not** a behavior change.

Results are unchanged for every existing model: no scoring, signal, decision, or
allocation logic changes. This is a presentation-fidelity fix plus a lock-in test.

## Scope

**In scope**
- `_possession_ticker_order`: reduce the column set to the possession universe's
  output tickers.
- `_build_possession_scores`: source scores only from
  `indicator_data.by_universe["possession"]`.
- `_write_possession_score_cell` / `_write_possession_data_rows`: mode-aware
  number format.
- `_write_possession_cf`: replace the Asset-Signal winner CF with a
  Possession-Signal-gated row-extremum winner CF; gate the sign CF to PERF only.
- `write_possession_sheet`: resolve the possession weighting mode once and thread
  it through.
- `docs/layers/indicators.md`: one-paragraph clarification of the inheritance
  rule (tickers-from-offensive, config-from-default).
- Tests for composition, format, winner CF, sign-CF gating, and the inheritance
  lock-in.

**Out of scope**
- Any change to computed scores, signals, decisions, or allocations.
- The `Asset` and `Asset Signal` label columns stay (they document what was
  ultimately held/selected); only the *score* columns are reduced.
- A native/HTML (non-Excel) rendering of the winner - deferred (see Deferred).
- Requiring per-universe LBP overrides to be declared in full rather than merged
  onto `default_lbp` - filed as its own issue (config-strictness concern raised
  during refinement).

## Design

### Owner-approved decisions (from `/write-spec` Step 2)

- **D1 - Inheritance is tickers-only.** offensive -> possession inheritance
  applies to **tickers only**. The possession LBP config falls back to the
  model-level `default_lbp`, never to `offensive_lbp`. Precedence:
  `possession_lbp` (any `possession_lbp_*` field set) > `default_lbp`. The
  offensive config is never consulted for the possession universe. **This is the
  existing behavior** (`taa_config.lbp(POSSESSION)` = `possession_lbp or
  default_lbp`); the change is a lock-in test + doc note, not code.
- **D2 - Winner via Excel CF, no new contract field.** The possession winner
  ticker is not stored in any contract (`DecisionData.final_possession` is only
  `"offensive"|"defensive"`). Rather than add a field, highlight the row extremum
  with a CF formula: MAX under PERF, MIN under RANK. Faithful by construction -
  the possession decision *is* the extremum among possession candidates +
  risk-free, so the highlighted cell is the winner, automatically consistent with
  the Possession Signal column.
- **D3 - Composition = possession universe output.** The tab's score columns are
  exactly `_resolve_ticker_scope(model, POSSESSION)` output: `risk_free +
  (possession_tickers or offensive_tickers)`, deduplicated in that order.

### Mode resolution (presentation, zero computation)

Resolve the possession weighting once in `write_possession_sheet`:

```python
poss_cfg = model.indicator_config(Universe.POSSESSION, "LBP")
poss_weighting = poss_cfg.weighting if poss_cfg is not None else LBP_WEIGHTING_PERF
is_rank = poss_weighting == LBP_WEIGHTING_RANK
```

`indicator_config(POSSESSION)` returns the exact `LbpConfig` used to compute the
scores now shown, so its `.weighting` is the correct, guaranteed-consistent mode
for both the number format and the winner extremum direction. The `None` guard is
defensive (the Possession sheet is only written for TAA/LBP models, where it is
non-None). Thread `is_rank` into the data-row writer and the CF writer.

### Composition

`_possession_ticker_order(model)` returns only the possession universe's output
tickers, in order:

```
risk_free_ticker + (possession_tickers if possession_tickers else offensive_tickers)
```

deduplicated (first position wins). This mirrors `_resolve_ticker_scope(model,
Universe.POSSESSION)` exactly. `_build_possession_scores` then reads scores solely
from `result.indicator_data.by_universe["possession"]` (the LBP score per ticker),
dropping the offensive/defensive fallback loop. Every column on the tab is now a
single universe under a single weighting.

### Number format

`_write_possession_score_cell` takes the resolved style and writes accordingly:
- PERF: `styles["percent"]` (`0.00%`) - unchanged.
- RANK: `styles["ratio"]` (`0.00`) - ranks are fractional weighted averages
  (e.g. `7.98`), so `0.00`, not `0`.

NaN/blank handling is unchanged (`write_blank` with the same style).

### Winner + sign conditional formatting

Rewrite `_write_possession_cf`:

- **Winner highlight** (replaces the Asset-Signal winner loop): two CF rules over
  the whole score-column block, gated on the **Possession Signal** column (the
  stance decided at that period, which those scores drove - not the held
  "Possession" column). With `<PS>` = Possession Signal column letter, `<F>` /
  `<L>` = first / last score-column letters, and `R` the first data Excel row, and
  `<agg>` = `MAX` under PERF or `MIN` under RANK:
  - offensive winner: `=AND($<PS>R="offensive", <F>R=<agg>($<F>R:$<L>R))`
  - defensive winner: `=AND($<PS>R="defensive", <F>R=<agg>($<F>R:$<L>R))`

  Applied as two `conditional_format` calls across the score block (xlsxwriter
  adjusts the relative `<F>R` self-reference per cell). Two distinct highlight
  formats keyed to stance (offensive-winner / defensive-winner), matching the
  legacy Tassall convention. Reuse or add styles as needed
  (`cf_winner_off` / `cf_winner_def`, or the existing stance palette).

  This directly implements the owner's legacy pattern
  (`=AND($E2="Offensive",B2=MAX($B2:$D2))`) generalized to RANK (MIN) and the
  reduced column set.

- **Possession-column stance CF** (orange = offensive, blue = defensive on the
  `Possession` column): unchanged.

- **Sign CF** (`_apply_sign_cf` green/red on score columns): apply **under PERF
  only**. Skip entirely under RANK.

`_write_possession_cf` now takes `poss_sig_idx` (already computed in
`write_possession_sheet`) and `is_rank`; the `asset_sig_idx` winner parameter is
dropped from the winner logic.

### Inheritance lock-in (no code change)

Add a regression test asserting that for a model with `possession_tickers` blank,
`possession_lbp` absent, and `offensive_lbp` differing from `default_lbp`
(e.g. `offensive_lbp_weighting: RANK` over a `PERF` default), the possession
universe:
- outputs the offensive tickers (+ risk-free), and
- scores them under `default_lbp` (PERF), NOT under `offensive_lbp` (RANK).

This pins D1 so a future change cannot silently redirect possession config
inheritance to offensive.

### Worked examples (inheritance / composition matrix)

| Model | `possession_tickers` | per-universe overrides | Possession tab score cols | Possession config used | Format / winner |
|-------|----------------------|------------------------|---------------------------|------------------------|-----------------|
| A (classic) | blank | none (default `12M`, `PERF`) | rf, SPY, EFA (from offensive) | default (12M, PERF) | percent / MAX |
| B (canary, RANK) | `SPY EFA` | none (default `1 3 6 12`, `RANK`) | rf, SPY, EFA (possession) | default (RANK) | `0.00` / MIN |
| C (offensive override, possession blank) | blank | `offensive_lbp_weighting: RANK` (default `PERF`) | rf, SPY, EFA (from offensive) | **default (PERF)**, not offensive RANK | percent / MAX |

Model C is the lock-in case: possession inherits offensive *tickers* but is scored
under the default (PERF) config; the offensive universe's RANK weighting is used
only for offensive asset selection, which does not appear on this tab.

## Implementation

Single tier (one commit on the branch after the spec commit):
1. `_possession_ticker_order` + `_build_possession_scores` - composition.
2. Mode resolution in `write_possession_sheet`; thread `is_rank` through
   `_write_possession_data_rows` / `_write_possession_score_cell`.
3. `_write_possession_cf` - winner CF (Possession-Signal-gated extremum) + sign-CF
   gating; add/choose winner styles in the style map.
4. `docs/layers/indicators.md` inheritance clarification.
5. Tests.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions.

**Presentation (possession sheet)**
- **Composition:** for a canary model (distinct possession/offensive/defensive
  tickers), the tab's score columns are exactly `rf + possession_tickers`;
  offensive-only and defensive tickers are absent.
- **Composition (inherited):** for a model with blank `possession_tickers`, the
  score columns are `rf + offensive_tickers`.
- **Format PERF:** score cells use the `0.00%` format.
- **Format RANK:** score cells use the `0.00` format (assert the format object /
  num_format, per the project's existing xlsxwriter test approach).
- **Sign CF gating:** sign CF present under PERF, absent under RANK.
- **Winner CF:** the winner CF references the Possession Signal column and uses
  `MAX` under PERF / `MIN` under RANK across the score-column range (assert on the
  emitted CF formula string).
- Existing possession-sheet tests updated for the new column set and CF.

**Inheritance lock-in**
- Model C above: possession universe output tickers = offensive tickers (+ rf),
  and the resolved possession config weighting == default (PERF), not offensive
  (RANK). Assert at the `model.indicator_config(POSSESSION)` /
  `taa_config.lbp(POSSESSION)` seam and, if practical, on the produced
  `by_universe["possession"]`.

**Acceptance**
- Full suite green; a real CLI run on a RANK model (e.g. an MJS-Great-Eight-style
  config) produces a Possession tab whose score columns are possession-only,
  formatted as `0.00`, with the row-min winner highlighted and risk-free
  highlightable as the defensive winner.

## Constraints

- Presentation performs **zero Python-side computation**; the winner is an
  Excel-evaluated CF formula, consistent with the existing CF pattern in the file.
- Layer boundaries respected: no changes to Indicator/Signal/Decision/Allocation
  logic.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. Watch
  `_write_possession_cf` and `write_possession_sheet` as they gain the mode
  branch - extract helpers if a function crosses the threshold.
- Registry keys / contract fields unchanged.

## Docs

- `docs/layers/indicators.md`: add the inheritance-rule clarification (tickers
  inherit offensive; LBP config falls back to `default_lbp`, never offensive).
- `docs/layers/presentation.md` (if it documents the Possession tab): update the
  tab's column set, winner-highlight semantics, and mode-aware formatting.
- No `docs/DECISIONS.md` entry required (no architectural change); mention in the
  close-out if the reviewer disagrees.

## Files

- `src/tassall/presentation/excel.py` - composition, mode-aware format, winner +
  sign CF.
- `docs/layers/indicators.md` - inheritance clarification.
- `docs/layers/presentation.md` - Possession tab description (if present).
- `tests/presentation/...` - possession-sheet tests.
- `tests/indicators/...` or `tests/model_store/...` - inheritance lock-in test.

## Deferred

- **Native/HTML winner data.** When Tassall grows a non-Excel (web/HTML) output,
  the possession winner will need to be real data, not an Excel CF - at that point
  add the winning possession ticker to the Signal/Decision contract. Not needed
  for the current Excel output.
- **Per-universe LBP override completeness.** Whether a universe that customizes
  LBP must declare all params (rather than merging partial fields onto
  `default_lbp`) is a separate config-strictness concern, filed as its own issue.
