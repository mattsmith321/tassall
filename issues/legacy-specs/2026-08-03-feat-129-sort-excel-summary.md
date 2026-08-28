# feat: sort the batch Excel Summary sheet by Final Balance

**Type:** Feature (presentation-only; changes the initial row order of the
batch summary workbook. No metric, contract, or layer-boundary change.)
**Issue:** #129
**Status of this spec:** v3, GO after two Codex spec-review rounds (2026-08-03).
**Files:** `src/tassall/presentation/excel.py` (`write_batch_summary` + one new
module constant), plus `docs/layers/presentation.md` and
`tests/presentation/test_excel.py`.

---

## Scope

**In scope**
- Pre-sort the batch summary sheet rows by Final Balance in `write_batch_summary`.
- One module constant for the sort direction (default ascending).
- Tests for order, direction, non-mutation of the shared list, failed-run and
  NaN handling.
- Sync `docs/layers/presentation.md` (Product 2 note + the two stale lines the
  change touches).

**Out of scope**
- The CLI stdout run summary (`_print_summary_block`) — stays in run order
  (issue requirement).
- Any metric, contract, orchestrator, or layer-boundary change.

**Explicitly deferred**
- A visible sort-arrow **indicator** on the Final Balance header. Requires
  writing a Table `sortState`, which xlsxwriter cannot emit; producing it would
  mean post-processing the finished `.xlsx` with openpyxl purely for cosmetics.
  Deferred — pre-sorting already removes the manual-sort / save-prompt pain.
- A general sort-**column** selector. This feature sorts one fixed column
  (Final Balance); no column-→-field indirection is built.

---

## Problem

The `--excel-summary` batch sheet (`write_batch_summary`, `excel.py:2824`)
writes one row per `RunSummaryRecord` in **run order** (the order the
orchestrator executed the models). Every time it auto-opens, the first thing
the user does is sort it by **Final Balance ascending** to scan results from
worst to best as they scroll down. That manual sort dirties the workbook, so
closing it triggers an unnecessary "save changes?" prompt.

Goal: have the file **open already sorted ascending by Final Balance** so no
manual sort — and therefore no save prompt — is needed.

Explicit non-goal (from the issue): the **CLI stdout run summary**
(`_print_summary_block`) must stay in run order. It is untouched.

---

## Key finding — why the sort is done in Python, not "on the Table"

The natural instinct is to have Excel own the sort (as the user does manually),
so the column shows its sort-arrow indicator. That is **not achievable** here,
for two independent reasons:

1. **Excel never re-sorts a Table's data on file open.** Table rows are static
   cells. The user's manual sort only "sticks" because the sort *action* itself
   physically reorders the cells (and records a `sortState` marker). Opening a
   file never replays a sort. So regardless of approach, the rows must already
   be in the desired order when written.
2. **xlsxwriter cannot emit `sortState`.** Confirmed against the installed
   xlsxwriter 3.2.9: `Worksheet.add_table` has no sort option and the package
   contains no `sortState` support anywhere. So it cannot even produce the
   cosmetic sort-arrow indicator on the column header.

Conclusion: **pre-sort the rows in Python before writing them.** This fully
solves the stated pain (file opens sorted → no manual sort → no dirty workbook
→ no save prompt). The only thing pre-sorting cannot provide is the cosmetic
sort-arrow indicator on the Final Balance header; producing that would require
post-processing the finished `.xlsx` with a second library (openpyxl) purely
for metadata, which is out of scope for this feature.

---

## Design decisions

### D1 — Pre-sort the rows in Python

Sort the records by Final Balance before the write loop. See Key finding for
why an Excel-side sort is not an option.

### D2 — Ascending by Final Balance, with direction as a single module constant

Default order is **ascending** (lowest Final Balance at top, highest at bottom) —
the user scans downward and wants to reach the winners last. The direction lives
in one module-level constant so the preference can be flipped in one place, and
only the direction is configurable (the sort column is fixed — see Scope →
deferred):

```python
# Initial row order of the batch summary sheet (issue #129), sorted by Final
# Balance (RunSummaryRecord.end_balance). Excel does not re-sort a Table on open
# and xlsxwriter cannot emit a sortState indicator, so the rows are pre-sorted
# here. Flip to False to reverse (highest Final Balance on top).
_BATCH_SORT_ASCENDING = True
```

