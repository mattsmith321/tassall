# Batch Summary Excel Output — FEATURE

## Context

`Orchestrator.run_batch()` already collects a `list[RunSummaryRecord]` — one
record per resolved run — and `_print_summary_block()` prints it to the
console as CSV-style text. There is currently no way to get that same table
into an Excel workbook; `--generate-excel` instead writes a full detailed
hub-and-spoke workbook per run, which is the wrong tool for reviewing a
20-model batch at a glance.

**Read the current `contracts.py`, `orchestrator.py`, and `cli.py` directly
before making changes.** These files have moved past what's in any stale
reference copy — in particular, `RunSummaryRecord` and `_print_summary_block`
already include `ulcer_index` and `upi` fields/columns not documented here
in detail. Treat this doc's column list as the *target* layout to reconcile
against whatever fields currently exist, not a literal diff — add what's
missing, don't assume a stale baseline.

## Scope

### In scope
1. New `--summary-excel` CLI flag, independent of `--generate-excel`.
2. Two new fields surfaced onto `RunSummaryRecord`: `strategy` and
   `data_source`, pulled from `Model.strategy` and `Model.source`
   (both already exist on `Model` — no schema change needed there).
3. New Excel writer function producing one workbook, one tab, one row per
   run, styled to match existing hub-and-spoke conventions.
4. New 3-color-scale conditional formatting helper with configurable
   direction (existing `_apply_3color_scale` in `excel.py` is centered at
   zero with a fixed midpoint — this needs to scale across each column's
   actual min/max instead).
5. Console summary output (`_print_summary_block`) gets `Strategy` and
   `Data Source` columns added too, for consistency — same underlying
   `RunSummaryRecord`, same column set, both surfaces.

### Out of scope (do not touch)
- No changes to `--generate-excel`'s existing per-run detailed workbook
  behavior. It stays exactly as-is; this is a fully separate output path.
- No new `variant` field on `Model` — explicitly decided against. The
  `Variant` column is populated only when a run came from `--sweep`
  (existing sweep-permutation label); otherwise it stays blank. Do not
  invent a config-declared variant concept.
- No dedicated "source file" column. When a bare model name resolves
  ambiguously across multiple files (per the multi-section resolution
  feature), the disambiguation stays folded into the model name as
  `NAME (file.ini)` — this should already be happening; do not add a
  separate column for it.
- No safety guard/threshold on `--summary-excel` or on combining it with
  `--generate-excel`. Both flags are independent and can be used together
  freely — the risk this doc is not addressing is `--summary-excel`
  producing runaway output, and it doesn't (always exactly one file).

## CLI Changes

Add to `cli.py`:

```python
parser.add_argument("--summary-excel", action="store_true",
                    help="Write one consolidated summary workbook for "
                         "the whole batch, one row per run "
                         "(outputs/{batch_run_id}_Summary.xlsx)")
```

Independent of `--generate-excel` — both may be passed together, either
alone, or neither. No interaction/validation logic needed between them
beyond that they're just two separate booleans passed down to
`run_batch()` (or handled by `cli.py` after `run_batch()` returns —
see "Where This Writes" below).

## Where This Writes

`run_batch()` already builds `summary_records: list[RunSummaryRecord]`
across the whole loop and returns it. The summary workbook should be
written **once, after the loop completes**, not per-run — so this is best
implemented as a call in `cli.py` (or a thin wrapper in `orchestrator.py`
called once after `run_batch()` returns), not inside the per-run loop
where `--generate-excel`'s detailed workbook is written today.

The existing `batch_run_id` (`f"batch_Results_{batch_timestamp}"`,
constructed at the top of `run_batch()`) is the natural filename anchor —
reuse it rather than generating a new timestamp, so the summary file's
timestamp matches the batch's log output exactly:

```
outputs/{batch_run_id}_Summary.xlsx
```

e.g. `outputs/batch_Results_20260716T135943_Summary.xlsx`

## Data Model Changes

Add two fields to `RunSummaryRecord` in `contracts.py`:

```python
strategy:    str  # config.strategy — e.g. "ASSET", "PORTFOLIO", "XDM"
data_source: str  # config.source   — e.g. "YF", "PV", "TIINGO", "LZP"
```

Both are populated from the already-hydrated `Model` at the point
`_build_summary_record()` is called in `orchestrator.py` (`config.strategy`
and `config.source` — both existing `Model` fields, no upstream changes
required). For failed runs (the `except Exception` branch in `run_batch()`
that constructs a `RunSummaryRecord` directly with `failed=True`), set both
to empty string — the model may have failed to load or hydrate before
`strategy`/`source` were resolvable.

## Column Layout

Both the console summary (`_print_summary_block`) and the new Excel summary
workbook should present the same columns, in this order:

