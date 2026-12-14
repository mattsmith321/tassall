# Hand-off log - #346 `tassall --publish`: a static site of linked HTML reports

Append-only. Newest entry at the end.

## Spec-review request #1 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/346-feat-publish-html-site/spec.md (on branch
feat/publish-html-site, its first commit).
Scrutinize especially:

1. **The parallel path (D6, D13).** Report pages are written inside
   `_execute_loaded_run`, so under `--workers N` they are written by spawned
   workers into one shared build folder. Check that `SiteRequest` is picklable
   under spawn, that growing `RunTask` by one element is the right seam (and
   every place that builds or unpacks the tuple is covered), that concurrent
   writers cannot collide given the pre-run file-name check, and that
   `report_file` reaches the parent on the returned record.
2. **Reusing the Excel builders (D7).** The spec says `web.py` gets every table
   from `format_effective_window`, `build_summary_row`,
   `build_annual_hub_table`, `build_monthly_hub_table`, `build_metrics_table`,
   `build_allocation_table` and `build_parameters_table`. Confirm each is
   callable without workbook state and returns what D9 needs. Note where a
   builder returns non-numeric placeholders (for example `"N/A"` in
   `build_metrics_table`) that the JSON rules in D12 must survive. Confirm the
   one new public period-table builder can replace the private path inside
   `_build_monthly_hub_layout` without changing any workbook output.
3. **The display-only rule (D7) against D8 and D9.** Go section by section and
   flag anything the page is asked to show that no builder or contract field
   provides, since that would force arithmetic into `web.py` or `site.js`. In
   particular: the monthly grid for an `ME` model (is exactly one period per
   calendar month guaranteed, including the first and last partial periods?),
   the "Offense and defense" CAGR and max drawdown from `universe_metrics`, the
   open holding on the "Where it stands now" card, and the lede's start-year
   comparison when `start_date` strings carry asterisk decoration.
4. **`Model.title` from the INI `name:` key (D11).** Check for any conflict
   with how the model store treats raw keys, `[DEFAULT]` inheritance, the
   existing `--set name=...` rejection and its message, `_model_field_types`
   making a new `str` field settable, verify mode, and any test that
   enumerates or classifies `Model` fields.
5. **Pre-run checks on summary names (D3).** The checks run before hydration
   using `spec.display_name or section_name`. Confirm that always equals the
   `RunSummaryRecord.model_name` the run later produces (section-name casing,
   the file-folded display name for a section present in two files), and that
   `published_names` therefore matches what a `MODEL|` constituent names.
6. **The "compared" rule (D9).** The spec treats an `ASSET` model whose single
   traded ticker equals the benchmark ticker as its own benchmark. Check that
   against how the unified frames key the model, the benchmark and the per-asset
   column when they are the same ticker, and say whether the rule is right or
   needs a different test.
7. **Owned folders and the copy (D4, D5).** Look for any path where publish
   could delete or overwrite outside a marked folder: a destination inside the
   build folder or the reverse, the output folder itself configured as the
   destination, case-insensitive name clashes on Windows, a reserved name in the
   pages folder, an interrupted first copy. Say whether "marker copied first"
   is enough.
8. **The `[publish]` loader (D2).** Check the rules against the conventions in
   `config.py`, and estimate how many tests construct `AppConfig` directly and
   need the new field.
9. **Flag interactions (D1, D3, D5).** `--publish` with the Excel flags and
   their auto-open behaviour, with big-batch mode at 50 or more runs, and with
   `--dry-run`. Check that an exit status of 1 on a failed model fits how
   `main()` ends today and does not skip the summary block or the auto-open.
10. **Package data (D12).** Confirm the `pyproject.toml` package-data approach
    and `importlib.resources` work for this repo's editable install and pass
    strict mypy.
11. **Size and sequencing.** Say whether the five tiers are the right cut, and
    whether the xenon budget in `presentation/cli.py` and `orchestrator.py` is
    realistic as specified or needs the publish flow moved elsewhere.
12. **Claims about current behaviour.** The spec states as fact that
    `trades_report` exists only for monthly tactical models, that the Excel
    presenter already receives `Model`, that `name:` is ignored by the engine
    today, and that `--all` resolves 11 models at the engine root. Verify each.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs/AGENTS.md) and the relevant docs/layers/*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
