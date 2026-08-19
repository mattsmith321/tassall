# Align --excel-results Performance Summary metric order to the #125 Run Summary order (#195)

**Type:** fix - the `--excel-results` per-model Performance Summary table still uses the old PV-style metric order, disagreeing with the two sinks #125 already reordered.
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`
**Branch:** fix/excel-results-metric-order  (this PR closes #195)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Make the three Run Summary metric sinks agree on column order. #125 reordered the
console run summary and the `--excel-summary` batch workbook to the agreed
workflow order (`_SUMMARY_HEADER` in `src/tassall/orchestrator.py`), but the
`--excel-results` per-model workbook's Performance Summary table was left in the
older PV-style order. This is a sink #125 missed. The fix is a **pure reorder of
the same 10 metrics** - no metric added, removed, revalued, or reformatted.

### Canonical order (from `_SUMMARY_HEADER`, #125)

The console/batch metric block is: `CAGR, Max. Drawdown, Sortino Ratio, UPI,
[Data Source], Stdev, Best Year, Worst Year, Sharpe Ratio, US Mkt Correlation,
Ulcer Index`. `Data Source` is a batch identity column not present in the
per-model workbook, so it drops out. Mapped onto the `--excel-results` labels the
target metric order is:

```
CAGR, Max Drawdown, Sortino, UPI, Std Dev, Best Year, Worst Year, Sharpe,
Market Correlation, Ulcer Index
```

The five leading columns (`Name, Start Date, End Date, Initial Balance, Final
Balance`) are unchanged and stay ahead of the metrics.

## Scope

**In scope**
- Reorder the metric columns of the `--excel-results` Performance Summary table
  to the canonical order above, via `_SUMMARY_COLS` in
  `src/tassall/presentation/excel.py`.
- Reorder the `build_summary_row` return dict to the same sequence, cosmetically,
  so the two read in step (functionally inert - see Design).
- Add/adjust a test that pins the column order (the current test only checks
  membership).

**Out of scope**
- Metric values, formatting precision, currency/percent/ratio classification.
- The other two sinks (console run summary, `--excel-summary`) - already correct.
- Adding the batch-level disambiguators (`Strategy / Status / Variant / Data
  Source`) or the inflation columns (`Real End Balance / Real CAGR`) that the Run
  Summary superset carries. The per-model workbook keeps its existing column set;
  reconciling the column set is a separate concern, deferred (see Deferred).

## Design

The **visible column order is driven by `_SUMMARY_COLS`** (excel.py ~line 148),
the header list iterated to write the header row (`_write_model_summary_section`
around line 1734) and passed to `_add_table`. `build_summary_row` returns a dict
whose values are later **looked up by column name**, so its key insertion order
is cosmetic, not functional. Therefore:

1. `_SUMMARY_COLS` is reordered to:

   ```python
   _SUMMARY_COLS = [
       "Name",
       "Start Date",
       "End Date",
       "Initial Balance",
       "Final Balance",
       "CAGR",
       "Max Drawdown",
       "Sortino",
       "UPI",
       "Std Dev",
       "Best Year",
       "Worst Year",
       "Sharpe",
       "Market Correlation",
       "Ulcer Index",
   ]
   ```

2. `build_summary_row` keys are reordered to match (readability only).

The three classification frozensets - `_SUMMARY_PCT_COLS`, `_SUMMARY_CURR_COLS`,
`_SUMMARY_RATIO_COLS` - are keyed by column **name**, membership-tested, and thus
order-independent. They do not change. Their union still covers every metric
column exactly as before, so per-cell number formatting is unchanged.

### Column widths (review #1 finding, accepted)

There IS one positional dependency on `_SUMMARY_COLS` order:
`_set_hub_column_widths` (excel.py ~line 2120) sets the shared hub-tab column
widths and widens the contiguous physical band `6 + ticker_shift .. 12 +
ticker_shift` to width 14, with a comment naming it `Std Dev .. Market
Correlation` - i.e. the metric columns under the *old* order. The band is
positional, not metric-keyed, so after the reorder Market Correlation (moves to
index 13) and Ulcer Index (index 14) would fall out of the widened band and
render at Excel's default width. That is a formatting regression, so the earlier
draft's claim that nothing else depends on the column positions was wrong.

Fix (decided with the owner): widen the **full metric span uniformly** rather
than slide a fixed-width band. Extend the widened range to `6 + ticker_shift ..
14 + ticker_shift` so every trailing stat column (Max Drawdown through Ulcer
Index) gets width 14; CAGR at index 5 already gets width 14 from the preceding
`5 + ticker_shift` call, so all ten metric columns end up uniform. Update the
stale comment to describe the summary stat band rather than specific old-order
labels. The annual and monthly hub tables occupy only the low columns (through
~col 6), so extending the band to col 14 affects the summary table only and does
not disturb them. Net effect vs today: Ulcer Index and UPI go from default to the
same readable width as their sibling stats - a strict improvement, and the reason
this stays faithful to the pure-reorder intent (uniform, order-independent
widths) rather than reproducing an arbitrary interleaved band.

No `docs/DECISIONS.md` entry is superseded. This aligns `--excel-results` with the
ordering decision #125 already recorded; it does not introduce a new architectural
decision.

## Tests

Existing coverage in `tests/presentation/test_excel.py`:
- `TestBuildSummaryRow::test_expected_keys` (line ~581) checks key **membership**
  with `assert key in row`, and its `expected` list is itself incomplete (it omits
  `Ulcer Index` and `UPI`). It is order-independent, cannot detect a missing or
  extra key, and is NOT a sufficient key-set guard. Because rendering uses
  `row_dict.get(col_name)` (excel.py ~line 1686), a missing key writes a blank
  cell silently rather than erroring, so a weak key test hides a real defect.
  Strengthen or replace this per the two additions below; do not lean on it as-is.

Add (mirroring the `_BATCH_SUMMARY_COLS == expected` order test at line ~2621):
- **Header order guard.** Assert `_SUMMARY_COLS == <the exact canonical list
  above>`. Import `_SUMMARY_COLS` alongside the existing `_BATCH_SUMMARY_COLS`
  import (test_excel.py line ~79). Also assert the four-metric lead block is
  contiguous and in order, e.g. `_SUMMARY_COLS[cagr_idx : upi_idx + 1] == ["CAGR",
  "Max Drawdown", "Sortino", "UPI"]` where the indices come from `.index(...)`.
- **Exact row key-set guard (review #1 finding, accepted).** Assert the keys of
  the `build_summary_row` return dict equal `_SUMMARY_COLS` **exactly** - same set
  AND same order - `list(build_summary_row(...).keys()) == _SUMMARY_COLS`. This is
  the guard `.get()`-based rendering needs: it catches a missing key (silent blank
  cell) and an extra/misnamed key, which membership cannot. This subsumes the weak
  `test_expected_keys`; either replace that test with this exact assertion or fix
  its `expected` list to the full canonical set and keep this exact test as the
  primary guard.

Acceptance criteria:
- `_SUMMARY_COLS` equals the canonical list; metric block leads CAGR, Max
  Drawdown, Sortino, UPI, then Std Dev, Best Year, Worst Year, Sharpe, Market
  Correlation, Ulcer Index.
- `list(build_summary_row(...).keys()) == _SUMMARY_COLS` exactly (no key added,
  removed, or misordered); verified by the new exact key-set test, not by the old
  membership test.
- The union of the three classification frozensets still covers every metric
  column; no metric renders unformatted or with the wrong format.
- `_set_hub_column_widths` widens all summary stat columns (CAGR through Ulcer
  Index) to width 14 for both `ticker_shift == 0` and `ticker_shift == 1`; no
  summary stat column reverts to default width. The stale positional comment is
  updated.
- Full suite green; a real `tassall <MODEL> --excel-results` run produces a
  Performance Summary whose metric columns are in the canonical order and whose
  stat columns are uniformly widened.

## Constraints

- Reorder only: no change to metric values, number formatting, or precision. The
  one deliberate formatting adjustment is the uniform stat-column width in
  `_set_hub_column_widths` (Design), which widens Ulcer Index and UPI to match
  their siblings - no other width or format changes.
- xenon gate holds trivially (no new branching); max-absolute B, cyclomatic
  complexity <= 10.
- ruff format, ruff check, mypy src/ all clean.

## Docs

- `docs/layers/presentation.md`: if it documents the Performance Summary column
  order, update it to the canonical order; otherwise no change. Verify while
  implementing.
- No `docs/DECISIONS.md` entry (no new architectural decision; #125's decision is
  merely being applied to the missed sink).

## Files

- `src/tassall/presentation/excel.py` - reorder `_SUMMARY_COLS` and the
  `build_summary_row` dict; extend the `_set_hub_column_widths` widened band to
  `6 + ticker_shift .. 14 + ticker_shift` and update its comment.
- `tests/presentation/test_excel.py` - add the header-order regression test and
  the exact row key-set test; add `_SUMMARY_COLS` to imports; retire or fix the
  weak `test_expected_keys`.
- `docs/layers/presentation.md` - only if it pins the column order.

## Deferred

- Reconciling the `--excel-results` column **set** with the Run Summary superset
  (adding `Strategy / Status / Variant / Data Source` or `Real End Balance / Real
  CAGR`). Decided out of scope for #195; file a separate issue if wanted.
