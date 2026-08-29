# Hand-off log - #258 MODEL benchmark references

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/258-feat-model-benchmark/spec.md (on branch
feat/model-benchmark, its first commit).
Scrutinize especially:
- The D5 coincide/dedup semantics: benchmark ref identical to a tickers
  constituent collapses to one column. Check every consumer that reads
  `model.benchmark_ticker.ticker` as a column name (Simulation, Analytics,
  Presentation/Excel) for assumptions that the benchmark column is distinct
  from traded columns; also check the alloc/dump surfaces.
- The D4 deletion of the unconditional benchmark line from
  `_reserved_reference_names`: confirm `real_names` truly covers every
  real-benchmark collision case today, and that no existing test or behavior
  depends on the deleted entry.
- The D6 orchestrator changes against the actual #245 code paths: the
  composite trigger, `_fetch_composite_prices` iteration order,
  `source_frequencies`/`live_indexes` bookkeeping for the benchmark ref, and
  whether the memo-cache key needs no change for the benchmark case.
- The D7 coverage-row extension: `_composite_coverage_rows` shape and whether
  emitting a benchmark row breaks any coverage-warning consumer or test.
- D2 uniform host frequency: confirm `validate_model_references`'s existing
  flow already produces this behavior for benchmark-only refs, or whether the
  placement rewrite (D1) accidentally short-circuits it.
- The `[ADM-MB]` sample: `MODEL|TDM` must resolve across the frozen-example
  catalog (configs/tdm.ini [TDM]) with the repo's default config_dir, and the
  imposed-window run must be viable from ADM's start_date.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-08-29)

Findings:

- **Blocking - D7/D8 promise a leading benchmark warning that the specified
  implementation cannot produce and that conflicts with the current coverage
  contract.** `_composite_coverage_rows` feeds `_emit_trailing_gaps`, which
  emits only `gap_type="trailing"`. `CoverageGap` and the 2026-08-14 decision
  explicitly say Market Data no longer produces leading gaps; Simulation owns
  leading selectability through `BacktestResult.leading_asset_shortfalls`.
  Simulation's TAA path considers effective universe members only, and its
  buy-and-hold path considers `model.tickers` only, so a benchmark-only MODEL
  ref is absent from that surface too. Its leading NaN returns are then filled
  with 0.0 by the existing benchmark-return path without any warning. Revise
  the spec to choose and specify one coherent behavior: either limit D7/D8 and
  the coverage acceptance test to trailing coverage, or design an explicit
  benchmark-leading diagnostic with its owning layer, contract, logging,
  presentation, tests, and documentation spelled out. The current claim that
  the existing D7 coverage warning handles a data-driven leading shortfall is
  false.

- **Blocking - D7 leaves open-run frontier semantics ambiguous.** Adding the
  MODEL benchmark row to the list passed to `_emit_trailing_gaps` makes its
  `data_end` participate in `max(valid_ends)`. On an open run, a benchmark that
  is fresher than the traded set will therefore create trailing warnings for
  traded constituents; real benchmarks remain excluded from that horizon.
  The spec must decide whether this MODEL-only asymmetry is intentional. If it
  is not, the design needs a way to diagnose the benchmark against the traded
  frontier without allowing it to define that frontier. Add an open-run test
  covering a benchmark ahead of and behind the traded set.

- The documentation/file scope misses two current source-of-truth statements
  that this feature makes stale. `CLAUDE.md` says only a PORTFOLIO ticker with
  source MODEL is legal, and the `Model` and `PriceData` docstrings in
  `src/tassall/contracts.py` describe MODEL columns as PORTFOLIO constituents
  only. Include those documentation updates even though no dataclass shape
  changes.

- The requested D5 downstream audit otherwise supports the design. Simulation
  de-duplicates the ticker-name union and inserts benchmark returns before
  per-asset returns; Allocation never adds a separate benchmark column;
  Analytics uses the one dynamic benchmark key; Presentation derives one asset
  sheet name and suppresses benchmark self-comparison charts; debug dumps emit
  the already-unified frames. Identical spelling is therefore sufficient for
  one column to serve both traded and benchmark roles.

