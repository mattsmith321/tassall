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

## Spec review #1 (Codex, 2026-09-07)

- **Blocking - the optional dependency definition and file plan violate the
  repository dependency/lock guardrail.** The spec requires
  `norgate = ["norgatedata"]`, with no `>=` compatibility floor, and omits
  `requirements.txt` from both Implementation and Files. `docs/AGENTS.md`
  requires runtime dependencies to have `>=` floors and to be represented in
  the committed, audited lock. This is materially relevant rather than merely
  mechanical: the adapter relies on the current `timeseriesformat` keyword,
  while older published Norgate releases documented `format`; an already
  installed old release would satisfy an unversioned extra and then fail at
  runtime. Revise the spec to choose a verified compatible floor (the current
  official 1.0.74/1.0.77 docs support the proposed call) and state how the
  optional extra participates in lock regeneration/audit - for example by
  compiling with the `norgate` extra and including `requirements.txt`, or by
  recording an explicit owner-approved exception/alternative lock strategy.
- **Blocking - acceptance case 9 names a nonexistent cache API.** `CacheKey`
  in `fetcher.py` is only the type alias `tuple[str, str]`; it has no
  `cache_path` method. The verified implementation surface is
  `CacheUtil.cache_path(...)` in `cache.py`. Replace `CacheKey.cache_path` in
  the test requirement with `CacheUtil.cache_path` (the Design section's path
  claim itself is correct). I verified that `_parse_ticker("ND|$SPX", "YF")`
  preserves `$SPX` verbatim and that the resulting path is
  `cache/ND/$SPX.csv`; `$` is legal in Windows and POSIX filenames.
- **Test clarification - make the narrow-guard test mechanism explicit.** A
  `ModuleType("norgatedata")` planted in `sys.modules` cannot itself raise an
  inner-dependency error during `NorgateDataSource.__init__`, because the
  proposed constructor only imports and stores the module without touching an
  attribute. Test case 2 should instead patch the import path (selectively) or
  patch the registry-bound `NorgateDataSource` constructor to raise
  `ModuleNotFoundError(name="some_inner_dep")`. The absent case can use the
  established hermetic `sys.modules["norgatedata"] = None` pattern; Python
  reports `exc.name == "norgatedata"`, and pytest's monkeypatch restores it, so
  the lazy import does not create cross-test leakage.
- The current official Norgate documentation otherwise confirms the proposed
  API surface: `status()` returns a boolean for NDU liveness; the adjustment
  and padding enums are `StockPriceAdjustmentType.TOTALRETURN` and
  `PaddingType.NONE`; `price_timeseries` accepts `interval` and
  `timeseriesformat`; and its always-present OHLC plus optional `Volume`,
  `Turnover`, `Unadjusted Close`, and `Dividend` columns match the spec. Filling
  exactly `Volume`, `Unadjusted Close`, and `Dividend` covers every optional
  member of the proposed `COLUMN_ORDER`; dropping `Turnover` is consistent.
- The lazy-import/registration architecture is sound: importing
  `NorgateDataSource` from the registry module does not import `norgatedata` if
  the new source module keeps the third-party import inside `__init__`, and the
  `exc.name` check preserves unrelated `ModuleNotFoundError`s. The proposed
  `_fetch_raw` remains within the Market Data source boundary and should fit
  the mypy/xenon gates. `norgatedata` is not installed in this review
  environment, so live-package introspection and an NDU call were not
  available; the public API was checked against Norgate's current PyPI
  documentation instead.

NO-GO (resolve the dependency floor/lock treatment and the invalid cache test API; clarify the inner-import test seam while revising)

## Spec-review request #2 (Claude, 2026-09-07)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/308-feat-norgate-source/spec.md (on branch
feat/norgate-source, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. What changed:
- Dependency floor and lock treatment (your blocking finding 1): the extra is
  now `norgatedata>=1.0.77` (verified live on this machine 2026-09-07:
  package installed in the venv, `norgatedata.status()` returns True with
  NDU running), and the lock strategy is owner-approved option 1 - the lock
  compile gains `--extra norgate`, `requirements.txt` is regenerated and
  committed (adds pinned norgatedata + logbook), and the documented command
  is updated in docs/AGENTS.md and the audit.yml comment. CI still installs
  only .[dev]. A plumbing-prerequisite note was added to Design and the
  runtime-surface acceptance criterion now unconditionally expects the real
  CLI run.
