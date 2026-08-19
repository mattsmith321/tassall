# Align --excel-results Performance Summary metric order to the #125 Run Summary order (#195)

**Type:** fix - the `--excel-results` per-model Performance Summary table still uses the old PV-style metric order, disagreeing with the two sinks #125 already reordered.
**Files:** `src/tassall/presentation/excel.py`, `tests/presentation/test_excel.py`
**Branch:** fix/excel-results-metric-order  (this PR closes #195)
**Status:** draft v1 (pre-Codex-review)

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

No `docs/DECISIONS.md` entry is superseded. This aligns `--excel-results` with the
ordering decision #125 already recorded; it does not introduce a new architectural
decision.

## Tests

Existing coverage in `tests/presentation/test_excel.py`:
- `TestBuildSummaryRow::test_expected_keys` (line ~581) checks key **membership**
  with `assert key in row` - order-independent, so it neither breaks on nor
  guards the reorder. Leave its assertions as-is (still valid), but it is not the
  regression guard.

Add (mirroring the `_BATCH_SUMMARY_COLS == expected` order test at line ~2621):
- A test asserting `_SUMMARY_COLS == <the exact canonical list above>`. Import
  `_SUMMARY_COLS` alongside the existing `_BATCH_SUMMARY_COLS` import
  (test_excel.py line ~79). This is the regression guard that would have caught
  #195 and will catch future drift.
- Assert the four-metric lead block is contiguous and in order, e.g.
  `_SUMMARY_COLS.index("UPI") - _SUMMARY_COLS.index("CAGR") == 3` and
  `_SUMMARY_COLS[cagr_idx : upi_idx + 1] == ["CAGR", "Max Drawdown", "Sortino",
  "UPI"]`.

Acceptance criteria:
- `_SUMMARY_COLS` equals the canonical list; metric block leads CAGR, Max
  Drawdown, Sortino, UPI, then Std Dev, Best Year, Worst Year, Sharpe, Market
  Correlation, Ulcer Index.
- `build_summary_row` returns the same set of keys as before (no key added or
  removed), verified by the existing membership test staying green.
- The union of the three classification frozensets still covers every metric
  column; no metric renders unformatted or with the wrong format.
- Full suite green; a real `tassall <MODEL> --excel-results` run produces a
  Performance Summary whose metric columns are in the canonical order.

## Constraints

- Pure reorder: no change to metric values, precision, or formatting.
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
  `build_summary_row` dict.
- `tests/presentation/test_excel.py` - add the column-order regression test; add
  `_SUMMARY_COLS` to imports.
- `docs/layers/presentation.md` - only if it pins the column order.

## Deferred

- Reconciling the `--excel-results` column **set** with the Run Summary superset
  (adding `Strategy / Status / Variant / Data Source` or `Real End Balance / Real
  CAGR`). Decided out of scope for #195; file a separate issue if wanted.
