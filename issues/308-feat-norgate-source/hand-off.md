# Hand-off log - #308 Norgate Data (ND) market data source

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-09-07)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/308-feat-norgate-source/spec.md (on branch
feat/norgate-source, its first commit).
Scrutinize especially:
- The norgatedata API surface was verified from the package's public docs
  (PyPI), not a live install: exact column names ("Unadjusted Close",
  "Dividend", "Turnover"), enum names (StockPriceAdjustmentType.TOTALRETURN,
  PaddingType.NONE), price_timeseries parameter names, and status()
  semantics. If norgatedata is installed locally, check against it;
  otherwise flag anything that looks off.
- The optional-column NaN-fill in _fetch_raw versus the
  BaseSource._normalize missing-column ValueError path: confirm the fill
  list covers exactly what COLUMN_ORDER demands for instruments that lack
  stock-only columns (index symbols like $SPX must fetch cleanly).
- Registration gating: the lazy import inside NorgateDataSource.__init__
  plus the narrow ModuleNotFoundError guard in build_registry. Confirm no
  module-top import of norgatedata can defeat the guard, and that the
  exc.name check does not swallow unrelated missing modules.
- Test strategy: all tests must pass with norgatedata absent (CI has no
  NDU). Check the sys.modules stubbing approach for cross-test leakage and
  import-caching pitfalls given the lazy import.
- mypy strict over a stub-less, lazily-imported optional module; the xenon
  complexity budget (max-absolute B, CC <= 10) for _fetch_raw with its
  liveness check, no-data check, NaN-fill, and adj_close duplication steps.
- The claim that ND|$SPX needs no parser or cache changes (spec cites
  model_store.py _parse_ticker and cache.py cache_path); confirm against
  the code, including the Windows filename claim for "$SPX.csv".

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