No `_BATCH_SORT_COLUMN` constant: the sort key hard-codes `end_balance`, so a
column-label constant would be misleading configuration that does not actually
drive field selection (Codex review #3). The field is named in the comment
instead.

### D3 — Sort a local copy; do not mutate the shared list; no special-casing of failed runs

`write_batch_summary` receives the same `summary_records` list the orchestrator
also feeds to the stdout printer. Sort a **local copy**
(`sorted(records, ...)`), never in place, so the run-order stdout output
(`_print_summary_block`) is provably unaffected.

Per the issue ("let the results fall where they do"), failed runs get **no**
special handling. Their `end_balance` is `0.0` (`orchestrator.py:607` sets it on
failure), so with positive success balances they sort toward the **low end** —
which in the default ascending order means near the **top**. Their Final Balance
*cell* still renders blank (failed rows write only identity/error columns,
`excel.py:2866`), so the spec makes **no promise about first/last position** —
they simply participate with `0.0`.

The sort key guards against a non-finite `end_balance` defensively. `end_balance`
is a plain float not enforced finite, and success values come straight from
`portfolio_value.iloc[-1]` (`orchestrator.py:882`); the writer already treats
non-finite metric values as blanks (`excel.py:725`), so a NaN is possible in
principle and plain `sorted` on NaN is input-order-dependent. **Bake the
direction into the key and omit `reverse=`** — this is the fix for the review's
blocking finding (#1): a `(not finite, value)` tuple combined with `reverse=True`
would reverse the whole tuple and float NaN to the **top** in descending mode.
Instead:

```python
def _sort_key(r: RunSummaryRecord) -> tuple[bool, float]:
    value = r.end_balance
    finite = math.isfinite(value)
    return (not finite, value if _BATCH_SORT_ASCENDING else -value)

ordered = sorted(records, key=_sort_key)   # no reverse=
```

`not finite` is `False` for real values and `True` for NaN, so NaN sorts **last
in both directions**. Negating `value` in descending mode reverses only the
finite block. `sorted` is stable, so equal Final Balances preserve run order
(intended — ties fall back to execution order).

### D4 — No sort-arrow indicator

Skip the cosmetic column indicator (see Key finding). If the indicator is later
missed, it is an isolated follow-up (openpyxl post-pass) that does not change
row order or behavior.

---

## The change (`excel.py`)

1. **Add the constant** `_BATCH_SORT_ASCENDING` in the batch-summary layout
   constants block (near `_BATCH_SUMMARY_COLS`, ~`excel.py:245`), with the
   explaining comment from D2. Add the `_sort_key` helper (D3) near the other
   batch helpers.
2. **In `write_batch_summary`**, immediately after the docstring / before the
   `hdr_row` write loop, replace iteration over `records` with iteration over a
   locally sorted copy:

   ```python
   ordered = sorted(records, key=_sort_key)   # direction baked into the key
   ```

   Use `ordered` in the `enumerate(...)` write loop **and** for `len(records)` /
   the padding and the `_write_batch_cf(ws, ordered, ...)` call, so table extent
   and CF ranges stay consistent. (Both only depend on the count and column
   positions, but passing `ordered` keeps a single source of row order.)
3. No other changes: `_write_batch_cell`, `_write_batch_cf`, the color scales,
   column widths, filename, and the empty-batch padding are all order- or
   count-only and need no edits.

`math` is already imported in `excel.py`.

---

## Considerations / impact

- **stdout run summary unchanged** — sorting a local copy leaves the shared
  `summary_records` list untouched; `_print_summary_block` still prints run
  order. A test pins this.
- **Conditional formatting unchanged** — the batch 3-color scales and the
  benchmark identity highlight are column-range / per-row-formula based and
  order-independent.
- **Failed runs** — participate with `0.0`, so in ascending order they land near
  the top (low end); their Final Balance cell is blank. No position is promised.
  The NaN guard only affects the pathological non-finite case.
- **Empty batch** — `sorted([])` is `[]`; the existing one-row table padding is
  unaffected.
- **Complexity** — `write_batch_summary` gains one `sorted(...)` line and a tiny
  key helper; xenon must stay ≤ rank B (CC ≤ 10).

---

## Tests (`tests/presentation/test_excel.py`)

Round-trip with openpyxl (matching the existing batch tests), reading the Final
Balance column down the data rows.

**Helper prerequisite.** `_make_summary_record`
(`tests/presentation/test_excel.py:1721`) does not currently accept an
`end_balance` argument (it hard-codes `45_000.0`), yet every ordering test below
needs custom balances. Extend the helper with a keyword parameter
`end_balance: float = 45_000.0` and use it in the `RunSummaryRecord(...)` call.
(The default keeps all existing callers unchanged.) This is cleaner than
`dataclasses.replace` at each call site given how many new tests need it.

1. **Rows sorted ascending by Final Balance** — build ≥3 records with
   deliberately out-of-order `end_balance` values; assert the Final Balance
   column in the written sheet is non-decreasing top-to-bottom, and that the
   model-name order differs from the input (proves a real re-order occurred).
2. **Direction is constant-driven** — set `_BATCH_SORT_ASCENDING` False (patch
   the module attribute) and assert the column comes out non-increasing.
3. **NaN placement in both directions (parametrized asc/desc)** — include a
   record with `end_balance = float("nan")` among finite records and assert:
   (a) the finite records are in the exact expected order for the direction,
   (b) the NaN record is **last** in *both* ascending and descending, and
   (c) no exception is raised. This pins the review's blocking finding (#1).
4. **Input list not mutated** — capture the input records' order (e.g. their
   `model_name` sequence) before the call and assert it is unchanged after, so
   the stdout path is provably undisturbed. (This alone protects stdout ordering;
   a separate CLI-output test is optional.)
5. **Failed run placement** — a failed record among successful ones sorts by its
   `0.0` and does not raise; the sheet still writes its identity + error columns.
   Pass `end_balance=0.0` explicitly (via the extended helper); the `failed=True`
   default stays `45_000.0`, which would not exercise the `0.0` case.
6. **Equal balances preserve run order** — two records with identical
   `end_balance` keep their input order in the sheet (stable-sort guarantee).
7. **Full suite + xenon** — `python -m pytest tests/ -v` green; xenon ≤ rank B.

---

## Verification

```powershell
python -m pytest tests/ -v

# Batch summary now opens pre-sorted ascending by Final Balance.
# Use a SCOPED batch — never bare `--all`, which scans configs/private
# (cli.py:1150, model_store.py:88). configs/test holds public test models:
tassall --all --config-dir configs/test --excel-summary
# Expect: the Summary sheet's rows ascend by Final Balance with no manual sort;
# closing without touching it produces no "save changes?" prompt.
```

---

## Docs to update (same session)

- **`docs/layers/presentation.md`**
  - Product 2 (Batch Summary Workbook, ~line 155–166): note that rows are
    written pre-sorted ascending by Final Balance (constant
    `_BATCH_SORT_ASCENDING`), that Excel does not re-sort Tables on open so the
    order is set at write time, and that the CLI stdout run summary deliberately
    stays in run order.
  - Line ~183–184: the current statement "sorting/filtering remains an Excel
    action" now **conflicts** with the pre-sort — reword to say the initial row
    order is set at write time (pre-sorted by Final Balance) while the user may
    still re-sort/filter the Table in Excel afterward.
  - **Drive-by fix** (same file, ~line 253): the console-summary column count
    "19 CLI columns versus 20 in the batch workbook" is stale — the real counts
    are 21 (CLI, omits Notes) vs 22 (batch). Correct it while here. Not caused by
    this feature; fixed opportunistically per the keep-docs-in-sync rule.
- **`docs/DECISIONS.md`** — **not** warranted: this is a layer-level
  presentational ordering preference, not an architectural decision (Codex review
  concurs). Updating `presentation.md` is sufficient.

---

## Hard constraints

- Presentation computes nothing new — sorting existing records for display is
  ordering, not computation; no metric is derived here.
- `contracts.py`, layer boundaries, and registry keys untouched.
- CLI stdout run summary (`_print_summary_block`) row order untouched.

## Files to modify

- `src/tassall/presentation/excel.py` — `_BATCH_SORT_ASCENDING` constant +
  `_sort_key` helper + local pre-sort in `write_batch_summary`.
- `tests/presentation/test_excel.py` — extend `_make_summary_record` with an
  `end_balance` keyword param (default `45_000.0`); the tests above.
- `docs/layers/presentation.md` — Product 2 note + the two reworded/corrected
  lines (~183, ~253).

## Files to leave alone

- `orchestrator.py` (`run_batch`, `_print_summary_block`, `_build_summary_record`).
- `_write_batch_cell`, `_write_batch_cf`, the color-scale helpers, `contracts.py`.

---

## Open questions for review — resolved

1. **Sort-key form (D3).** RESOLVED — use the NaN-guarding `_sort_key` with the
   direction baked into the key and no `reverse=` (Codex #1/#2). `end_balance`
   is not enforced finite, so the guard is required to keep NaN out of the top
   slot; direction-in-key is required so descending mode does not float NaN up.
2. **DECISIONS.md addendum?** RESOLVED — skip; presentational preference, not
   architecture (Codex concurs). `presentation.md` update suffices.
