# Suppress per-asset Excel tabs by default, `--excel-results-with-assets` restores them (#314)

**Type:** mod - the `--excel-results` workbook stops writing a hub tab per
universe asset unless the new `--excel-results-with-assets` CLI flag is passed;
the benchmark tab (and the risk-free tab under its existing gate) is always kept
**Files:** `src/tassall/presentation/cli.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Branch:** mod/excel-asset-tabs  (this PR closes #314)
**Status:** GO v2 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`ExcelPresenter.render()` (excel.py:529) writes one hub tab per key of
`metrics.asset_metrics`, i.e. one full performance tab with charts for every
asset in the model's universes. For ETF models that is a handful of tabs. For
the lab's membership-file stock models (S&P 100 / Nasdaq 100, hundreds of
tickers via #199) the results workbooks came out at ~30 MB and ~55 MB
(`MJS-SP-100_Results_20260914T223517_1.xlsx`,
`MJS-Nasdaq-100_Results_20260914T223602_1.xlsx`), slow to write and slow to
open.

The per-asset tabs are informational - useful for validation, research, and
seeing how one asset performed - but not what the workbook is opened for on a
routine run. The actual troubleshooting surface is `--excel-dump`, whose layer
frames carry tickers as columns and have no equivalent bloat.

This change makes the per-asset tabs opt-in via one deliberate CLI flag,
`--excel-results-with-assets`, with no asset-count threshold and no config
surface. Owner decisions on the #314 body:

- Off by default for every model; no threshold.
- Tabs another tab depends on are always written: the benchmark's tab (the
  Model / Offensive / Defensive hub charts plot the benchmark as a cross-sheet
  series read from that tab, gated on `hub_sheet_names` at excel.py:2509) and
  the risk-free tab under the unchanged `_show_risk_free_tab()` rule.
- CLI flag only, named `--excel-results-with-assets` (mirrors the
  `--with-excluded` modifier precedent; tied to `--excel-results` by name so it
  cannot be misread as a separate output). It implies `--excel-results`.
- Read Me "Asset tabs" entry becomes conditional and names the flag.
- Analytics untouched: `asset_metrics` is still computed for every asset.

## Scope

In scope:
- New CLI flag `--excel-results-with-assets`; derivation of the two booleans
  the orchestrator receives.
- A sibling `excel_assets: bool` threaded next to `excel_results` through the
  orchestrator's run / batch / verify / serial / parallel / worker / per-run
  seams.
- `ExcelPresenter.render(..., include_asset_tabs: bool = False)` gating the
  per-asset tab loop with the benchmark / risk-free exemptions.
- Conditional Read Me "Asset tabs" entry; an INFO log line with the omitted
  count.
- Tests for both states; docs.

Out of scope:
- `--excel-dump` (no per-ticker tabs).
- Any analytics change; any `tassall.toml` key or model INI field; any
  asset-count threshold.
- Any change to the tab layout itself, the hub-chart series, or the auto-open
  and batch rules.

## Design

All decisions below are owner-approved on the #314 body or in the spec session.

### D1. CLI (cli.py)

- Add to the parser, directly after `--excel-results` (cli.py:1631-1637):

  ```python
  parser.add_argument(
      "--excel-results-with-assets",
      action="store_true",
      help="As --excel-results, plus one performance tab per asset in the "
      "model's universes (omitted by default to keep the workbook small). "
      "Implies --excel-results",
  )
  ```

- Both orchestrator call sites (`run_verify` at cli.py:1331-1342, `run_batch`
  at cli.py:1755-1765) derive and pass:

  ```python
  excel_results=args.excel_results or args.excel_results_with_assets,
  excel_assets=args.excel_results_with_assets,
  ```

  A small helper (e.g. `_excel_flags(args) -> tuple[bool, bool]`) is fine if
  it keeps both sites identical; either way the derivation lives in the CLI,
  not the orchestrator.

- `_auto_open_per_model()` (cli.py:1135) is untouched: it does not inspect the
  Excel flags, so a run with only the new flag auto-opens under the same rules
  as `--excel-results`. The `--excel-results` help text is unchanged.

### D2. Orchestrator plumbing (orchestrator.py)

Add `excel_assets: bool` as a sibling immediately after `excel_results` at
every seam that carries it, defaulting to `False` wherever `excel_results`
defaults to `False`:

| Seam | Line (main @ 2d8b03f) |
|---|---|
| `RunTask` tuple alias | 85 (becomes `tuple[RunSpec, Path or None, bool, bool, bool, Path, int, int]`) |
| `Orchestrator.run()` signature, docstring, `run_batch` call | 190-223 |
| `Orchestrator.run_batch()` signature, docstring, both branch calls | 226-296 |
| `_run_one_spec()` | 320-370 (positional pass-through to `_execute_loaded_run`) |
| `_run_batch_serial()` | 380-404 |
| `_run_batch_parallel()` task tuple construction | 408-425 |
| `Orchestrator.run_verify()` signature + `run_batch` call | 476-497 |
| `_execute_loaded_run()` signature + render call | 537-589 |
| `_run_spec_in_worker()` tuple unpack + call | 934-946 |

- `_execute_loaded_run` passes it through:

  ```python
  if excel_results:
      output_dir.mkdir(parents=True, exist_ok=True)
      results_path = self.excel_presenter.render(
          result, metrics, model=config, output_dir=output_dir,
          include_asset_tabs=excel_assets,
      )
      written_paths.append(results_path)
  ```

- `excel_assets` is never consulted when `excel_results` is False (the CLI
  makes that combination impossible; a programmatic caller passing
  `excel_assets=True` alone simply gets no workbook, same as today).
- No new field on `OrchestratorConfig` or `AppConfig`: the flag is per-call,
  like the other Excel booleans, and travels to workers inside `RunTask`.

### D3. Presenter gating (excel.py)

- `ExcelPresenter.render()` (excel.py:433) gains a keyword-only parameter
  `include_asset_tabs: bool = False`. Default False so every caller gets the
  slim workbook unless it asks.
- Replace the `asset_sheet_names` construction (excel.py:462-469) with:

  ```python
  all_asset_names: set[str] = set(metrics.asset_metrics or {})
  if not _show_risk_free_tab(result, model, bm_ticker):
      all_asset_names.discard(model.risk_free_ticker.ticker)
  asset_sheet_names = _select_asset_sheet_names(
      all_asset_names, model, result, include_asset_tabs, metrics.model_name
  )
  hub_sheet_names = {_SHEET_MODEL, _SHEET_OFFENSIVE, _SHEET_DEFENSIVE} | asset_sheet_names
  ```

  `render()` gains no new decision: the conditional selection and the
  omission log (below) both live in module-level helpers. Radon reports
  `render()` at B (7) on main; it must stay at B (7) after this change.

  ```python
  def _select_asset_sheet_names(
      candidates: set[str],
      model: Model,
      result: BacktestResult,
      include_asset_tabs: bool,
      model_name: str,
  ) -> set[str]:
      """Choose which asset tabs to write; log the omitted count when suppressed."""
      if include_asset_tabs:
          return set(candidates)
      keep = _required_asset_sheet_names(candidates, model, result)
      omitted = len(candidates) - len(keep)
      if omitted:
          logger.info(
              "[%s] %d asset tabs omitted (--excel-results-with-assets includes them)",
              model_name,
              omitted,
          )
      return keep


  def _required_asset_sheet_names(
      candidates: set[str], model: Model, result: BacktestResult
  ) -> set[str]:
      """Asset tabs that must exist even when per-asset tabs are suppressed.

      The benchmark tab feeds the hub charts' cross-sheet benchmark series; the
      risk-free tab keeps its own gate. Both are intersected with `candidates`
      so a benchmark without an asset_metrics entry still gets no tab.
      """
      bm = model.benchmark_ticker.ticker
      rf = model.risk_free_ticker.ticker
      keep = {bm}
      if _show_risk_free_tab(result, model, bm):
          keep.add(rf)
      return keep & candidates
  ```

  Notes:
  - `model.benchmark_ticker.ticker` is the benchmark's key for bare-ticker and
    MODEL|Section benchmarks alike (contracts.py:711, 770), so the exemption
    covers both forms with no special case.
  - The tab loop (excel.py:529), tab order, hub-chart gating and everything
    downstream are unchanged: they already key off `asset_sheet_names` /
    `hub_sheet_names`. The benchmark line on the hub charts therefore
    survives suppression by construction; a test pins it (T4).
  - The benchmark tab is written even when the benchmark is also a universe
    member (one tab, same as today). When the benchmark is also the risk-free
    ticker, `_show_risk_free_tab` already returns True and the set logic
    yields one tab, same as today.
  - Only the benchmark tab is a cross-sheet chart source
    (`_hub_chart_series_specs`, excel.py:2288, adds only Model, the current
    sheet, and the benchmark). The risk-free tab is retained purely by its
    existing gate, not because anything reads it. The Read Me copy (D4) keeps
    those two reasons distinct.
- The omission is logged once per workbook at INFO level from
  `_select_asset_sheet_names` (above), only when tabs are suppressed and the
  omitted count is non-zero.

### D4. Read Me entry (excel.py)

- Split the static "Asset tabs" entry out of `_READ_ME_CONTENT` (excel.py:68,
  last tuple element) into two module constants, keeping the heading "Asset
  tabs" in both:

  ```python
  _READ_ME_ASSET_TABS_INCLUDED = (
      "Asset tabs",
      "The remaining tabs show the same performance view for each individual "
      "asset in the model's universes, plus the risk-free asset when applicable.",
  )
  _READ_ME_ASSET_TABS_OMITTED = (
      "Asset tabs",
      "Per-asset performance tabs are omitted by default to keep the workbook "
      "small. The benchmark tab is still included because the Model, "
      "Offensive and Defensive charts read from it, and the risk-free tab is "
      "retained when its usual rule applies. Re-run with "
      "--excel-results-with-assets to include a performance tab for every "
      "asset in the model's universes.",
  )
  ```

  The included wording is today's text verbatim (excel.py:122-126). The
  omitted wording gives each retained tab its own reason (review #1): only
  the benchmark tab is a chart source; the risk-free tab keeps its existing
  gate.
- `write_read_me_sheet(wb, styles)` (excel.py:2708) gains
  `include_asset_tabs: bool` and appends the matching constant after the
  fixed `_READ_ME_CONTENT` entries; `render()` passes it through at
  excel.py:490. Row layout (3 rows per entry from row 2, column width 90) is
  unchanged, so the entry lands in the same cells as today.

### D5. Decision-log entry

Append to `docs/decisions/2026-09.md` (oldest-first) and index it in
`docs/DECISIONS.md`: "Per-asset results tabs are opt-in (#314)". Records the
off-by-default rule, the no-threshold decision, the dependency-driven
exemptions (benchmark, risk-free gate), and that the switch is a CLI flag
rather than app or model config. The `presentation.md` line "Benchmark tab
behavior is unconditional" stays true; the entry supersedes the implicit
"every asset gets a tab" rule in the hub-and-spoke guardrail.

## Implementation

Single commit is fine; if split, order D3+D4 (presenter, self-contained and
testable via `render(include_asset_tabs=...)`), then D2, then D1, then docs.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. Every existing test that opens
or asserts on a universe-asset sheet (VFINX, VBMFX, VGTSX, SPY, ...; e.g.
`tests/presentation/test_excel.py:2127-2128` and any test whose subject is
the full spoke layout) passes `include_asset_tabs=True` explicitly; do not
weaken them. Tests that only touch the benchmark tab need no change. The
`_EXPECTED_READ_ME_CONTENT` mirror in `tests/presentation/test_excel.py:150`
splits the same way as D4.

- T1 (presenter default): render with a model whose `asset_metrics` holds the
  benchmark, the risk-free ticker, and two universe tickers, in a config where
  `_show_risk_free_tab` is True. Sheetnames contain the benchmark and rf tabs
  and NOT the two universe tickers. Tab order otherwise unchanged.
- T2 (presenter forced): same fixture with `include_asset_tabs=True` -> all
  four asset tabs present, sorted after Defensive.
- T3 (rf gate still applies under suppression): parameterized over an ASSET
  model and a PORTFOLIO model (both buy-and-hold, empty
  `indicator_data.by_universe`, so `_show_risk_free_tab` is False) -> no rf
  tab in either state; benchmark tab present in both.
- T4 (benchmark chart series survives): in the default state the Model tab
  chart still carries the benchmark cross-sheet series (extend
  `test_model_tab_chart_series_order` or add a sibling) and xlsxwriter emits
  no "Unknown worksheet reference" warning.
- T5 (benchmark without metrics entry): `asset_metrics` lacking the benchmark
  key -> no benchmark tab, no error, in both states. Use an empty dict or
  `None` as the strongest instance; the `metrics.asset_metrics or {}`
  normalization makes both the same path (review #2).
- T6 (Read Me both states): default -> the "Asset tabs" body is the OMITTED
  text and names `--excel-results-with-assets`; forced -> today's text.
  Row positions unchanged.
- T7 (omission log): default state with omitted > 0 logs the INFO line with
  the correct count; forced state logs nothing.
- T8 (CLI derivation): extend the `_run_and_capture_kwargs` group in
  `tests/presentation/test_cli_sweep.py:3010-3030`: `--excel-results` alone
  -> `excel_results=True, excel_assets=False`;
  `--excel-results-with-assets` alone -> both True; neither -> both False;
  both flags -> both True. Same for the verify path.
- T9 (orchestrator plumbing): `excel_assets=True` reaches
  `ExcelPresenter.render` as `include_asset_tabs=True` on the serial path and
  via `_run_spec_in_worker` (the 8-tuple) on the parallel path; the existing
  RunTask-shaped fixtures in `tests/test_orchestrator.py` (e.g. around
  3730, 3971) are updated for the extra element.
- T10 (auto-open unchanged): a single-model run with only the new flag
  resolves `open_per_model=True` under the existing rule.
- T11 (MODEL|Section benchmark): a model whose benchmark is a `MODEL|Section`
  reference (its `TickerConfig.ticker` is the bare section name and matches
  the `asset_metrics` key) -> default state writes exactly that one benchmark
  tab and the Model chart keeps the benchmark series; forced state adds the
  universe tabs.
- T12 (benchmark == universe member): benchmark ticker also in the offensive
  universe -> exactly one tab for it in both states; no duplicate, no missing
  tab.
- T13 (benchmark == risk-free): `benchmark_ticker == risk_free_ticker` ->
  exactly one tab for it in both states (the rf keep-guard and the benchmark
  exemption collapse to the same name).
- T14 (complexity pin): after implementation, `radon cc` reports
  `ExcelPresenter.render` at B (7), unchanged from main (verified via the
  xenon gate; no test code needed, listed here as an acceptance check).

Acceptance:
- `tassall <ETF model> --excel-results` produces a workbook whose only asset
  tabs are the benchmark (and rf when gated in); the hub charts still show
  the benchmark line; Read Me names the flag.
- `tassall <ETF model> --excel-results-with-assets` reproduces today's
  workbook tab-for-tab.
- Full suite green; CI gate set clean.

## Constraints

- Presentation does zero computation; the gate is set arithmetic on names.
- No new `contracts.py` dataclass; no `AppConfig` / `OrchestratorConfig`
  field.
- The signal frame and analytics are untouched.
- xenon gate: max-absolute B, cyclomatic complexity <= 10. `render()` is at
  B (7) on main. All new decisions (the include/suppress choice, the
  omission-log condition, the exemption logic) live in the two module-level
  helpers in D3, so `render()` gains zero decisions and stays at B (7). Do
  not inline any of them into `render()`.
- Plain hyphens in all prose, help text, and log lines; no em-dashes.

## Docs

- `docs/USAGE.md`: new row in the flag table after `--excel-results`; a
  sentence in the "Formatted Excel workbook per run" example block
  (USAGE.md:158) showing the with-assets form; note under the Excel output
  paragraph (USAGE.md:608 area) that asset tabs are opt-in.
- `docs/layers/presentation.md`: tab-order line (99-102) -> `<benchmark tab,
  plus risk-free when gated in; every asset tab only with
  --excel-results-with-assets>`; the `MetricsResult` bullet (61-62) that says
  `asset_metrics` keys "decide which per-asset tabs exist" -> keys are the
  candidates, `include_asset_tabs` and the exemptions decide; the risk-free
  gating paragraph (274-279) gains one sentence that the gate is unchanged
  under suppression; the hub-and-spoke guardrail bullet (562) notes asset
  spokes are opt-in since #314; document the Read Me conditional entry.
- `docs/decisions/2026-09.md` + `docs/DECISIONS.md` index line per D5.
- `src/tassall/presentation/cli.py` help/epilog: the flag's own help text is
  the only addition.

## Files

- `src/tassall/presentation/cli.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/excel.py`
- `tests/presentation/test_excel.py`
- `tests/presentation/test_cli_sweep.py`
- `tests/test_orchestrator.py`
- `docs/USAGE.md`, `docs/layers/presentation.md`, `docs/decisions/2026-09.md`,
  `docs/DECISIONS.md`

## Deferred

- Any per-model or global default for asset tabs (toml key / INI field) -
  add only if a real need appears.
- Any asset-count threshold.
- Trimming other large-universe surfaces (e.g. the Signals tabs' per-ticker
  columns) - not raised, not measured.
