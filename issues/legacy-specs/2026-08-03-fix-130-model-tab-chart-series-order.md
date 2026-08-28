# fix: Model-tab charts should order Model before Benchmark

**Type:** Bugfix (presentation; chart series/legend order on the Model tab is
inverted relative to every other hub tab). No metric, contract, or
layer-boundary change.
**Issue:** #130
**Status of this spec:** v3, GO after two Codex spec-review rounds (2026-08-03).
**Files:** `src/tassall/presentation/excel.py` (`_write_hub_charts` + a small
extracted helper), plus `docs/layers/presentation.md` and
`tests/presentation/test_excel.py`.

---

## Scope

**In scope**
- Make the Model tab's four charts list their series in the same canonical
  order as every other hub tab: **Model, Benchmark, [universe/asset]**.
- Extract the series-order decision into a pure, unit-testable helper.
- Tests for the ordering (unit + one workbook-level integration check).
- Sync `docs/layers/presentation.md` to state the canonical series order.

**Out of scope**
- Any change to which series appear, their data ranges, categories, colours,
  chart types, titles, axes, or positioning.
- The other hub tabs' behaviour (Offensive, Defensive, asset tabs) — already
  correct; the fix must not change them.
- The pre-existing em-dash in the chart title (`f"{sheet_name} — {raw_title}"`,
  `excel.py:1973`) — unrelated to this issue; left untouched.

**Explicitly deferred**
- None.

**Decision supersession**
- None. `docs/DECISIONS.md` has no entry pinning chart series order; the
  "Hub-and-spoke workbook design" entry (`presentation.md:337`) is about tab
  layout uniformity and is consistent with this fix, not superseded.

---

## Problem

On an XDM model's per-run workbook, the four stacked line charts show their
legend series in a consistent order on the Offensive, Defensive, and asset
tabs — **Model, Benchmark, universe/asset** — but the **Model tab** shows
**Benchmark, Model**. The order should be **Model, Benchmark** on the Model tab
so all charts share one convention.

### Root cause

`_write_hub_charts` (`excel.py:1972-2018`) adds series to each chart in three
fixed blocks, and legend order in these xlsxwriter line charts is simply the
`add_series` call order:

1. **Model series** — added only `if sheet_name != _SHEET_MODEL` (`1976`).
2. **Benchmark series** — added `if has_bm_tab and col_key != bm_ticker`
   (`1991`).
3. **The tab's own series** (`sheet_name`) — added unconditionally, last
   (`2006`).

On a non-Model tab all three fire → Model, Benchmark, own(universe/asset) →
correct. On the **Model tab**, block 1 is skipped (the tab *is* Model), so only
block 2 then block 3 fire → **Benchmark, Model** → the reported inversion. The
Model tab's own series (block 3) *is* the Model series, but it is emitted after
the benchmark instead of before it.

---

## Design decisions

### D1 — The Model tab's own series should occupy the leading "Model" slot

The canonical order is **Model, Benchmark, [universe/asset]**. On the Model tab
there is no separate universe/asset series — the tab's own series is the Model
series — so it must lead (before Benchmark), and there is no trailing series.
Concretely: always add the Model series first; add the trailing own-series only
when the tab is *not* the Model tab (otherwise it duplicates the leading Model
series). This removes a branch rather than adding one.

Behaviour matrix (source sheet in parentheses):

| Tab | has_bm_tab | Series order (after fix) |
|-----|-----------|--------------------------|
| Model | yes | Model(Model), Benchmark(bm) |
| Model | no | Model(Model) |
| Offensive | yes | Model(Model), Benchmark(bm), Offensive(Offensive) |
| Defensive | yes | Model(Model), Benchmark(bm), Defensive(Defensive) |
| Asset (≠ bm) | yes | Model(Model), Benchmark(bm), <ticker>(<ticker>) |
| Asset (= bm) | — | Model(Model), <ticker>(<ticker>) |

Only the first two rows change from today; every other row is byte-for-byte
identical to current behaviour. On the Model tab the benchmark guard
`col_key != bm_ticker` is always true (`col_key` is `COL_KEY_MODEL`, never a
ticker), so the benchmark still appears exactly when `has_bm_tab`.

### D2 — Extract the order decision into a pure helper

The three inlined `add_series` blocks duplicate the same value/category
range-spec three times. Replace them with a single ordered list of
`(series_name, source_sheet)` pairs produced by a pure helper, then one loop
that builds each `add_series` dict. This:

- makes the canonical order explicit and **unit-testable without touching
  xlsxwriter or parsing chart XML**, and
- removes the triple duplication (simplification / better altitude — the
  ordering rule lives in one named place instead of being implied by the
  sequence of three `if` blocks).

