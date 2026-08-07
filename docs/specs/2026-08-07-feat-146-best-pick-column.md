# Kickoff: `Best` recommended-pick column in the batch summary workbook

Issue: **#146**. Label: `feat`. Suggested branch: `feat/best-pick-column`.
**This PR closes #146.**

Read `docs/AGENTS.md` before touching any files.

---

## What this adds

One new column, **`Best`**, in the batch summary workbook
(`write_batch_summary`, `src/tassall/presentation/excel.py`). It surfaces the
band-then-UPI recommended pick that Matt currently applies by hand via an Excel
formula: a variant is the pick when its CAGR is within a fixed band of the
batch-max CAGR **and** it holds the highest UPI among the in-band variants.

The column is emitted as a **live Excel table formula**, not a computed value.
Excel evaluates it on open. This is the whole point of the approach: it keeps
the Presentation layer genuinely zero-compute (we write a formula *string*, no
cross-run arithmetic happens in Python), so **no Analytics change and no new
batch-level computation seam are introduced**. The band-then-UPI rule stays a
cross-run comparison, but Excel owns the comparison.

Scope is the **Excel batch summary only**. The console/CSV run summary
(`_print_summary_block`, `_SUMMARY_HEADER` in `orchestrator.py`) is **not**
touched, same precedent as the Excel-only `Notes` column.

---

## The column

- Header: `Best`. Position: **between `Status` and `Variant`**, i.e. inserted
  at index 3 of `_BATCH_SUMMARY_COLS`, so `Best` becomes Excel column **D** and
  everything from `Variant` onward shifts right by one.
- Width: **7**.
- Alignment: **centered** (reads as a pointer).
- Per-row cell content: the formula below for successful rows; **blank** for
  failed rows.

### The formula (exact)

Matt's manual formula:

```
=IF(AND([@CAGR]>=MAX([CAGR])-0.003, [@UPI]=MAXIFS([UPI],[CAGR],">="&(MAX([CAGR])-0.003))), ">>>>", "    ")
```

Emitted form (whitespace removed, `_xlfn.` prefix added, band interpolated from
a constant, blank-row exclusion added to `MAXIFS`):

```
=IF(AND([@CAGR]>=MAX([CAGR])-0.003,[@UPI]=_xlfn.MAXIFS([UPI],[CAGR],">="&(MAX([CAGR])-0.003),[CAGR],"<>",[UPI],"<>")),">>>>","    ")
```

Three required deviations from the pasted form, all mechanical:

1. **`_xlfn.MAXIFS`**: `MAXIFS` is a post-2007 "future function." xlsxwriter
   requires the `_xlfn.` prefix on such functions or Excel opens the cell as
   `#NAME?`. `IF`/`AND`/`MAX` are pre-2007 and stay bare.
2. **`0.003` comes from a module constant** interpolated into the string, not a
   hand-typed literal (see `_BATCH_PICK_BAND` below). The value in the emitted
   cell is still the plain literal `0.003`, so Matt can retune any single cell
   in Excel by hand exactly as before; the constant only sets the emitted
   default in one place.
3. **Blank-row exclusion in `MAXIFS`**: the two extra criteria pairs
   `[CAGR],"<>",[UPI],"<>"` ("CAGR not blank, UPI not blank") keep failed runs
   out of the UPI-max population. Failed rows sit in the same table with blank
   CAGR/UPI cells; `MAX([CAGR])` already ignores blanks, but a `MAXIFS`
   `">="&threshold` criterion coerces a blank cell to `0`. Without the exclusion,
   a batch that contains a failed run **and** whose best CAGR is negative (so all
   UPIs are negative) would let the blank failed-row UPI (0) become the effective
   max, and nothing would be flagged. The exclusion fixes that while leaving
   single-row selection and exact-UPI ties unchanged. The outer condition stays
   identical to Matt's hand formula (no `[@CAGR]<>""` guards are added, since
   failed rows never receive the formula in the first place).

The formula is **identical for every data row**: `[@CAGR]` / `[@UPI]` are
"this row" structured references and `[CAGR]` / `[UPI]` scan the whole column,
so it is sort-independent and needs no per-row data.

Structured references resolve because the batch summary is a named Excel Table
(`tbl_batch_summary`) whose column headers are exactly `CAGR` and `UPI`. The
short unqualified `[@CAGR]` "this row" form is valid inside the table and was
confirmed to round-trip unchanged through xlsxwriter 3.2.9 and openpyxl 3.1.5;
the explicit `tbl_batch_summary[[#This Row],[CAGR]]` form is unnecessary.

**Excel compatibility:** evaluating `Best` requires Excel 2019 or Microsoft 365
(the version floor for `MAXIFS`). The `_xlfn.` prefix makes the OOXML formula
valid but does not backport `MAXIFS` to older Excel.