- Cache API in test case 9 (your blocking finding 2): corrected to
  CacheUtil.cache_path in cache.py, with a note that CacheKey is a tuple
  alias.
- Narrow-guard test mechanism (your clarification): test cases 1 and 2 now
  name the mechanisms explicitly (monkeypatch sys.modules None-entry for the
  absent case; patching the registry-bound constructor / import seam to
  raise ModuleNotFoundError(name="some_inner_dep") for the propagation
  case).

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

## Spec review #2 (Codex, 2026-09-07)

- Review #1 is folded cleanly. The optional dependency now has the verified
  `norgatedata>=1.0.77` floor, the owner-approved lock strategy compiles the
  `norgate` extra into `requirements.txt` for audit coverage, and the spec
  includes every resulting code, lock, workflow-comment, and documentation
  file. Keeping CI installs at `.[dev]` means a constraint entry for the pure
  Python Norgate wheel does not install or import the optional package during
  ordinary CI tests.
- Acceptance case 9 now correctly exercises `CacheUtil.cache_path`; the note
  accurately distinguishes it from the `CacheKey = tuple[str, str]` type
  alias. The previously verified parser and filename behavior remains correct.
- The registration tests now name workable hermetic seams. A
  `sys.modules["norgatedata"] = None` entry produces
  `ModuleNotFoundError.name == "norgatedata"` for the true-absence branch,
  while patching the registry-bound constructor/import seam can exercise an
  unrelated missing dependency without requiring a real import-body failure.
  These mechanisms restore cleanly under pytest's `monkeypatch` fixture.
- I verified the installed package in `.venv` directly: it is
  `norgatedata` 1.0.77, `status()` returned `True`, and the live
  `price_timeseries` signature contains the exact proposed adjustment,
  padding, interval, and `timeseriesformat` parameters. A real TOTALRETURN,
  no-padding daily fetch returned the documented eight columns for `SPY`; a
  real `$SPX` fetch returned OHLC plus `Volume` and `Turnover`, omitting only
  `Unadjusted Close` and `Dividend`. The proposed three-column optional fill
  therefore covers the observed index shape exactly, and dropping `Turnover`
  remains correct.
- A strict-mypy probe of the proposed lazy module storage and DataFrame return
  pattern passed under the repository configuration. No new correctness,
  scope, layer-boundary, test, or complexity blocker was found.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-07)

Repo access assumed. The spec at issues/308-feat-norgate-source/spec.md is the
source of truth.
Follow the Implementation sequence in the spec. Two points of emphasis: after
adding the `norgate` extra, regenerate and commit the lock with
`uv pip compile pyproject.toml --extra norgate -o requirements.txt`; and the
runtime-surface acceptance run uses a scratch model INI (not committed) on
`ND|SPY` - NDU is confirmed running on this machine, so include that real run's
outcome in your report.

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/norgate-source (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-07)

- Added `NorgateDataSource`, with a lazy `norgatedata` import, per-fetch NDU
  liveness check, daily TOTALRETURN/no-padding fetch contract, explicit no-data
  failure, optional stock-column NaN fill, and adjusted `Close` duplication
  into canonical `adj_close`.
- Registered the stable `ND` key behind the narrow package-absence guard. An
  unrelated `ModuleNotFoundError` still propagates, while installations without
  the optional package retain the existing registry behavior plus an actionable
  warning.
- Added the `norgate` extra at `norgatedata>=1.0.77` and regenerated
  `requirements.txt` with
  `.venv\Scripts\uv.exe pip compile pyproject.toml --extra norgate -o requirements.txt`.
  The lock now pins `norgatedata==1.0.77` and `logbook==1.10.1`; the documented
  regeneration command and audit-workflow comment now include the extra.
- Added hermetic source/registry coverage for package absence, the narrow
  import guard, registration/frequency, stock and index schemas, NDU failure,
  None/empty responses, the exact API call, and `$SPX` parser/cache behavior.
- Updated the source roster and behavior in `docs/layers/market-data.md`, the
  model-authoring source enumeration, the defaults comment, and the September
  decision shard/index. Point-in-time constituents and adjustment
  configurability remain deferred.