Proposed helper (name/shape open to review):

```python
def _hub_chart_series_specs(
    sheet_name: str,
    col_key: str,
    bm_ticker: str,
    include_benchmark: bool,
) -> list[tuple[str, str]]:
    """Ordered (series_name, source_sheet) pairs for a hub tab's charts.

    Canonical legend order on every tab: Model, Benchmark, universe/asset.
    On the Model tab the sheet's own series IS the Model series, so it leads
    and there is no separate trailing series (issue #130).

    include_benchmark is the caller's already-resolved gate (benchmark metrics
    AND benchmark worksheet exists AND this tab is not itself the benchmark) —
    named for intent rather than "has a benchmark tab" (Codex review).
    """
    specs: list[tuple[str, str]] = [(_SHEET_MODEL, _SHEET_MODEL)]
    if include_benchmark and col_key != bm_ticker:
        specs.append((f"Benchmark ({bm_ticker})", bm_ticker))
    if sheet_name != _SHEET_MODEL:
        specs.append((sheet_name, sheet_name))
    return specs
```

The caller passes `_write_hub_charts`'s existing `has_bm_tab` argument as
`include_benchmark`; `_write_hub_charts`'s own signature is unchanged (no
caller churn).

### D3 — Keep every other series attribute identical

`values`, `categories`, `first_data_row`/`last_data_row`/`dcol`/`date_col`
wiring, and the per-chart title/axis/legend/size calls are unchanged. Only the
*order and gating* of `add_series` calls changes, driven by the helper's list.
The benchmark still uses `bm_ticker` as both its display suffix and its source
sheet; the Model series still sources from `_SHEET_MODEL`.

---

## The change (`excel.py`)

1. **Add `_hub_chart_series_specs`** (D2) near `_write_hub_charts`.
2. **In `_write_hub_charts`**, replace the three `add_series` blocks
   (`1976-2018`) with:

   ```python
   for series_name, source_sheet in _hub_chart_series_specs(
       sheet_name, col_key, bm_ticker, include_benchmark=has_bm_tab
   ):
       chart.add_series(
           {
               "name": series_name,
               "values": [source_sheet, first_data_row, dcol, last_data_row, dcol],
               "categories": [
                   source_sheet,
                   first_data_row,
                   date_col,
                   last_data_row,
                   date_col,
               ],
           }
       )
   ```

No other change to `_write_hub_charts`, its callers, or any other function.

---

## Considerations / impact

- **Non-Model tabs unchanged.** The helper reproduces today's exact order for
  every non-Model tab (see D1 matrix). This is the primary no-regression
  requirement.
- **No benchmark / no-tab cases unchanged.** When `has_bm_tab` is false, or an
  asset tab equals the benchmark ticker, the produced list matches current
  behaviour.
- **Cross-sheet reference safety unchanged.** Benchmark series are still gated
  by `has_bm_tab` (the caller derives it from actual sheet existence), so no
  new "Unknown worksheet reference" risk is introduced.
- **Zero-computation guardrail intact.** This reorders/serialises existing
  series specs; it computes no new values.
- **Complexity.** The helper is trivial; `_write_hub_charts` loses two branches
  and gains one loop — net lower. xenon must stay ≤ rank B (CC ≤ 10).

---

## Tests (`tests/presentation/test_excel.py`)

There is currently **no** chart test in the suite, so this adds the first.