---

## Decisions locked (from the design discussion)

- **Failed rows:** `Best` is blank (not the formula). Failed rows have no
  CAGR/UPI; a formula there would only ever evaluate to the blank branch, so
  emit nothing. Blank failed-row cells are also excluded from the `MAXIFS`
  population (deviation 3 above).
- **Band lives in one place:** module constant `_BATCH_PICK_BAND = 0.003`
  interpolated into the formula. Not a `tassall.toml` value and not a CLI flag
  this PR; those remain open in #146's "band source" question and are **out of
  scope** here.
- **Screen metric:** UPI only. Max-DD alternative is out of scope.
- **Trivial batches accepted:** a one-row summary (or single-model run, since
  the summary is written whenever `--excel-summary` is set) will flag itself
  `>>>>`, because `MAX([CAGR])` is its own CAGR. This is acceptable and needs no
  suppression.
- **Ties accepted:** if two in-band rows share the exact top UPI, both show
  `>>>>`. Acceptable; exact float ties are rare and showing both is defensible.

---

## Implementation, `src/tassall/presentation/excel.py`

This is the only source file with behavioural change. Keep every function at
xenon rank B or better.

### 1. Constants (near the batch-summary layout block, ~line 240-309)

```python
# Recommended-pick band (issue #146): a variant qualifies when its CAGR is
# within this many decimal points of the batch-max CAGR. 0.003 = 0.30pp.
# Emitted as a literal into the Best-column formula; retune a single cell in
# Excel or change this default in one place.
_BATCH_PICK_BAND: float = 0.003

# Best-column marks. The non-pick value is 4 spaces so the column reads quiet
# rather than empty.
_BATCH_PICK_MARK = ">>>>"
_BATCH_PICK_BLANK = "    "
```

### 2. Insert `Best` into `_BATCH_SUMMARY_COLS` at index 3

```python
_BATCH_SUMMARY_COLS = [
    "Model",
    "Strategy",
    "Status",
    "Best",        # <-- new, between Status and Variant
    "Variant",
    "Start Date",
    ...
]
```

`Best` must **not** be added to `_BATCH_PCT_COLS`, `_BATCH_CURR_COLS`,
`_BATCH_RATIO_COLS`, or `_BATCH_CF_DIRECTIONS`; it is a text/formula column
with no number format and no colour scale.

Cell writing (`_write_batch_cell`, enumerated over `_BATCH_SUMMARY_COLS`) and
conditional formatting (`_write_batch_cf`, which resolves column letters via
`_BATCH_SUMMARY_COLS.index(name)`) are both **name-based**, so they absorb the
insertion automatically. Header writing, row writing, and table bounds are
likewise dynamic. Do not touch their logic. The only index-hardcoded production
site is the `set_column` width block (step 5).

### 3. A centered text style in `_make_styles`

Add one plain centered format (there is no existing plain-centered text style;
`header_c` is bold, `month_pct` is a percent format):

```python
s["center"] = _fmt(align="center")
```

### 4. Write the `Best` cell in the `write_batch_summary` row loop

In the `for row_offset, r in enumerate(ordered):` loop, special-case the `Best`
column *before* the generic `_write_batch_cell` dispatch so the formula never
routes through the value-typed writer. Cleanest shape: keep the existing
`for col_idx, col_name in enumerate(_BATCH_SUMMARY_COLS):` loop and branch:

```python
for col_idx, col_name in enumerate(_BATCH_SUMMARY_COLS):
    if col_name == "Best":
        _write_best_cell(ws, excel_row, col_idx, r.failed, styles)
        continue
    val = values.get(col_name)
    _write_batch_cell(ws, excel_row, col_idx, col_name, val, r.failed, styles)
```

Do **not** add a `"Best"` entry to either `values` dict; the formula is not a
record field.

New helper (module-level, alongside `_write_batch_cell`):

```python
def _write_best_cell(
    ws: Any, row: int, col: int, failed: bool, styles: dict[str, Any]
) -> None:
    """Write the Best column: a live band-then-UPI pick formula, or blank for
    failed rows. Presentation stays zero-compute; Excel evaluates on open."""
    if failed:
        ws.write_blank(row, col, None, styles["center"])
        return
    formula = (
        f'=IF(AND([@CAGR]>=MAX([CAGR])-{_BATCH_PICK_BAND},'
        f'[@UPI]=_xlfn.MAXIFS([UPI],[CAGR],'
        f'">="&(MAX([CAGR])-{_BATCH_PICK_BAND}),[CAGR],"<>",[UPI],"<>"))),'
        f'"{_BATCH_PICK_MARK}","{_BATCH_PICK_BLANK}")'
    )
    ws.write_formula(row, col, formula, styles["center"], _BATCH_PICK_BLANK)
```