- D4 is correct against the current code. `real_names` already reserves every
  non-MODEL top-level output-column name, including a real benchmark, while the
  unconditional benchmark entry is the only self-collision for a MODEL
  benchmark. Deleting it still preserves collisions against different real
  tickers and result worksheet names.

- D2 and D6 match the current flow: benchmark refs already enter
  `_reference_fields`, so the host-frequency and per-reference cadence checks
  run once placement admits them; the PriceData memo key already includes the
  full benchmark `TickerConfig`; and identical tickers/benchmark refs can skip
  the second synthetic build without changing the constituent memo key.
  `validate_frequency_compatibility` remains immediately after either fetch
  path.

- The sample reference is viable at the configuration layer. `[TDM]` resolves
  uniquely from `configs/tdm.ini`, both ADM and TDM use the default ME cadence,
  and both effective example windows start on 2008-01-01. The real networked
  CLI run remains an implementation acceptance check.

NO-GO (resolve the leading-coverage contradiction and open-run frontier
semantics, then update the missed guardrail/docstring scope).

## Spec-review request #2 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/258-feat-model-benchmark/spec.md (on branch
feat/model-benchmark, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. What changed:
- Both blockers resolved by DELETION, not a new diagnostic: D7 now excludes
  the MODEL benchmark column from composite coverage rows entirely
  (parity with real benchmarks; no Market Data code change at all), and D8
  now specifies real-benchmark-parity leading behavior (0.0 fill, no
  host-level warning), with the constituent run's own logs named as the
  diagnostic surface. Check the revised D7/D8 text is internally coherent
  and consistent with the 2026-08-14 coverage decision and the current
  Simulation benchmark-return path.
- Tests reworked to match: coverage-row tests replaced by exclusion tests
  (no benchmark row; open-run fresher-benchmark produces no spurious
  trailing warnings) and a D8 shortfall test asserting 0.0-fill parity.
  Check these are implementable against the current test surfaces.
- Docs scope now includes the contracts.py Model/PriceData docstrings and
  docs/USAGE.md's model-of-models section; CLAUDE.md was checked and
  carries no placement statement, so it is deliberately not in scope -
  confirm or refute that.
- market_data.py is out of the Files list; confirm nothing in the revised
  design still requires touching it.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #2 (Codex, 2026-08-29)

Findings:

- **Blocking - D7's no-Market-Data-change design drops the host model's normal
  trailing coverage diagnostics on TAA strategies.** `fetch_composite()` calls
  `self.fetch(..., _emit_coverage=False)` and then replaces those suppressed
  trailing records with `_composite_coverage_rows()`. That helper currently
  iterates only `model.tickers`, which was sufficient while the composite seam
  was PORTFOLIO-only. XDM/BAA models instead carry their checked assets in the
  possession/offensive/defensive fields, and commonly have an empty
  `model.tickers`. Once an XDM such as `[ADM-MB]` takes the composite path solely
  because its benchmark is MODEL-backed, its real universe's trailing gaps
  disappear. Internal-gap validation still runs in the nested real fetch, but
  the nonfatal trailing warnings do not survive. Revise D7 to preserve the same
  checked-role union as `_check_coverage` (`tickers` plus possession, offensive,
  and defensive) when rebuilding composite coverage rows, with deterministic
  de-duplication. This requires `market_data.py` and Market Data coverage tests
  to return to the implementation/file scope. Add a non-PORTFOLIO composite
  test in which a real universe ticker is stale and still produces its normal
  trailing gap; retain the fresher-benchmark open-run test to prove the
  benchmark neither defines the frontier nor creates extra gaps.

