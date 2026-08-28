# mod: re-order Run Summary fields (workflow order, away from PV order)

**Type:** Modification (output column order for both Run Summary sinks; plus a
benchmark conditional-format scope change). No metric or contract-field change.
**Issue:** #125
**Status of this spec:** v3, GO after two Codex spec-review rounds (2026-08-03).
**Files:** `src/tassall/orchestrator.py` (`_SUMMARY_HEADER`,
`_print_summary_block`) and `src/tassall/presentation/excel.py`
(`_BATCH_SUMMARY_COLS`, the column-width block, `_write_batch_cf` benchmark
rule), plus `docs/layers/presentation.md`, `docs/DECISIONS.md`, and tests.

---

## Scope

**In scope**
- Re-order the Run Summary columns in **both** sinks (console CSV + batch Excel
  workbook) to the agreed workflow order.
- Change the `benchmark` conditional format from a multi-column identity-block
  highlight to a **single Status-cell** highlight (structurally identical to
  `excluded`, keeping the yellow/Neutral colour).
- Remap the index-based column-width block to the new positions.
- Update every order-asserting test and the docs.

**Out of scope**
- Dropping or renaming any column. Pure reorder (+ the benchmark CF scope
  change). The column *set* is unchanged: 22 in Excel, 21 on the console.