The trailing `_BATCH_PICK_BLANK` is the cached result; before Excel's first
recalc the cell shows spaces rather than a `0` flash. (Confirmed: openpyxl
`data_only=True` reads the cached value back as exactly four spaces.)

### 5. Renumber the `set_column` width block

`Best` at index 3 (width 7) shifts every column after it right by one. Replace
the current block with:

```python
ws.set_column(0, 0, 24)   # Model
ws.set_column(1, 2, 12)   # Strategy, Status
ws.set_column(3, 3, 7)    # Best
ws.set_column(4, 4, 20)   # Variant
ws.set_column(5, 6, 12)   # Start Date, End Date
ws.set_column(7, 12, 14)  # Initial Balance .. UPI
ws.set_column(13, 13, 12) # Data Source
ws.set_column(14, 21, 14) # Stdev .. Real CAGR
ws.set_column(22, 22, 60) # Notes
```

### 6. Update the `write_batch_summary` docstring

The current docstring says "Zero computation, every cell comes directly from a
RunSummaryRecord field." That is no longer literally true. Amend it: record-backed
cells remain direct projections of a `RunSummaryRecord` field, while `Best` is a
formula *string* that Excel evaluates on open; no cross-run arithmetic is
performed in Python, so the layer's zero-compute contract still holds.

### No change to

`contracts.py` / `RunSummaryRecord` (no new field; the formula reads existing
CAGR/UPI cells), `orchestrator.py` (`_build_summary_record`,
`_print_summary_block`, `_SUMMARY_HEADER` all unchanged), the per-run workbook
(`ExcelPresenter`, `_SUMMARY_COLS`), and every non-presentation layer.

---

## Docs

- **`docs/layers/presentation.md`**: the "Product 2, Batch Summary Workbook"
  section (~lines 175-186). Update the column count **22 -> 23** and the column
  enumeration to include `Best` between `Status` and `Variant`. Update the
  positional prose: `Status` is column C, **`Best` is column D**, and the
  contiguous copy-paste block from `Variant` through `UPI` is now **E:M** (was
  D:L). Note that `Best` is an Excel-only, formula-driven column (live
  band-then-UPI pick), that it carries no colour scale, and that the console
  block therefore has **21 columns versus 23** in the workbook (was 21 vs 22).
  Also update the console-block paragraph (~lines 262-267) "21 CLI columns
  versus 22" -> "versus 23".
- **`docs/USAGE.md`**: in the `--excel-summary` material (the flag table row at
  ~line 418 and the summary-workbook description around lines 99-137), add a
  short note that the batch summary includes a `Best` column flagging the
  recommended pick: the highest-UPI variant whose CAGR is within
  `_BATCH_PICK_BAND` (0.30pp) of the batch-max CAGR, computed live as an Excel
  formula so it recalculates when CAGR or UPI values are edited. Be precise about
  filtering: hiding rows with a table filter does **not** change the pick
  population, because `MAX`/`MAXIFS` still see filtered-out rows (only
  `SUBTOTAL`/`AGGREGATE` would exclude them). State that the band is currently
  fixed at 0.30pp (tuning via config/flag is not yet wired) and that evaluating
  the column needs Excel 2019 or Microsoft 365.
