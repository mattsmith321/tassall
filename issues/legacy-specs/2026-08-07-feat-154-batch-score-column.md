# Batch Summary Composite-Rank Score Column (#154)

**Type:** Feature (replaces the band-then-UPI `Best` pick column from #146/#148).
**Files:** `src/tassall/analytics/batch.py` (new helper) +
`src/tassall/analytics/__init__.py` (export) + `src/tassall/orchestrator.py`
(wire), `src/tassall/contracts.py` (new field),
`src/tassall/presentation/excel.py` (render + sort), tests, and the docs listed
at the end.
**Prerequisite:** PR #152 merged, so `docs/MODEL-EXPLORATION.md` is on main
(done).

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Replace the batch-summary `Best` column (band-then-UPI) with a **composite-rank
`Score` column** (CAGR + Sortino + UPI, sum of per-metric ranks, lower is
better). Band-then-UPI anchors selection to `MAX(CAGR)`, so a lone overfit spike
gets flagged (validated: on a 6,435-run sweep the band winner was 52nd by UPI
with a near-worst drawdown). Composite rank demotes spikes because a variant must
rank well on every axis. Rationale lives in `docs/MODEL-EXPLORATION.md` section 5.

---

## Architecture decision: compute the Score UPSTREAM

The composite Score is a **cross-run** computation (it ranks across the whole
batch). CLAUDE.md hard rule: *Presentation does zero computation.* So the Score is
computed upstream and stored on the record; Presentation only renders it and
**sorts by the provided value** (exactly as it already sorts by Final Balance) and
writes a live formula for display/retune. The Presentation "zero cross-run
computation" invariant is **preserved**, not relaxed.

- Add `score: float | None = None` to **`RunSummaryRecord`** (`contracts.py`),
  positioned among the existing defaulted fields so current constructors stay
  valid. Docstring must state: `None` = failed/unrankable; Score is
  **batch-scoped** (computed over the specific batch population); changing or
  filtering batch membership requires recomputation.
- Add a **pure ranking helper** `compute_batch_scores(records) -> list[float |
  None]` in a **new** `src/tassall/analytics/batch.py` (keeps batch-level
  cross-run analysis out of the already-large per-run `AnalyticsLayer.compute()`;
  a top-level batch module would create an ambiguous pseudo-layer). Export it
  from `tassall.analytics.__init__`. It must not import Presentation.
- The **Orchestrator** calls it **after the completed run loop and before
  `_finalize_excel_outputs`** (successful records are appended at
  `orchestrator.py:~245`, failures at `~262`, finalize at `~272`), and populates
  each `record.score`:

  ```python
  scores = compute_batch_scores(summary_records)
  for record, score in zip(summary_records, scores, strict=True):
      record.score = score
  ```

  Run it **unconditionally**, even when `excel_summary=False`, so every
  `run_batch()` / `run()` return satisfies the contract and the same scored list
  reaches both Excel and API callers. `_print_summary_block` (defined here but
  invoked by the CLI at `cli.py:~1381`) continues to omit the Excel-only Score
  column.

---

## Scope (v1)

**In:** fixed default composite — CAGR + Sortino + UPI, equal weight. No marker,
no config knobs.

**Out (follow-up issue, do not build):** configurable metric set, per-metric
weights and direction, a CLI flag, a soft absolute-CAGR floor, and any winner
marker column.

---

## Design

### 1. The ranking algorithm (upstream helper)

Per record use `r.cagr`, `r.sortino`, `r.upi`. Rank **each metric independently**:

- Mask to NaN when the record is failed **or** the value is non-finite (NaN /
  +inf / -inf). Failed records carry `0.0` placeholders in the contract
  (`contracts.py:~197`); those `0.0`s must be masked before ranking or they
  pollute the population.
- Rank descending with competition ranking (rank 1 = highest; ties share the
  lowest rank; next rank skips). `pandas.Series.rank(method="min",
  ascending=False, na_option="keep")` matches Excel legacy `RANK` for finite
  values; NaN stays out of the population and receives NaN.
- **Composite = sum of the three rank series with `min_count=3`.** A record gets
  a finite Score only when all three ranks are finite. A record with any masked
  metric gets `None`, **but its finite metrics still count toward other records'
  per-metric rankings** (do not drop the row from the other populations).

Return `float` for rankable records, `None` otherwise; store on `record.score`.

### 2. Column (Presentation)

- Rename `Best` -> **`Score`** in `_BATCH_SUMMARY_COLS`, keeping index 3 (between
  `Status` and `Variant`), which preserves every later column position and the
  `Variant`..`UPI` copy block.
- Widen it to `ws.set_column(3, 3, 8)`. (Score tops out near `3 x row_count`, so a
  6,435-row batch can reach ~19,305; width 8 still fits.)
- Remove `_BATCH_PICK_BAND`, `_BATCH_PICK_MARK`, `_BATCH_PICK_BLANK`, and
  `_BATCH_SORT_ASCENDING`.

### 3. Cell value: guarded live formula + cached score (Presentation)

Replace `_write_best_cell` with a Score writer that takes the record (for its
`.score`). Failed rows: `write_blank` as today. Non-failed rows: write a
**guarded** live formula so a blank metric ref cannot be coerced to 0 and
mis-ranked:

```
=IF(COUNT([[#This Row],[CAGR]],[[#This Row],[Sortino Ratio]],[[#This Row],[UPI]])=3,SUM(RANK([[#This Row],[CAGR]],[CAGR]),RANK([[#This Row],[Sortino Ratio]],[Sortino Ratio]),RANK([[#This Row],[UPI]],[UPI])),"")
```

- **Longhand this-row refs** (`[[#This Row],[CAGR]]`), never `[@CAGR]` (xlsxwriter
  writes the string verbatim; `[@...]` renders `#REF!`). Whole-column refs
  (`[CAGR]`, `[Sortino Ratio]`, `[UPI]`) are identical in both forms and resolve
  within `tbl_batch_summary`. A space in `Sortino Ratio` needs no escaping.
- **Legacy `RANK`** (not `RANK.EQ`) so **no `_xlfn.` prefix** is required and ties
  use competition ranking. (xlsxwriter's future-function list has `RANK.EQ` /
  `RANK.AVG` but not legacy `RANK`; the string serializes unchanged.)
- **Cached value** = `record.score` when not `None`, else `""` — the fifth
  positional arg to `write_formula`. Do not cache `0`; a zero cache would make
  every row look equally best in non-calculating readers and weaken parity tests.

### 4. Sort (Presentation, no computation)

Replace `_sort_key` with a list-level order keyed on the **provided** `record.score`:

- Records with `score is None` (unrankable/failed) sort to the **top** (worst
  end); records with finite scores sort **descending**, so the minimum-Score row
  is the **bottom** row.
- Use a **stable** sort so equal scores preserve original run order (and the
  unrankable group keeps run order too).
- Do **not** key on `RunSummaryRecord` objects in a dict/set — the dataclass is
  mutable and unhashable; sort `(record, score)` pairs or use a key function.
- If every row is unrankable, preserve run order; there is no minimum-Score row
  (document, no crash).
- Caveat (no code): editing the in-cell formula or metric values in Excel
  recalculates Score but does **not** physically re-sort the table; the user must
  re-sort by Score descending afterward.

### 5. Parity (Python order vs Excel formula)

They agree on open because both use CAGR + Sortino + UPI, equal weight, and
competition ranking, over the **same population**: failed rows do not write the
`CAGR`/`Sortino Ratio`/`UPI` cells (the failed branch omits them), so Excel's
whole-column `RANK` excludes exactly the rows Python masked. The `COUNT(...)=3`
guard makes a partial non-failed row render `""`, matching Python's `min_count=3`
-> `None`.

Because Score is batch-scoped, any direct `write_batch_summary()` caller must pass
scores computed over **exactly** the list it hands the writer; filtering an
already-scored list before writing breaks parity.

### 6. Conditional formatting (Presentation)

Add `"Score": False` (low-is-good) to `_BATCH_CF_DIRECTIONS` so the existing
3-color scale shades low scores green / high red. Blank/error Score cells and the
empty-batch padding stay outside CF, as today.

---

## Test cases

Update/replace the `Best`-column tests. Cover:

1. `Score` column present at index 3, between `Status` and `Variant`; `Best`,
   `_BATCH_PICK_*`, and `_BATCH_SORT_ASCENDING` symbols gone.
2. **Guarded formula string** exact for a complete non-failed row (COUNT guard,
   longhand this-row refs, legacy `RANK`).
3. **Upstream ranker**: composite Score correct on a fixture; competition ties
   (`10,8,8,5 -> 1,2,2,4`); reproduces the overfit-spike demotion (a
   high-CAGR/high-Sortino/low-UPI row is NOT the bottom row; the balanced high-UPI
   row is).
4. **Failed rows**: `0.0` placeholders masked out of all three populations; blank
   Score cell; sorted to the top; `score is None`.
5. **Partial row** (one metric NaN / None / +inf / -inf): excluded only from that
   metric's population, still influences other rows' ranks, gets `score = None`,
   cell renders `""`, sorts to top.
6. **Cached value equals Python Score** (read with `data_only=True`).
7. **Equal Scores preserve input order** (stable sort).
8. **All rows unrankable**: input order preserved, no winner, no crash.
9. **Excluded / benchmark** rows are scored and included in the ranking
   population.
10. **Empty batch** still writes a valid padded table.
11. `Score` registered low-is-good in the color scale.
12. **Manual Excel-open acceptance check** of the three-reference formula
    (especially the `Sortino Ratio` reference) — openpyxl/string round-trips do
    not prove Excel evaluation (see `docs/DECISIONS.md:8`).
13. **Orchestrator wiring**: `run_batch()` / `run()` populate `record.score` on
    every returned record and on the list handed to `write_batch_summary`,
    **unconditionally** — including when `excel_summary=False`.

---

## Constraints

- **Complexity:** factor the ranker into its own small pure helper and a small
  sort/pair helper; keep everything under the xenon gate (CC <= 10, max-absolute
  B). Do not inline ranking inside `write_batch_summary` or `_build_run_specs`.
- **Performance note (not a blocker):** the live formula runs three full-column
  `RANK` scans per row (~quadratic Excel recalc); acceptable at observed batch
  sizes (the 6,435-row workbook was validated). The Python ranker is O(n log n).
- Run the full local CI gate set before the PR (tests, lint, complexity, format).
- Do not touch the per-run metrics workbook; batch-summary only.

---

## Docs

- **`docs/layers/presentation.md`** (authoritative, ~line 166): update the sort
  description (Final Balance -> the provided `score` field, descending, minimum at
  bottom) and `Best` -> `Score`. The "zero cross-run computation in Presentation"
  statement **stays true** (Presentation renders a provided value) - clarify, do
  not delete it.
- **`src/tassall/presentation/excel.py`** module docstring (~line 55): same
  clarification; the zero-computation claim remains valid.
- **`docs/layers/analytics.md`** (and/or orchestrator doc): note the new
  batch-level `analytics/batch.py` `compute_batch_scores` helper and that the
  Orchestrator populates `RunSummaryRecord.score`.
- **`docs/ARCHITECTURE.md`**: the Analytics box currently shows only
  `-> MetricsResult`; add the batch-level Score output, and update the Analytics
  package/module inventory for the new `analytics/batch.py` helper.
- **`src/tassall/contracts.py`**: document the new `score` field.
- **`docs/USAGE.md`** (~line 115, two `Best` references incl. the option table):
  update to `Score` (sum of ranks, lower is better, sorted so the winner is the
  bottom row).
- **`docs/DECISIONS.md`**: addendum that narratively supersedes the earlier claim
  that Excel owns selection and Python performs no cross-run arithmetic. Record:
  band-then-UPI -> composite-rank Score; the Score is computed **upstream**
  (Analytics helper, Orchestrator-wired), so Presentation still does zero
  computation; reward-tilt default and deferred config. Do not edit old entries.
- **`docs/MODEL-EXPLORATION.md`** (now on main): drop the "Best today / #154
  pending" framing in the section 5 footnote now that Score ships, and change the
  starter-template result-block headers from `; Best` to `; Score`.