- D7 must describe exclusion by **role**, not absolute column exclusion. A
  distinct benchmark-only column contributes no coverage row, but under D5 a
  MODEL benchmark that coincides with `model.tickers` is still checked once in
  its independently checked traded role. The same is true today when a real
  benchmark also belongs to a checked universe. The current statements that
  the MODEL benchmark column is excluded and that coverage rows contain no row
  for it are therefore false in the coincide case. Clarify D7, Scope, and the
  test wording so the benchmark role adds no row while an independently checked
  role remains covered.

- The revised D8 behavior is coherent with current code and the 2026-08-14
  ownership decision. `_benchmark_period_returns` 0.0-fills leading NaNs, the
  host produces no benchmark-leading diagnostic, and the imposed constituent
  run logs its own checked assets' trailing and leading conditions before its
  result is converted to a synthetic series. The proposed late-start test is
  implementable through the unified Simulation frames.

- The documentation re-check supports the revised scope statement about
  `CLAUDE.md`: it contains the composite seam guardrail but no MODEL placement
  rule. No `CLAUDE.md` edit is required. Updating the `Model` and `PriceData`
  docstrings plus `docs/USAGE.md` is appropriate, alongside the already listed
  layer and architecture docs.

- The draft v1 findings on D2, D4, D5 downstream column sharing, D6 memoization,
  and the `[TDM]` sample resolution remain satisfied. No additional downstream
  Simulation, Analytics, Allocation, Presentation, or debug-dump code change is
  indicated.

NO-GO (preserve TAA host coverage on the newly generalized composite path and
clarify benchmark-role exclusion versus independently checked ticker roles).

## Spec-review request #3 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/258-feat-model-benchmark/spec.md (on branch
feat/model-benchmark, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. What changed:
- D7 rewritten per the blocker: `_composite_coverage_rows` now generalizes
  to the `_check_coverage` checked-role union (tickers + possession +
  offensive + defensive, in that order, first-occurrence de-duplication by
  column name), restoring non-PORTFOLIO hosts' trailing diagnostics on the
  composite path; market_data.py and its tests are back in scope/Files.
  Confirm the specified union and dedup order match `_check_coverage`'s
  actual checked set and that internal-gap validation is correctly
  described as unaffected.
- D7 exclusion is now stated by ROLE, not column: benchmark/risk-free/
  inflation roles contribute no row; the D5 coincide column is checked once
  via its traded role. Scope and the test wording updated to match.
  Confirm no remaining statement in the spec still claims absolute
  benchmark-column exclusion.
- New Market Data tests: stale-universe-ticker trailing gap on a
  non-PORTFOLIO composite; benchmark-role exclusion incl. the open-run
  fresher-benchmark frontier case; coincide single-check. Confirm they are
  implementable against the current coverage test surfaces.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #3 (Codex, 2026-08-29)

Findings:

- No blocking correctness, scope, layer-boundary, or acceptance-criteria gaps
  remain. D7 now restores the coverage behavior that the generalized composite
  trigger needs for XDM/BAA hosts.

- The specified checked-role union exactly matches `_check_coverage`'s set:
  `tickers`, possession, offensive, and defensive, de-duplicated by bare column
  name. Internal-gap validation is correctly described as unaffected because
  the nested `fetch(..., _emit_coverage=False)` still executes
  `_check_coverage`; that flag suppresses only returned trailing records.

- The proposed ordering is deterministic and preserves the composite helper's
  configured-order character, but it is not literally `_check_coverage`'s
  iteration order: `_check_coverage` builds a set and then sorts it
  alphabetically. This is non-blocking because frontier calculation is
  order-independent and coverage-gap ordering is the only observable
  difference. Tests and docs should assert the v3 role/config order, not imply
  alphabetical parity. A small shared checked-ticker helper would reduce future
  drift if it can be introduced without raising complexity.

- While generalizing `_composite_coverage_rows`, preserve `_check_coverage`'s
  absent-column behavior (`if ticker not in availability.columns: continue`).
  The current composite helper assumes every `model.tickers` column exists;
  extending its reach to all TAA roles is the right point to avoid turning a
  normally skipped absent configured column into a direct `.loc` `KeyError`.
  This is an implementation guard, not a scope expansion.