- **`docs/DECISIONS.md`**: newest-first addendum (no Status field): the batch
  summary gains a `Best` recommended-pick column implemented as a live Excel
  table formula (band-then-UPI: in-band on CAGR within 0.30pp of the max, then
  top UPI), chosen specifically so the cross-run selection is computed by Excel
  and Presentation stays zero-compute, with no Analytics or batch-computation
  seam added. `MAXIFS` excludes blank (failed-run) rows so an all-negative-CAGR
  batch with a failure still picks correctly. Band is a module constant
  (`_BATCH_PICK_BAND`); config/flag tuning and a Max-DD screen alternative are
  deferred (still open in #146). Closes #146.

**`MODEL-CONFIG.md` is deferred:** issue #146 lists it as a "planned"
document and it does not exist in `docs/` yet. Do not create it here; the
fold-in happens when that doc is authored. (Leaving a line in the open-threads
memory is a workflow note, not part of this PR.)

Keep the em-dash-free house style throughout (plain hyphens, not `—`).

---

## Tests, `tests/presentation/test_excel.py`

Existing batch-summary tests round-trip the written workbook with `openpyxl`
(`openpyxl.load_workbook(path)`); reuse that mechanism. To read the formula
string, load **without** `data_only` (default), so `cell.value` is the formula
text; `data_only=True` returns only the cached result. (Both behaviours were
confirmed against openpyxl 3.1.5: default load returns the exact formula
including `_xlfn.MAXIFS` and the short structured refs; `data_only=True` returns
the four-space cached value.)

Add / update:

- **Column presence and order:** `Best` is at index 3 of `_BATCH_SUMMARY_COLS`,
  immediately after `Status` and before `Variant`. Update any test that
  enumerates the full expected column list or asserts a column count (22 -> 23),
  including the column-order test around lines 2023-2072. Tests that locate a
  column via `_BATCH_SUMMARY_COLS.index(...)` need no change (the copy-paste
  contiguity assertion locates `Variant` and `UPI` by name and stays valid).
- **Shift existing positional assertions** (these hardcode absolute column
  indices/letters and must move; adjust if a test name differs on inspection):
  - `test_row_values_come_from_record_fields`: Variant 3 -> 4, Start/End 4/5 ->
    5/6, balances 6/7 -> 7/8, Data Source 12 -> 13.
  - `test_benchmark_shortfall_date_keeps_static_bad_format`: `E2` -> `F2`;
    excluded date cells `E2`/`F2` -> `F2`/`G2`.
  - `test_formula_like_notes_are_literal_strings`: `V2` -> `W2`.
  - `test_failed_record_writes_identity_and_error_only`: Start Date 4 -> 5,
    Data Source 12 -> 13.
  - `TestBatchSummaryShortfallHighlight`: `_COL_START`/`_COL_END` 5/6 -> 6/7.
- **Update existing width-test ranges** for the inserted column: Best D,
  Variant E, dates F:G, Initial Balance through UPI H:M, Data Source N,
  remaining metrics O:V, Notes W.
- **Formula on a successful row:** the `Best` cell value is a formula string.
  Assert on robust substrings rather than exact full-string equality: it
  contains `_xlfn.MAXIFS`, `MAX([CAGR])-0.003`, `[@CAGR]`, `[@UPI]`,
  the blank-exclusion fragments `[CAGR],"<>"` and `[UPI],"<>"`, `>>>>`, and the
  4-space blank. Assert the band literal is `0.003` (i.e. `_BATCH_PICK_BAND` was
  interpolated).
- **Blank on a failed row:** a failed `RunSummaryRecord` yields an empty `Best`
  cell (no formula, no text).
- **Width:** `set_column` configures `Best` with width 7. Follow the existing
  round-trip convention and assert its openpyxl width is **greater than 7**
  (xlsxwriter width 7 round-trips as ~7.71, not exactly 7), not equal to 7.
- **No colour scale / number format on `Best`:** confirm `Best` is absent from
  `_BATCH_CF_DIRECTIONS`, `_BATCH_PCT_COLS`, `_BATCH_CURR_COLS`, and
  `_BATCH_RATIO_COLS` (a simple membership assertion guards against a future
  accidental add).
- **Empty-records path:** `write_batch_summary([], ...)` still writes a valid
  workbook (the pad row carries no `Best` formula and does not raise).

Full suite green before and after: `python -m pytest tests/ -v`.

---

## CI gate (run locally before pushing)

This is a code change, so run the full gate set before opening the PR:

```powershell
python -m pytest tests/ -v
python -m xenon --max-absolute B --max-modules B --max-average A src/
python -m ruff format --check .
python -m ruff check .
python -m mypy src/
```

The xenon budget is **max-absolute B, CC <= 10**. `_write_best_cell` is a small
two-branch helper (rank A); the modified `write_batch_summary` loop stays at
rank A. Do not let a refactor push either past B; the branch already factors
cleanly into the helper, so keep the loop body thin.

---

## Out of scope

- Console/CSV run-summary changes (`_print_summary_block`, `_SUMMARY_HEADER`);
  Excel-only, like `Notes`.
- Band source as `tassall.toml` config or a `--pick-band` CLI flag; deferred,
  still open in #146.
- A Max-DD (or any non-UPI) screen alternative; UPI only this PR.
- Any `Score`/sortable-rank column; only the `Best` flag column.
- Creating `MODEL-CONFIG.md`.
- Any `RunSummaryRecord` field, Analytics change, per-run workbook change, or
  batch-level Python computation; the whole point is that Excel computes the
  pick.

## Files

- **Modify:** `src/tassall/presentation/excel.py`,
  `tests/presentation/test_excel.py`, `docs/layers/presentation.md`,
  `docs/USAGE.md`, `docs/DECISIONS.md`
- **Leave alone:** `src/tassall/contracts.py`, `src/tassall/orchestrator.py`,
  the per-run `ExcelPresenter` path, and all non-presentation layers.

## Working-tree note for the implementer

`main` is level with `origin/main`, but the working tree currently has
**unrelated** uncommitted edits (`configs/adm.ini`, `configs/tdm.ini`,
`docs/notes.md`, plus an Excel lock temp file). Cut `feat/best-pick-column`
from clean `main` and keep those out of this PR; commit only the five files
listed above.