| # | Column | Source | Notes |
|---|---|---|---|
| 1 | Model | `record.model_name` | Include `(file.ini)` suffix for disambiguated ambiguous names, per existing behavior |
| 2 | Strategy | `record.strategy` | **new** |
| 3 | Data Source | `record.data_source` | **new** |
| 4 | Variant | `record.variant` | Sweep-permutation label only; blank when not a sweep run |
| 5 | Start Date | `record.start_date` | Existing — pre-formatted string, may carry leading `*` for coverage gap |
| 6 | End Date | `record.end_date` | Existing — same gap-flag convention |
| 7 | Initial Balance | `record.start_balance` | Existing |
| 8 | Final Balance | `record.end_balance` | Existing |
| 9 | CAGR | `record.cagr` | Existing |
| 10 | Stdev | `record.stdev` | Existing |
| 11 | Best Year | `record.best_year` | Existing |
| 12 | Worst Year | `record.worst_year` | Existing |
| 13 | Max. Drawdown | `record.max_drawdown` | Existing — stored as a negative number |
| 14 | Sharpe Ratio | `record.sharpe` | Existing |
| 15 | Sortino Ratio | `record.sortino` | Existing |
| 16 | US Mkt Correlation | `record.market_corr` | Existing |
| 17 | Ulcer Index | `record.ulcer_index` | Confirm exact field name against current `RunSummaryRecord` |
| 18 | UPI | `record.upi` | Confirm exact field name against current `RunSummaryRecord` |

If additional numeric metric fields already exist on `RunSummaryRecord`
beyond what's listed here (check the live file), append them after UPI in
whatever order they currently print in `_print_summary_block`, and extend
the color-scale table below by the same "higher/lower is better" judgment
call — flag anything genuinely ambiguous back to Matt rather than guessing.

## Excel Workbook Structure

One workbook, one worksheet ("Summary" or similar), one Excel Table:

- **Table style**: reuse `_TABLE_STYLE` (`"Table Style Medium 6"`) from
  `excel.py` — do not introduce a new style constant.
- **Table construction**: reuse the existing `_add_table()` helper from
  `excel.py` rather than writing a new table-creation path.
- **Header row + one row per `RunSummaryRecord`**, in the column order
  above.
- **Date/currency/percent number formats**: match the formatting
  conventions already used for these same fields in the per-model
  Performance Summary tab in `excel.py` (`_build_styles()` /
  the formats dict `s[...]`) — do not invent new number formats.

## Conditional Formatting — 3-Color Scale, Direction-Aware

`_apply_3color_scale()` in `excel.py` is unsuitable as-is: it's fixed at
`mid_value=0`, which is correct for the sign-based coloring it was built
for (e.g. period returns) but wrong here — this needs to scale across each
column's actual min/max across the batch's rows, with no fixed midpoint.

Add a new helper:

```python
def _apply_batch_3color_scale(ws, cell_range: str, high_is_good: bool) -> None:
    """
    Red -> white -> green (or reversed) 3-colour scale across a column's
    actual value range in the batch. No fixed midpoint — Excel's default
    percentile-based midpoint is used.
    """
    lo, hi = ("#FF6666", "#66CC66") if high_is_good else ("#66CC66", "#FF6666")
    ws.conditional_format(cell_range, {
        "type":      "3_color_scale",
        "min_color": lo,
        "mid_color": "#FFFFFF",
        "max_color": hi,
    })
```

Reuse the same red/green hex values already defined in `excel.py`
(`#FF6666` / `#66CC66`) rather than introducing new ones — do not use the
red-yellow-green built-in Excel preset.

Apply per column, with this direction table :

| Column | `high_is_good` | Rationale |
|---|---|---|
| Final Balance | `True` | |
| CAGR | `True` | |
| Best Year | `True` | |
| Worst Year | `True` | Higher (less negative) worst year is better |
| Sharpe Ratio | `True` | |
| Sortino Ratio | `True` | |
| UPI | `True` | |
| Stdev | `False` | Lower volatility is better |
| Max. Drawdown | `True` | Stored as a negative number — higher (closer to zero) is better, so `high_is_good=True` is numerically correct here despite "high=bad" intuition for the concept |
| Ulcer Index | `False` | Treated as lower-is-better (same direction as Stdev), matching the conventional meaning of the metric (drawdown depth/duration pain) |
| US Mkt Correlation | `False` | Lower correlation treated as better (diversification) |

No color scale on: Model, Strategy, Data Source, Variant, Start Date,
End Date, Initial Balance (constant across most rows — not meaningfully
comparable).

## Test Coverage

Add to `test_analytics.py` or a new `test_excel.py` case (check which file
already covers `RunSummaryRecord` construction):
- `strategy` and `data_source` populate correctly from `Model` fields on a
  successful run.
- Both are empty string on a failed run's `RunSummaryRecord`.

Add to `test_excel.py`:
- Summary workbook writer produces exactly one worksheet, one Excel Table,
  correct row count matching the input record list.
- Column order matches the layout table above.
- `_apply_batch_3color_scale` is invoked once per directional column, with
  the correct `high_is_good` value per column (can assert via mock/spy
  rather than rendering and re-parsing the workbook).
- Filename matches `{batch_run_id}_Summary.xlsx` pattern.

Add to `test_cli_sweep.py` or equivalent CLI test file:
- `--summary-excel` alone produces one file, no per-model detailed files.
- `--generate-excel` alone produces per-model detailed files, no summary
  file.
- Both flags together produce both outputs, no errors, no interaction
  issues.

## Explicitly Deferred

- No changes to the per-model detailed hub-and-spoke Excel output.
- No `--dry-run` interaction changes — `--summary-excel` is compatible
  with `--dry-run` in the sense that `--dry-run` should still short-circuit
  before any Excel is written at all (summary or per-model), consistent
  with its existing "no execution" contract. Verify this rather than
  assume it falls out for free.
