# Add Ulcer Index and Ulcer Performance Index to Summary Outputs

## Overview

Add `ulcer_index` (UI) and `ulcer_performance_index` (UPI) to two output surfaces:

1. **CLI Run Summary** — the `=== Run Summary ===` block printed to stdout after every batch run
2. **Excel Performance Summary table** — the hub-spoke tab Performance Summary tables rendered by `ExcelPresenter`

Both additions append UI and UPI **after** the existing last field (`market_corr` / "US Mkt Correlation") to preserve the current column order for PV scraping compatibility.

---

## Affected Files

| File | Change |
|---|---|
| `src/tassall/contracts.py` | Add `ulcer_index` and `ulcer_performance_index` fields to `RunSummaryRecord` |
| `src/tassall/orchestrator.py` | Populate new fields in `_build_summary_record()`, extend header and print format in `_print_summary_block()` |
| `src/tassall/presentation/excel/excel.py` | Append two rows to the Performance Summary table in `_write_performance_summary()` |

---

## Change 1 — `contracts.py`: Extend `RunSummaryRecord`

Add two fields at the end of `RunSummaryRecord`, after `market_corr` and before `failed`:

```python
@dataclass
class RunSummaryRecord:
    model_name:    str
    variant:       str
    start_date:    str
    end_date:      str
    start_balance: float
    end_balance:   float
    cagr:          float
    stdev:         float
    best_year:     float
    worst_year:    float
    max_drawdown:  float
    sharpe:        float
    sortino:       float
    market_corr:   float
    ulcer_index:   float   # ADD — RMS of drawdown series
    upi:           float   # ADD — Ulcer Performance Index (Martin Ratio)
    failed:        bool = False
    error_msg:     str  = ""
```

**Important:** `ulcer_index` and `upi` must be placed **before** `failed` and `error_msg` so that the default-value fields remain last (Python dataclass rule: fields with defaults must follow fields without defaults).

---

## Change 2 — `orchestrator.py`: Two sub-changes

### 2a — `_build_summary_record()`

The function currently ends with:

```python
    return RunSummaryRecord(
        ...
        market_corr=metrics.market_correlation,
    )
```

Add the two new fields:

```python
    return RunSummaryRecord(
        ...
        market_corr=metrics.market_correlation,
        ulcer_index=metrics.ulcer_index,          # ADD
        upi=metrics.ulcer_performance_index,      # ADD
    )
```

### 2b — `_SUMMARY_HEADER` and `_print_summary_block()`

**Header constant** — append two column names:

```python
_SUMMARY_HEADER = (
    "Model,Variant,Start Date,End Date,Initial Balance,Final Balance,"
    "CAGR,Stdev,Best Year,Worst Year,Max. Drawdown,Sharpe Ratio,Sortino Ratio,"
    "US Mkt Correlation,Ulcer Index,UPI"   # CHANGED — appended two columns
)
```

**Print format** — append two formatted values to the f-string in `_print_summary_block()`:

```python
            print(
                f"{r.model_name},{r.variant},{r.start_date},{r.end_date},"
                f"{r.start_balance:.0f},{r.end_balance:.0f},"
                f"{r.cagr:.4f},{r.stdev:.4f},"
                f"{r.best_year:.4f},{r.worst_year:.4f},"
                f"{r.max_drawdown:.4f},"
                f"{r.sharpe:.4f},{r.sortino:.4f},"
                f"{r.market_corr:.4f},"
                f"{r.ulcer_index:.4f},{r.upi:.4f}"   # ADD
            )
```

**Failed-run branch** — no change needed. The failed branch only prints `model_name`, `variant`, and the error message; the numeric fields are never referenced.

---

## Change 3 — `excel.py`: Performance Summary table rows

Locate `_write_performance_summary()` (or equivalent function that builds the Performance Summary metric rows dict list).

The current last metric row before the blank separator is:

```python
{"Metric": "Market Correlation", "Strategy": metrics.market_correlation, "Benchmark": _bm("market_correlation")},
```

Append two new rows immediately after it, before whatever follows (blank row, section header, or end of list):

```python
{"Metric": "Ulcer Index",             "Strategy": metrics.ulcer_index,               "Benchmark": _bm("ulcer_index")},
{"Metric": "Ulcer Performance Index", "Strategy": metrics.ulcer_performance_index,   "Benchmark": _bm("ulcer_performance_index")},
```

### Formatting

Ulcer Index is a decimal ratio (e.g. `0.08`), not a percentage. Inspect the existing format applied to `market_correlation` in the Excel formatter. **Do not apply percentage format to UI or UPI.** Use the same numeric decimal format (`0.00` or `0.0000`) that is applied to Sharpe, Sortino, or Calmar Ratio — whichever is the closest existing analog in the format map. If a format map or dict drives cell formatting, add entries for `"Ulcer Index"` and `"Ulcer Performance Index"` using the same format key as `"Sharpe Ratio"`.

---

## Verification

After implementation, run:

```powershell
python -m pytest tests/ -x -q
```

Then run a quick smoke test:

```powershell
python -m tassall TDM ADM
```

Confirm the printed `=== Run Summary ===` block has two new columns (`Ulcer Index`, `UPI`) populated with non-zero values for both models.

Run with `--generate-excel` and open the output file. Confirm the Performance Summary table on each hub-spoke tab shows `Ulcer Index` and `Ulcer Performance Index` rows at the bottom of the existing metric list, after `Market Correlation`, with decimal (not percentage) formatting.

---

## Notes

- `metrics.ulcer_index` and `metrics.ulcer_performance_index` are already computed by `AnalyticsLayer` and present on `MetricsResult`. No changes to the Analytics layer are required.
- `_bm()` is the existing helper in `excel.py` that safely extracts a field from `metrics.benchmark_metrics` with a fallback. It already handles `ulcer_index` and `ulcer_performance_index` by field name — no changes to `_bm()` needed.
- Do not reorder any existing fields in `RunSummaryRecord`, `_SUMMARY_HEADER`, the print format string, or the Performance Summary row list. Append only.