- Sorting (the #129 Final-Balance pre-sort is orthogonal and untouched).
- Any change to metric values, formatting precision, or color-scale directions.

**Explicitly deferred**
- Pruning columns nobody keys on (the softer risk stats). A separate exercise;
  this change keeps every column.

**Decision supersession**
- No existing `docs/DECISIONS.md` entry pins the PV column order (the original
  "mirror PV for cross-checking" choice was never recorded as an ADR), so
  nothing is superseded. A **new** newest-first entry records the principle
  that Run Summary order now serves the user's INI copy-paste workflow, not
  external-tool parity (see Docs; confirm in review).

---

## Problem

The Run Summary columns mirror PortfolioVisualizer's field order — chosen so
output lined up with PV for cross-checking. Day-to-day, the user copies a
specific block of columns out of the batch Excel workbook into model INI files
(`adm.ini` / `tdm.ini`), and those columns are **not contiguous** in PV order,
forcing repeated manual column-hiding on every session.

The copy-paste set is: **Variant, Start Date, End Date, Initial Balance, Final
Balance, CAGR, Max. Drawdown, Sortino Ratio, UPI**. In the new order these
become one contiguous block (Excel columns 4–12), so no hiding is ever needed.

---

## Design decisions

### D1 — The agreed order

**Excel batch workbook (`_BATCH_SUMMARY_COLS`, 22 columns, 0-based index):**

| idx | column | | idx | column |
|----|--------|-|----|--------|
| 0 | Model | | 11 | UPI |
| 1 | Strategy | | 12 | Data Source |
| 2 | Status | | 13 | Stdev |
| 3 | Variant | | 14 | Best Year |
| 4 | Start Date | | 15 | Worst Year |
| 5 | End Date | | 16 | Sharpe Ratio |
| 6 | Initial Balance | | 17 | US Mkt Correlation |
| 7 | Final Balance | | 18 | Ulcer Index |
| 8 | CAGR | | 19 | Real End Balance |
| 9 | Max. Drawdown | | 20 | Real CAGR |
| 10 | Sortino Ratio | | 21 | Notes |

**Console Run Summary (`_SUMMARY_HEADER`, 21 columns):** identical order with
**Notes omitted** (Notes is Excel-only; it is the last Excel column, so the
console list is the Excel list minus its tail).

Rationale: identity first (Model, Strategy, Status, Variant), then the
contiguous copy-paste block (Start Date → UPI). **Data Source is deliberately
moved out of the identity cluster to index 12**, immediately after the
copy-paste block, so it does not split that block. The remaining "interesting
but not keyed-on" stats trail, with the real (inflation-adjusted) pair last
before Notes.

### D2 — Benchmark highlight becomes a single Status-cell rule

Today `benchmark` rows get Neutral (yellow) fill across the contiguous identity
block Model:Variant; `excluded` rows get a single Status-cell Bad (red) fill.
Change `benchmark` to a **single Status-cell** rule, structurally identical to
`excluded` but keeping the **yellow (`cf_neutral`)** colour and the
`="benchmark"` predicate. Benchmark stays visually distinct from excluded (red)
by colour, not by span. This removes the identity-block span logic
(`identity_start`/`identity_end`) entirely — the reorder had already made that
block's PV-era rationale obsolete.

### D3 — Both sinks stay in lockstep; maps are name-keyed, widths are not

Console and Excel keep an identical order (minus Notes). The Excel
format/color-scale maps (`_BATCH_PCT_COLS`, `_BATCH_CURR_COLS`,
`_BATCH_RATIO_COLS`, `_BATCH_CF_DIRECTIONS`) and `_write_batch_cf` are already
**name-keyed** (they resolve column letters via
`_BATCH_SUMMARY_COLS.index(col_name)`), so they reorder themselves — no map
edits needed. The **only** index-hardcoded spot is the column-width block in
`write_batch_summary`, which must be remapped (D5).

### D4 — Failed console rows drop Data Source (agreed)

A failed run currently prints `Model, Strategy, Status, Data Source, Variant,
ERROR: <msg>` and stops. With Data Source moved to index 12 (right of the ERROR
insertion point at the Start Date slot), the failed console line becomes
`Model, Strategy, Status, Variant, ERROR: <msg>` — Data Source is dropped from
the short failed console line. It is still retained in the **Excel** failed row,
which writes by column name (`values` dict → per-name cell), so a non-empty
Data Source lands in its column 12 there regardless. (Note: an *empty* Data
Source string serialises as a blank cell — see Tests / Considerations.)

---

## The change

### orchestrator.py

**1. `_SUMMARY_HEADER`** → new 21-column order:

```python
_SUMMARY_HEADER = (
    "Model,Strategy,Status,Variant,Start Date,End Date,"
    "Initial Balance,Final Balance,"
    "CAGR,Max. Drawdown,Sortino Ratio,UPI,"
    "Data Source,Stdev,Best Year,Worst Year,"
    "Sharpe Ratio,US Mkt Correlation,Ulcer Index,Real End Balance,Real CAGR"
)
```

**2. `_print_summary_block`** — reorder both emitted lines to match:

- Success line (21 fields, new order):
  ```python
  f"{r.model_name},{r.strategy},{r.status},{r.variant},"
  f"{r.start_date},{r.end_date},"
  f"{r.start_balance:.0f},{r.end_balance:.0f},"
  f"{r.cagr:.4f},{r.max_drawdown:.4f},{r.sortino:.4f},{r.upi:.4f},"
  f"{r.data_source},"
  f"{r.stdev:.4f},{r.best_year:.4f},{r.worst_year:.4f},"
  f"{r.sharpe:.4f},{r.market_corr:.4f},{r.ulcer_index:.4f},"
  f"{_finite(r.real_end_balance, '.0f')},"
  f"{_finite(r.real_cagr, '.4f')}"
  ```
- Failed line (D4):
  ```python
  f"{r.model_name},{r.strategy},{r.status},{r.variant},"
  f"ERROR: {r.error_msg}"
  ```

### excel.py

**3. `_BATCH_SUMMARY_COLS`** → the 22-column D1 order (Notes last). The adjacent
comment ("all other columns preserve `_print_summary_block`'s order; Notes is
Excel-only") stays accurate since both move together.

**4. `_write_batch_cf`** — replace the benchmark identity-block rule (D2). Drop
`identity_start`/`identity_end`; apply the benchmark rule to the Status-column
range, mirroring the excluded rule:

```python
status_letter = _xl_col(_BATCH_SUMMARY_COLS.index("Status"))
status_range = f"{status_letter}{first_data}:{status_letter}{last_data}"
ws.conditional_format(
    status_range,
    {"type": "formula",
     "criteria": f'=${status_letter}{first_data}="benchmark"',
     "format": styles["cf_neutral"]},
)
ws.conditional_format(
    status_range,
    {"type": "formula",
     "criteria": f'=${status_letter}{first_data}="excluded"',
     "format": styles["cf_bad"]},
)
```

The direction-aware 3-color scale loop above is unchanged (name-keyed).

**5. Column-width block** in `write_batch_summary` — remap to the new positions:

```python
ws.set_column(0, 0, 24)   # Model
ws.set_column(1, 2, 12)   # Strategy, Status
ws.set_column(3, 3, 20)   # Variant
ws.set_column(4, 5, 12)   # Start Date, End Date
ws.set_column(6, 11, 14)  # Initial Balance .. UPI
ws.set_column(12, 12, 12) # Data Source
ws.set_column(13, 20, 14) # Stdev .. Real CAGR
ws.set_column(21, 21, 60) # Notes  (= len(_BATCH_SUMMARY_COLS) - 1)
```

No change to `_write_batch_cell`, the name-keyed maps, the empty-batch padding,
the #129 pre-sort, or the filename.

---

## Considerations / impact

- **Copy-paste block is contiguous** (Excel cols 4–12) — the core deliverable.
- **Name-keyed maps need no edits** — pct/curr/ratio sets and CF directions
  resolve by name; only the header list, widths, benchmark CF, and console
  f-strings change.
- **Failed Excel rows** now write Data Source into column 12 (mid-metrics)
  while surrounding metric cells are blank — cosmetic, name-based, correct. An
  *empty* Data Source ("") serialises to a blank cell (reads back as `None`),
  so the failed-row test should use a non-empty Data Source to exercise col 12.
- **Shortfall date marker unaffected** — the benchmark rule no longer spans the
  Start/End Date cells (it is Status-only now), so the red effective-window
  marker on those cells is inherently preserved (the old block explicitly
  excluded them; single-cell makes that automatic).
- **Complexity** — `_write_batch_cf` loses two locals and a branch (lower);
  xenon must stay ≤ rank B.

---

## Tests

Codex located several order-coupled assertions beyond the v1 list; all are
included below. Line numbers are current-tree references (may drift on edit).

**`tests/presentation/test_excel.py`**
- `test_column_order_matches_layout` (~2021) — update the hardcoded `expected`
  list to the D1 22-column order. **Also fold the contiguity guard in here**
  (per review): assert
  `_BATCH_SUMMARY_COLS.index("UPI") - _BATCH_SUMMARY_COLS.index("Variant") == 8`
  and that the in-between names are the agreed Variant..UPI sequence. (No
  separate contiguity test.)
- `test_row_values_come_from_record_fields` (~2063) — asserts specific
  `row[idx]` cells (e.g. Data Source at old index 3). Remap to new indices:
  Data Source → `row[12]`; Model/Strategy stay at 0/1; Status stays at 2;
  Variant moves 4→3. Update every hardcoded index it checks.
- `test_status_conditional_formatting_ranges_and_palettes` (~2228) — benchmark
  range is now the **Status cell only** (`C2:C3`, same as excluded), Neutral
  palette; remove the A:E identity-block assertions and the "F/G/H not in
  range" checks (now trivially true).
- `test_benchmark_shortfall_date_keeps_static_bad_format` (~2271) — Start/End
  Date moved F/G→E/F, so update: inspect `E2` (not `F2`) and assert the
  benchmark range excludes `E2`/`F2` (not `F2`/`G2`).
- `test_shifted_column_widths_and_notes_width` (~2111) — update the expected
  width ranges to the new positions. 1-based ranges (openpyxl column letters):
  `(1,1)=24`, `(2,3)=12`, `(4,4)=20`, `(5,6)=12`, `(7,12)=14`, `(13,13)=12`,
  `(14,21)=14`, `(22,22)=60`.
- `TestBatchSummaryShortfallHighlight` constants (~2498) — `_COL_START` /
  `_COL_END` change from `6`/`7` to **`5`/`6`** (1-based Start/End Date in the
  new order), and fix the accompanying comment. These constants drive three
  tests (`test_decorated_dates_highlighted`, `test_plain_dates_not_highlighted`,
  `test_failed_row_error_text_not_highlighted`) through ~line 2550; the
  failed-row ERROR now lands in the Start Date slot at 1-based col 5, so
  `_COL_START=5` covers it.
- `test_failed_record_writes_identity_and_error_only` (~2308) — ERROR is now at
  `row[4]` (Start Date F→E). Use a **non-empty** Data Source (keep the default
  `"PV"`, not `""`) and assert `row[12] == "PV"`; assert the blank metric cells
  by their specific new indices (5–11 and 13–20, ideally by column name) rather
  than one broad `row[7:-1] is None` slice.
- `test_failed_record_sorts_by_zero_and_writes_error` (~1960, from #129) — reads
  cells by header name (dict), so it is **reorder-safe**; confirm unchanged.

**`tests/test_orchestrator.py`**
- `test_successful_row_format` (~1031) — the hardcoded full success-row string
  is in the old order; rewrite it to the new field order.
- `test_failed_row_shows_error_and_stops` (~1040) — update
  `"BROKEN,,excluded,,,ERROR: boom"` (old: 5 identity fields incl. Data Source)
  to `"BROKEN,,excluded,,ERROR: boom"` (new: Model,Strategy,Status,Variant,ERROR
  — one fewer comma, Data Source dropped).
- `test_status_is_between_strategy_and_data_source_and_notes_are_omitted`
  (~1048) — the test name and body encode the old layout. **Rename** it (Status
  now sits between Strategy and Variant), update `"Model,Strategy,Status,Variant"`
  and the tail to `"Ulcer Index,Real End Balance,Real CAGR"` (UPI no longer
  precedes Real End Balance); keep the Notes-omitted assertions.
- Pre-hydration failed-row assertion (~1223, in the `_run_failing_batch`-based
  quiet-failure test) — verify/adjust any hardcoded failed-row console string to
  the new short failed line.

**Full suite + xenon:** `python -m pytest tests/ -v` green; xenon ≤ rank B.

---

## Verification

```powershell
python -m pytest tests/ -v

# Scoped batch (never bare --all; use the public test configs):
tassall --all --config-dir configs/test --excel-summary
# Console Run Summary header reads in the new order; open the workbook and
# confirm Variant..UPI (cols 4-12) are contiguous with nothing to hide, and a
# benchmark model's Status cell is a single yellow cell (not a yellow row band).
```

---

## Docs to update (same session)

- **`docs/layers/presentation.md`** — the batch-summary section:
  - Replace the current column-order description with the D1 order; note the
    copy-paste block (Variant..UPI) is contiguous and that Data Source sits
    after it.
  - Update the `benchmark` conditional-format bullet (~line 176-184): benchmark
    now highlights the **Status cell only** (yellow/Neutral), same scope as
    `excluded` (red/Bad) — drop the "contiguous identity block A:E" language.
  - **Reword every "Status … between Strategy and Data Source" phrasing** — the
    batch-workbook description (~line 166) and the console-summary line
    (~line 261) both assert this; Data Source has moved, so Status now sits
    between Strategy and Variant. `grep -n "Data Source" docs/layers/presentation.md`
    to catch all occurrences.
  - Column counts (21 console / 22 batch) are unchanged.
- **`src/tassall/orchestrator.py`** — `_print_summary_block` docstring
  (~line 925) currently describes the failed-row fields imprecisely. Reword to:
  failed rows emit Model, Strategy, Status, Variant, then `ERROR: <message>`,
  and the short row stops there (Data Source and all metric fields omitted).
- **`docs/DECISIONS.md`** — newest-first entry (no Status field, narrative
  supersession per the ADR conventions): Run Summary column order now follows
  the user's INI copy-paste workflow (contiguous Variant..UPI block) rather than
  PortfolioVisualizer parity; benchmark CF reduced to a single Status cell.
  There is **no prior ADR** to supersede (the PV-order choice was never
  recorded). `Refs #125.` (Confirm inclusion in review — this is a deliberate
  reversal of a cross-tool-parity stance, more than a cosmetic preference.)

---

## Hard constraints

- Presentation computes nothing new; both sinks share one order (minus Notes).
- `contracts.py` (`RunSummaryRecord` fields), layer boundaries, and registry
  keys untouched — only field *order in output* changes.
- `_build_summary_record` is unchanged (it populates fields by name).
- `xlsxwriter`-only in `src/`.

## Files to modify

- `src/tassall/orchestrator.py` — `_SUMMARY_HEADER`, both `_print_summary_block`
  emit lines, and the `_print_summary_block` failed-row docstring.
- `src/tassall/presentation/excel.py` — `_BATCH_SUMMARY_COLS`, `_write_batch_cf`
  benchmark rule, the column-width block.
- `tests/presentation/test_excel.py`, `tests/test_orchestrator.py` — the tests
  above.
- `docs/layers/presentation.md`, `docs/DECISIONS.md`.

## Files to leave alone

- `_build_summary_record`, `_write_batch_cell`, the name-keyed format/CF-direction
  maps, the #129 pre-sort, `contracts.py`.

---

## Open questions for review — resolved

1. **DECISIONS.md entry.** RESOLVED — include it, framed as a **new** decision
   (durable two-sink output-order policy driven by the INI copy-paste workflow),
   not a superseding addendum, since no prior ADR recorded the PV-parity choice
   (Codex).
2. **Failed-Excel-row blank assertion.** RESOLVED — use a non-empty Data Source
   (default `"PV"`), assert `row[12] == "PV"`, and enumerate the blank metric
   cells by their specific indices/names (5–11, 13–20) rather than a broad slice
   (Codex; an empty string would serialise blank and mislead the test).
3. **Contiguity guard.** RESOLVED — fold the Variant..UPI contiguity assertion
   **into** `test_column_order_matches_layout` (documents the layout's intent in
   place), not a separate test (Codex).