- Real runtime acceptance passed with NDU running and a temporary ASSET model
  using `ND|SPY>` (the trailing `>` explicitly suppressed the repository's
  normal SPY-to-VFINX backfill for this isolated source check). Command:
  `.venv\Scripts\tassall.exe issue-308-norgate-scratch.ini:ND-SPY-Scratch --info --force-refresh`.
  It performed a fresh `ND / SPY` fetch and completed 2020-01-01 through
  2022-12-31 with Data Source `ND`, final balance 12464, and CAGR 0.0762. The
  scratch INI was deleted and was not committed.

Verification:
- `ruff format .`: clean (91 files unchanged after formatting the new files).
- `ruff check .`: all checks passed.
- `mypy src/`: success, 48 source files checked.
- `xenon --max-absolute B --max-modules B --max-average A src/`: passed.
- Focused tests: 23 passed.
- `python -m pytest tests/`: 2508 passed, 1 skipped in 40.37s.
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- `git diff --check`: clean.

## Fix request #1 (Claude, 2026-09-07)

Repo access assumed. The spec at issues/308-feat-norgate-source/spec.md is the
source of truth.
A /code-review pass on the branch produced three confirmed findings, now folded
into the spec (Status: GO v3). Fix these specific gaps in the existing
implementation:
1. Registration must not import norgatedata (its module body probes NDU, calls
   pypi.python.org with no timeout, and pushes logbook stdout handlers into
   every run). Replace the constructor-import + ModuleNotFoundError guard with
   the spec's revised design: build_registry gates on
   importlib.util.find_spec("norgatedata") without importing, and the source
   defers the real import to first fetch via a cached accessor. Rework test
   cases 1-3 per the spec's revised mechanisms, including the new
   side-effect-free registration regression test.
2. Wrap the price_timeseries call: the package raises a bare message-less
   ValueError on an NDU 404 (unknown symbol), so catch ValueError and re-raise
   naming the ticker (chained). New test case 10.
3. The package calls sys.exit() after exhausting internal retries when NDU
   dies between the status() gate and the fetch; catch SystemExit and re-raise
   as the NDU-infrastructure RuntimeError (chained). New test case 11.
Also true up the branch's own docs per the spec's Docs fix-round bullet
(docs/layers/market-data.md ND paragraph, including the note appended in
review, and the #308 entry in docs/decisions/2026-09.md).

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change.

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- for a change with a runtime surface, a real CLI run, not just unit tests
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/norgate-source (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Fix report #1 (Codex, 2026-09-07)

- Replaced eager package import during `NorgateDataSource` construction with a
  cached first-fetch accessor. `build_registry()` now uses
  `importlib.util.find_spec("norgatedata")` to gate `ND` registration without
  importing the package, probing NDU, or triggering package import-time side
  effects.
- Wrapped Norgate fetch failures at the adapter boundary. A package
  `ValueError` now becomes a ticker-specific no-data `ValueError`, and a
  package `SystemExit` now becomes the NDU-not-running `RuntimeError`; both
  conversions retain the original exception as their explicit cause.
- Reworked the registration tests around the presence-check seam, including a
  regression assertion that constructing the registry does not add
  `norgatedata` to `sys.modules`. Added lazy first-fetch coverage and explicit
  cause-preservation coverage for both failure conversions.
- Updated the Market Data layer documentation with the presence-gated/lazy
  import lifecycle and failure conversions. Amended the unmerged #308 decision
  entry from import-gated to presence-gated behavior.
- Real runtime acceptance passed with NDU running and a temporary root-level
  ASSET model using `ND|SPY>` plus CSV cash auxiliaries. Command:
  `.venv\Scripts\tassall.exe --config-dir . issue-308-norgate-scratch.ini:ND-SPY-Scratch --info --force-refresh`.
  The package initialized only after the fetch began, `ND / SPY` refreshed,
  and the 2020-01-01 through 2022-12-31 run completed with Data Source `ND`,
  final balance 12464, and CAGR 0.0762. The scratch INI was deleted and was not
  committed.

Verification:
- Focused Market Data tests: 25 passed.
- `ruff format --check .`: 91 files already formatted.
- `ruff check .`: all checks passed.
- `mypy src/`: success, 48 source files checked.
- `python -m pytest tests/`: 2510 passed, 1 skipped in 71.80s.
- `xenon --max-absolute B --max-modules B --max-average A src/`: passed.
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- `git diff --check`: clean.