**Unit — `_hub_chart_series_specs` order (primary):** parametrised over **all
six D1 rows plus a non-Model/no-benchmark row** (Codex #2), so the
hard-constraint claim that every non-Model order is locked by the matrix is
actually covered. Assert the returned ordered list for:
- Model tab + benchmark → `[("Model","Model"), ("Benchmark (SPY)","SPY")]`;
- Model tab, no benchmark (`include_benchmark=False`) → `[("Model","Model")]`;
- Offensive tab → `[("Model","Model"), ("Benchmark (SPY)","SPY"),
  ("Offensive","Offensive")]`;
- Defensive tab → `[("Model","Model"), ("Benchmark (SPY)","SPY"),
  ("Defensive","Defensive")]`;
- asset tab, `col_key != bm_ticker` (e.g. `"VFINX"` vs bm `"SPY"`) →
  `[("Model","Model"), ("Benchmark (SPY)","SPY"), ("VFINX","VFINX")]`;
- asset tab, `col_key == bm_ticker` → benchmark omitted, own series still
  present, Model still leads → `[("Model","Model"), ("SPY","SPY")]`;
- non-Model tab, `include_benchmark=False` (e.g. Offensive) →
  `[("Model","Model"), ("Offensive","Offensive")]` (no-benchmark path on a
  non-Model tab).

This directly encodes the canonical order and is the regression guard.

**Integration — actual workbook chart XML (secondary, end-to-end):** render a
per-run workbook for a small model that produces a Model tab **with a benchmark
worksheet**. The default `_make_metrics()` fixture has benchmark *metrics* but
**no benchmark worksheet** — `hub_sheet_names` is built from
`metrics.asset_metrics` (`excel.py:366`) and `_make_metrics()` leaves that
empty (`test_excel.py:297`), so `has_bm_tab`/`include_benchmark` resolves False
and no Benchmark series is written (Codex #1, verified). The test must inject a
benchmark asset-metrics entry so the tab exists, e.g.:

```python
bm_ticker = model.benchmark_ticker.ticker
metrics.asset_metrics = {
    bm_ticker: _make_metrics(model_name=bm_ticker, n=24, with_benchmark=False),
}
```

Then read the chart parts directly (openpyxl's chart round-trip is unreliable):
open the `.xlsx` with `zipfile`, parse each `xl/charts/chart*.xml` with
`xml.etree.ElementTree`, and extract the ordered `<c:ser>` display names
(`.//c:ser/c:tx//c:v`, DrawingML namespace) — keep the namespace handling in a
tiny local helper. Assert:
- **Global invariant (every chart part):** whenever both a `"Model"` series and
  a `"Benchmark (...)"` series are present, the `"Model"` index is less than the
  `"Benchmark"` index (never inverted).
- **Model-tab count (Codex suggestion):** **exactly four** chart parts have
  series names exactly `["Model", "Benchmark (<bm>)"]` in that order — matching
  the four Model-tab charts. (Stronger than "at least one".)

Codex verified the XPath reads the current (pre-fix) Model-tab order as
`["Benchmark (VFINX)", "Model"]`, so this test fails before the fix and passes
after.

**Full suite + xenon:** `python -m pytest tests/ -v` green; xenon ≤ rank B.

---

## Verification

```powershell
python -m pytest tests/ -v

# Visual confirmation on an XDM model — use a SCOPED command, never bare
# `tassall TDM`, which builds the default index scanning configs/private
# (model_store.py:251,284):
tassall TDM-Test --config-dir configs/test --excel-results
# Open the workbook; on the Model tab, each of the 4 charts' legends now read
# "Model" then "Benchmark (…)". Offensive/Defensive/asset tabs are unchanged
# (Model, Benchmark, universe/asset).
```

---

## Docs to update (same session)

- **`docs/layers/presentation.md`** — the charts bullet (~line 114-115,
  "Model/benchmark cross-series where those sheets exist"): state the canonical
  series/legend order — **Model, Benchmark, universe/asset** — and that the
  Model tab shows Model, Benchmark (its own series is the Model series and
  leads). One added clause; no restructure.
- **`docs/DECISIONS.md`** — **not** warranted: presentational ordering
  consistency, not an architectural decision. (Confirm in review.)

---

## Hard constraints

- Presentation computes nothing new; `shift(1)`, warmup/dead-period truncation,
  and indicator resampling boundaries are untouched.
- `contracts.py`, layer boundaries, and registry keys untouched.
- Other hub tabs' chart series order is unchanged (locked by the D1 matrix and
  the unit test).
- `xlsxwriter`-only in `src/` — the openpyxl/zipfile parsing is **test-only**.

## Files to modify

- `src/tassall/presentation/excel.py` — add `_hub_chart_series_specs`; replace
  the three inlined `add_series` blocks in `_write_hub_charts` with the ordered
  loop.
- `tests/presentation/test_excel.py` — the unit + integration tests above.
- `docs/layers/presentation.md` — canonical series-order clause.

## Files to leave alone

- `_write_hub_charts_if_available`, `write_hub_sheet`, and every other sheet
  writer; the chart title/axis/legend/size code; `contracts.py`.

---

## Open questions for review — resolved

1. **Helper return shape (D2).** RESOLVED — keep `list[tuple[str, str]]`. A
   dataclass would violate the "all dataclasses live in `contracts.py`" rule
   (Codex). The boolean param is named `include_benchmark` for intent (Codex).
2. **Integration-test depth.** RESOLVED — keep the chart-XML integration test.
   The pure-helper test alone proves neither that `_write_hub_charts` consumes
   the list correctly nor that xlsxwriter serialises legend order as expected;
   `zipfile`/`ElementTree` are stdlib, test-only, and the XPath is verified
   against the real workbook (Codex). Strengthened to require exactly four
   Model-tab chart parts.
3. **DECISIONS.md addendum?** RESOLVED — skip; presentation-doc update suffices
   (Codex concurs).
