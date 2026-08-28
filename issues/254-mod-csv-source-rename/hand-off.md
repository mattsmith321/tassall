# Hand-off log - #254 mod/csv-source-rename

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/254-mod-csv-source-rename/spec.md (on branch
mod/csv-source-rename, its first commit).
Scrutinize especially:
- The path-resolution contract: `data_dir` stays the ROOT and `CsvSource`
  appends `CSV/` itself. Check every construction site (build_registry,
  tests, any fixture) for the double-append mistake the spec warns about,
  and confirm no caller passes an already-suffixed dir.
- The claimed blast radius of the `CUSTOM` -> `CSV` key rename: verify by
  grep that the spec's Files list is complete - especially any `"CUSTOM"`
  string literal in src/ or tests/ the spec missed (the spec claims the
  only src/ occurrences are custom_source.py, market_data/__init__.py, and
  base_source.py docstrings, and that cache pathing keys off
  `ticker_config.source` with no other literal).
- The inflation narrow-catch path (docs/layers/market-data.md ~166):
  confirm it keys on exception type, not the `"CUSTOM"` string, so the
  rename cannot silently change its behavior.
- Test-fixture fallout: fixtures that write ticker CSVs into a tmp
  data_dir must move them under `{tmp}/CSV/`; check the spec's test list
  against the actual fixtures for misses.
- The xenon complexity budget (max-absolute B, CC <= 10): the touched
  functions must stay within it.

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

## Spec review #1 (Codex, 2026-08-28)

- No blocking correctness or scope gaps found. The path contract matches the
  current construction flow: `Orchestrator` passes its root `data_dir` to
  `build_registry`, which is the only production `CustomSource` construction
  site, and no caller currently passes a source-suffixed directory. Having
  `CsvSource` append `CSV/` itself therefore avoids both semantic drift in
  `[paths] data_dir` and the warned-about double append.
- The source-key blast radius is complete. A repository-wide occurrence audit
  (excluding the issue artifacts, ignored caches/output, and git metadata)
  found the production literals only in `custom_source.py`,
  `market_data/__init__.py`, and the `base_source.py` mixed-frequency docstring.
  Every non-historical config, test, and documentation occurrence is in the
  spec's Files list. The `custom_data_dir` migration-compatibility assertions
  in `tests/test_config.py` are historical config-key coverage, not remnants of
  this source name, and correctly remain untouched.
- The file-layout fallout is covered. `test_custom_source.py` writes all of its
  temporary source files at the supplied root today, and
  `test_orchestrator.py::test_parallel_matches_serial_including_failure`
  likewise copies/writes ticker CSVs directly into a temporary `data_dir`.
  Both owning test files are listed, and the test requirements explicitly move
  such fixtures beneath `{root}/CSV/`. The committed-artifact tests continue to
  pass the root `data/`, which directly exercises the intended contract after
  the tracked files move.
- The optional-inflation behavior is independent of the registry spelling:
  `MarketData.fetch` catches `FileNotFoundError` and compares the failing
  `(ticker, source)` tuple with the configured inflation tuple; it contains no
  `"CUSTOM"` branch. Renaming both the config and registry key preserves the
  narrow catch, while malformed CSV `ValueError`s remain fatal as intended.
- Cache pathing is already source-token-driven:
  `Fetcher._fetch_one` passes `ticker_config.source` to
  `CacheUtil.cache_path`. The planned key change therefore yields
  `.tassall_cache/CSV/` without source-specific cache code, and leaving the old
  ignored directory orphaned is consistent with the stated no-migration scope.
- The implementation is mechanical within the xenon budget. The only touched
  source functions either retain their control flow or add one path segment;
  no proposed branch raises a function above CC 10.
- Non-blocking acceptance-criterion note: the proposed recursive grep should
  also exclude `.git` (for example, `--exclude-dir=.git`) so repository metadata
  cannot create environment-dependent binary/history matches. This does not
  affect the change's design or implementability.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-28)

Repo access assumed. The spec at issues/254-mod-csv-source-rename/spec.md is
the source of truth.
Follow the spec's Implementation order. Use `git mv` for the module rename
and the four data-file moves so history follows. Engine repo ONLY: the
spec's "Lab counterpart" section is explicitly not part of this
implementation. For the real-CLI-run bar, `tassall SAVINGS` from the repo
root is a suitable CSV-backed model; confirm the log shows the CSV source
and that `.tassall_cache/CSV/` populates.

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
- Work on the existing branch mod/csv-source-rename (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-28)

- Renamed `custom_source.py`/`CustomSource` to `csv_source.py`/`CsvSource` and
  replaced the built-in registry key with `CSV` without a `CUSTOM` alias.
  `CsvSource` keeps `data_dir` as the application root and appends `CSV/` when
  resolving ticker files.
- Moved the four tracked return-series files to `data/CSV/` with `git mv`, and
  updated the banking/test model configs to use `CSV` source tokens.
- Renamed and updated the source tests, nested every temporary CSV fixture under
  `{root}/CSV/`, added a direct root-path contract test, and updated registry,
  market-data, orchestrator, integration, model-store, and CLI-sweep coverage.
  The registry test confirms the removed legacy key is absent.
- Updated `CLAUDE.md`, repo/usage/architecture guidance, and the authoritative
  market-data layer documentation. Added the required append-only
  `docs/DECISIONS.md` entry recording the owner-authorized stable-key rename,
  lack of an alias, new data layout, and cache behavior.
- Legacy-token/path audit: the acceptance grep finds target legacy names only in
  `docs/DECISIONS.md`; old loose `data/{ticker}.csv` references likewise remain
  only in historical decision entries.
- Verification:
  - Targeted affected suite: 1,011 passed.
  - Full suite: 2,206 passed, 1 skipped (`python -m pytest tests/ -v`).
  - Ruff format check: 82 files already formatted; ruff check: clean.
  - Mypy strict check: clean across 46 source files.
  - Xenon (`--max-absolute B --max-modules B --max-average A`): clean.
  - Pip-audit: no known vulnerabilities.
  - `tassall SAVINGS --info`: exit 0; log showed
    `No cache: CSV / SAVINGS - fetching`, and
    `.tassall_cache/CSV/SAVINGS.csv` was populated.
- Removed the spec-authorized engine-workspace `.tassall_cache/CUSTOM/`
  directory after resolving and verifying its exact path. It was ignored cache
  data and is recoverable by re-fetching; the lab counterpart remains out of
  scope and untouched.
