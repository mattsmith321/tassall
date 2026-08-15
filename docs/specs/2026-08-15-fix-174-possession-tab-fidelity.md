# Possession tab must faithfully represent the possession decision (#174)

**Type:** fix - the Possession tab shows score columns and a per-cell winner
highlight that are not part of the possession decision, and mis-formats RANK
scores as percentages.
**Files:** `src/tassall/presentation/excel.py`, `docs/layers/presentation.md`,
`docs/layers/indicators.md`, `tests/presentation/` (possession-sheet tests),
`tests/indicators/` or `tests/model_store/` (inheritance lock-in test).
**Branch:** fix/possession-tab-fidelity  (this PR closes #174)
**Status:** draft v3 (review #2 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Possession tab documents the **possession decision** - offensive vs defensive
posture, decided per period from the possession-universe scores. Today the tab
misrepresents that decision:
- its LBP-score columns include tickers from every universe (offensive-when-
  separate and defensive), not just the possession-decision participants;
- it renders RANK scores with a `0.00%` format that reads as percentages (a rank
  of `7.98` shows as `798.00%`), which caused a real misdiagnosis of a RANK model;
- it applies a per-cell "winner" highlight keyed on the finally-selected asset
  (Asset Signal), which is a different concept - it lights up defensive columns
  and never marks risk-free.

This fix makes the tab faithful on the parts that are stored, presentation-only
facts:

1. **Composition** - show only the possession universe's score columns: the
   risk-free asset plus the possession assets (which are the offensive assets when
   `possession_tickers` is blank). Drop the separately-declared offensive and the
   defensive score columns. The `Asset` / `Asset Signal` label columns stay.
2. **Number format** - with the tab reduced to a single universe, format is
   tab-wide and keyed off the possession weighting: `0.00%` under PERF, plain
   `0.00` under RANK. Disable the positive/negative sign CF under RANK (all ranks
   are positive, so it is meaningless there).
3. **Inheritance lock-in** - confirm and pin (test + doc) that the possession
   universe inherits offensive **tickers** but scores them under the model-level
   `default_lbp` config when `possession_lbp` is absent - never under
   `offensive_lbp`. This is already the code's behavior; the work is a regression
   test and a doc clarification, **not** a behavior change.

Additionally, **remove the misleading Asset-Signal winner highlight.** A faithful
possession-winner highlight is deliberately **out of scope** and tracked in #184 -
doing it correctly requires the winner as stored upstream data and per-mode
(ABSOLUTE/BREADTH) semantics, not an Excel-derived extremum (see Deferred).

Results are unchanged for every existing model: no scoring, signal, decision, or
allocation logic changes. This is a presentation-fidelity fix plus a lock-in test.

## Scope

**In scope**
- `_possession_ticker_order`: reduce the column set to the possession universe's
  output tickers.
- `_build_possession_scores`: source scores only from
  `indicator_data.by_universe.get("possession")` (safe on non-TAA empty
  `by_universe`).
- `_write_possession_score_cell` / `_write_possession_data_rows`: mode-aware
  number format.
- `_write_possession_cf`: remove the Asset-Signal winner CF; keep the
  Possession-column stance CF; gate the sign CF to PERF only.
- `write_possession_sheet`: resolve the possession weighting mode once and thread
  it through; gate all mode-dependent formatting behind "this is a TAA/LBP result
  with a possession universe."
- `docs/layers/presentation.md`: update the Possession-tab description (column set,
  removal of the Asset-Signal winner highlight, mode-aware format, PERF-only sign
  CF; note the faithful winner highlight is tracked in #184).
- `docs/layers/indicators.md`: one-paragraph clarification of the inheritance rule
  (tickers-from-offensive, config-from-default).
- Tests for composition, format, sign-CF gating, non-TAA rendering, and the
  inheritance lock-in.

**Out of scope**
- Any change to computed scores, signals, decisions, or allocations.
- The `Asset` and `Asset Signal` label columns stay; only the *score* columns are
  reduced.
- A faithful per-cell possession-winner highlight - tracked in #184.
- Requiring per-universe LBP overrides to be declared in full rather than merged
  onto `default_lbp` - tracked in #183.

## Design

### Owner-approved decisions

- **D1 - Inheritance is tickers-only.** offensive -> possession inheritance
  applies to **tickers only**. The possession LBP config falls back to the
  model-level `default_lbp`, never to `offensive_lbp`. Precedence:
  `possession_lbp` (any `possession_lbp_*` field set) > `default_lbp`. **This is
  the existing behavior** (`taa_config.lbp(POSSESSION)` = `possession_lbp or
  default_lbp`, contracts.py:323); the change is a lock-in test + doc note, not
  code. (Codex review #1 confirmed this is correct.)
- **D3 - Composition = possession universe output.** The tab's score columns are
  exactly `_resolve_ticker_scope(model, POSSESSION)` output: `risk_free +
  (possession_tickers or offensive_tickers)`, deduplicated in that order
  (lbp.py:343). **Caveat:** `compute_lbp` drops configured tickers absent from the
  price matrix (lbp.py:209), so a configured ticker can be missing from
  `by_universe["possession"]`; that column renders blank rather than being
  dropped. Acceptance coverage must include this blank-column case.

  (D2 - the winner-highlight approach - is withdrawn; the winner highlight is
  descoped to #184. See Deferred.)

### Mode resolution and non-TAA gating (presentation, zero computation)

Resolve the possession weighting once in `write_possession_sheet`:

```python
poss_cfg = model.indicator_config(Universe.POSSESSION, "LBP")   # None if no taa_config
poss_scores = (result.indicator_data.by_universe or {}).get("possession")
has_lbp = poss_cfg is not None and poss_scores is not None and not poss_scores.empty
is_rank = has_lbp and poss_cfg.weighting == LBP_WEIGHTING_RANK
```

- `indicator_config(POSSESSION)` returns the exact `LbpConfig` used to compute the
  shown scores, so its `.weighting` is the correct, consistent mode for the number
  format. **Note (Codex #1, finding 8):** this match is an operational property of
  the Orchestrator (same model to Indicator and Presentation), not a contract
  guarantee - `IndicatorData` does not record its own weighting. The mandatory
  end-to-end test (below) pins the supported invariant.
- **Non-TAA / no-LBP gating (Codex #1, finding 4):** the Possession sheet is
  written unconditionally for every strategy (excel.py:396); buy-and-hold ships
  `IndicatorData(by_universe={})`. When `has_lbp` is False: source scores via
  `.get()` (the score cells are present but blank - no numeric values to
  mis-format), use the default percent style, and **apply no sign CF**. Never
  index `by_universe[...]` directly.

### Composition

`_possession_ticker_order(model)` returns only the possession universe's output
tickers, in order:

```
risk_free_ticker + (possession_tickers if possession_tickers else offensive_tickers)
```

deduplicated (first position wins), mirroring `_resolve_ticker_scope(model,
Universe.POSSESSION)`. `_build_possession_scores` reads scores solely from
`by_universe.get("possession")`, dropping the offensive/defensive fallback loop.
Every score column on the tab is then a single universe under a single weighting.

### Number format

`_write_possession_score_cell` takes the resolved style and writes accordingly:
- PERF (or non-LBP): `styles["percent"]` (`0.00%`) - unchanged.
- RANK: `styles["ratio"]` (`0.00`) - ranks are fractional weighted averages
  (e.g. `7.98`), so `0.00`, not `0`.

NaN/blank handling is unchanged (`write_blank` with the same style).

### Conditional formatting

Rewrite `_write_possession_cf`:
- **Remove** the Asset-Signal winner CF loop entirely (the faithful winner
  highlight is #184). Drop the `asset_sig_idx` winner parameter.
- **Keep** the Possession-column stance CF (orange = offensive, blue = defensive),
  driven by the real `final_possession` data - unchanged and faithful.
- **Sign CF** (`_apply_sign_cf` green/red on score columns): apply **under PERF
  only**. Skip under RANK and under non-LBP.

## Implementation

Single tier (one commit on the branch after the spec commit):
1. `_possession_ticker_order` + `_build_possession_scores` - composition + safe
   `.get()` sourcing.
2. Mode resolution + non-TAA gating in `write_possession_sheet`; thread `is_rank`
   / `has_lbp` through `_write_possession_data_rows` / `_write_possession_score_cell`.
3. `_write_possession_cf` - remove winner CF; gate sign CF to PERF.
4. `docs/layers/presentation.md` + `docs/layers/indicators.md`.
5. Tests.

Watch cyclomatic complexity as the mode/gating branches land (current: 7 for
`write_possession_sheet`, 4 for `_write_possession_cf`; budget <= 10). Extract
helpers if needed.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Use production-shaped
`by_universe["possession"]` fixtures with **distinct values in the other
universes** so a regression to the old fallback would visibly fail.

**Composition**
- Canary model (distinct possession/offensive/defensive tickers): score columns
  are exactly `rf + possession_tickers`; offensive-only and defensive tickers
  absent. Other universes carry distinct scores that must not leak in.
- Inherited model (blank `possession_tickers`): score columns are
  `rf + offensive_tickers`.
- Blank-column case (D3 caveat): a configured possession ticker absent from the
  price matrix renders as a present-but-blank column, not an error.

**Number format**
- PERF: score cells use the `0.00%` format object.
- RANK: score cells use the `0.00` format object (assert the format/num_format via
  the project's existing xlsxwriter test approach).

**Conditional formatting** (assert through the emitted workbook rules, Codex #2
finding 2)
- Winner CF removed: derive the Asset Signal column letter from the model's tab
  layout and assert **no** emitted CF formula references it.
- Sign CF under PERF: both rules present (the `> 0` and `< 0` rules), each over the
  exact score-block range, with their existing good/bad formats. Under RANK and
  non-LBP: no sign CF rules emitted at all.
- Possession-column stance CF: both formulas present (`="offensive"` and
  `="defensive"`), over the Possession-column range only, unchanged from today.

**Non-TAA rendering (Codex #1, finding 4)**
- ASSET and PORTFOLIO models: `write_possession_sheet` renders without error on
  empty `by_universe`, no sign CF, no crash from missing `"possession"` key.

**Inheritance lock-in (mandatory, not "if practical" - Codex #1 findings 6/8,
Codex #2 finding 1)**
- End-to-end on Model C (below): the possession universe outputs the offensive
  tickers (+ rf) and scores them under `default_lbp` (PERF), NOT `offensive_lbp`
  (RANK). Assert at the `model.indicator_config(POSSESSION)` seam **and** on the
  produced `by_universe["possession"]` weighting-dependent values.
- **Pin the Presentation half of the seam (Codex #2 finding 1):** render the
  Possession sheet from the *same* Model C result/model pair and assert the score
  cells use the `0.00%` (PERF) format and the PERF sign CF is present - i.e. the
  tab resolves PERF, not RANK. Without this, a `write_possession_sheet` that
  wrongly resolved OFFENSIVE (RANK) would pass every other test. This is the
  operational mode-resolution invariant (Indicator and Presentation receive the
  same model); the test pins it end to end.

**Acceptance**
- Full suite green; a real CLI run on a RANK model produces a Possession tab whose
  score columns are possession-only, formatted `0.00`, with no Asset-Signal winner
  highlight and the stance CF intact.

### Worked examples (inheritance / composition matrix)

| Model | `possession_tickers` | per-universe overrides | Possession tab score cols | Possession config used | Format |
|-------|----------------------|------------------------|---------------------------|------------------------|--------|
| A (classic) | blank | none (default `12M`, `PERF`) | rf, SPY, EFA (from offensive) | default (12M, PERF) | percent |
| B (canary, RANK) | `SPY EFA` | none (default `1 3 6 12`, `RANK`) | rf, SPY, EFA (possession) | default (RANK) | `0.00` |
| C (offensive override, possession blank) | blank | `offensive_lbp_weighting: RANK` (default `PERF`) | rf, SPY, EFA (from offensive) | **default (PERF)**, not offensive RANK | percent |

Model C is the lock-in case: possession inherits offensive *tickers* but is scored
under the default (PERF) config; the offensive universe's RANK weighting is used
only for offensive asset selection, which does not appear on this tab.

## Constraints

- Presentation performs **zero computation**. With the winner highlight removed,
  the tab only formats stored facts (scores, `final_possession` stance) - no
  Excel-derived domain facts. (Codex #1, finding 5 resolved by descoping.)
- Layer boundaries respected: no changes to Indicator/Signal/Decision/Allocation
  logic.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10.
- Registry keys / contract fields unchanged.

## Docs

- `docs/layers/presentation.md`: **mandatory** update of the Possession-tab
  section (currently lines ~133-147) - new column set (possession-only), removal
  of the Asset-Signal winner highlight (note #184), mode-aware number format,
  PERF-only sign CF.
- `docs/layers/indicators.md`: add the inheritance-rule clarification (tickers
  inherit offensive; LBP config falls back to `default_lbp`, never offensive).
- No `docs/DECISIONS.md` entry required (no architectural change).

## Files

- `src/tassall/presentation/excel.py`
- `docs/layers/presentation.md`
- `docs/layers/indicators.md`
- `tests/presentation/...` - possession-sheet tests (composition, format, CF,
  non-TAA).
- `tests/indicators/...` or `tests/model_store/...` - inheritance lock-in test.

## Deferred

- **Faithful possession-winner highlight (#184).** Reintroducing a per-cell winner
  highlight requires the possession winner exposed as stored data (a Signal /
  Decision contract field) and explicit per-mode semantics: ABSOLUTE uses strict
  per-asset-vs-rf inequality (ties/equality/NaN must match Signal), and BREADTH
  does not consult risk-free at all and may have no single winner. An Excel
  row-extremum CF is not faithful across these cases and would reconstruct an
  unstored domain fact, violating the zero-computation guardrail - so it is
  deliberately not attempted here.
- **Per-universe LBP override completeness (#183).**