- No absolute benchmark-column exclusion remains. Scope, D7, tests, docs, and
  Deferred consistently say that the benchmark/risk-free/inflation roles add
  no row, while a shared column remains checked once through an independently
  checked traded/universe role. The stale-universe, fresher-benchmark open-run,
  and D5 coincide tests are all implementable through `fetch_composite` and its
  returned `coverage_gaps` (or the private row helper for the exact once-only
  assertion).

- D8 remains consistent with Simulation's current 0.0-filled benchmark-return
  path and the 2026-08-14 leading-coverage ownership decision. The revised
  Market Data, contracts/docstring, usage, layer-doc, architecture, and
  decision-log file scope is complete; `CLAUDE.md` has no MODEL placement
  statement and does not need an edit.

- The earlier confirmations still hold for D2, D4, D5 downstream column
  sharing, D6 orchestration/memoization, and the unique viable `[TDM]` sample
  reference.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at issues/258-feat-model-benchmark/spec.md is
the source of truth.
The spec is GO v4; review #3's two non-blocking notes (coverage-row
role/config ordering vs alphabetical, and the absent-column skip guard) are
folded into D7 - implement them as specced. Follow the Implementation
sequencing (Model Store validation first, then Orchestrator, then Market
Data, then config sample / docstrings / docs / decision-log entry). Watch
the xenon complexity budget in `_fetch_composite_prices`,
`_validate_reference_names`, and `_composite_coverage_rows`; extract helpers
rather than exceed max-absolute B / CC 10.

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
- Work on the existing branch feat/model-benchmark (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-29)

Implemented the GO v4 spec on `feat/model-benchmark`:

- Model Store now permits `MODEL|Section` in `benchmark_ticker` on every
  strategy while retaining PORTFOLIO-only placement for `tickers` and rejecting
  all other fields. Benchmark references reuse self/nesting/cadence/name safety
  checks, may share an identically spelled MODEL constituent column, and no
  longer self-collide in the reserved-name set.
- Orchestrator composite detection now includes MODEL benchmarks. Benchmark
  models run through the existing imposed-window/memoized constituent seam and
  produce the same anchored synthetic series; a coincident constituent is
  de-duplicated before the second run/build.
- Composite Market Data coverage now rebuilds the full checked-role union in
  deterministic role/config order, skips absent columns, excludes reference
  roles, and checks coincident columns once through their traded role.
- Added `[ADM-MB]` with `benchmark_ticker: MODEL|TDM`, updated the Model and
  PriceData contract docstrings, all named authoritative docs, and appended the
  #258 decision plus index entry.
- Added focused Model Store, integration, Analytics-through-benchmark, late
  benchmark, coverage-frontier, role-exclusion, coincide, and absent-column
  regression tests.

Verification:

- Focused changed-area suite: 391 passed.
- Full suite: 2290 passed, 1 skipped (`python -m pytest tests/ -v`).
- Real CLI: `.venv\Scripts\tassall.exe ADM-MB --excel-results` passed and
  wrote `ADM-MB_Results_20260829T144323_1.xlsx`; workbook inspection confirmed
  the `TDM` sheet and Parameters value `Benchmark Ticker = MODEL|TDM`.
- Plain regression CLI: `.venv\Scripts\tassall.exe ADM --excel-results`
  passed on the ordinary non-composite path with the same strategy final
  balance (7721) and CAGR (0.1157) as ADM-MB.
- `python -m ruff format .`: 85 files unchanged after formatting.
- `python -m ruff check .`: passed.
- `.venv\Scripts\python.exe -m mypy src`: passed, 46 source files.
- `.venv\Scripts\python.exe -m xenon --max-absolute B --max-modules B
  --max-average A src\`: passed.
- `.venv\Scripts\python.exe -m pip_audit -r requirements.txt --desc`: no known
  vulnerabilities.
- `git diff --check`: passed.
