# Hand-off log - #260 timestamp_format relocation

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/260-mod-timestamp-format-app-config/spec.md (on
branch mod/timestamp-format-app-config, its first commit).
Scrutinize especially:
- the parallel-worker seam: per-run IDs are built in _run_one_spec, which
  executes inside worker processes rebuilt via
  Orchestrator.from_config(OrchestratorConfig); confirm the spec's field
  additions actually cover every path a run ID is minted on, and that no
  other run-ID or timestamp site exists in src/ beyond orchestrator.py:265
  and :338
- the bad-value validation design in _timestamp_format: the fixed probe
  datetime, the ValueError-collapse into the warn path, and the
  filename-illegal character set - platform-dependence of strftime failures
  and whether the probe can miss a format that later renders an illegal
  character (e.g. locale-dependent directives like %c)
- the removal side: whether deleting the required-default breaks the
  DECISIONS-recorded shared-defaults contract anywhere else (error-message
  tests, defaults-file validation), and that a stale timestamp_format: line
  in a user INI is genuinely inert through ModelStore hydration
- the re-keyed cascade test (test_model_store.py:1168-1201): confirm
  benchmark_ticker is a valid probe key for the three-tier cascade and the
  mechanism coverage survives
- fresh-install equivalence: shipped default %Y%m%dT%H%M%S must reproduce
  today's behavior exactly, including the batch summary workbook name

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

- **Blocking — the prescribed `strftime` exception test is platform-dependent
  and conflicts with the stated acceptance policy.** A trailing lone `"%"`
  raises `ValueError` on this Windows/Python runtime, but `strftime` behavior is
  delegated to the platform C library and a lone percent is passed through as
  `"%"` on common POSIX/glibc runtimes. All repository CI jobs run on
  `ubuntu-latest`. Under the proposed helper, that POSIX result is non-empty and
  filename-safe, so it is correctly accepted according to owner decision 2
  (unknown/pass-through directives are allowed), while the specified test
  expects a warning and fallback. Make the exception-path test deterministic,
  for example by replacing the module probe with a stub whose `strftime`
  raises `ValueError`, rather than assigning portable semantics to a lone
  percent. Keep separate value-based cases for empty/whitespace and illegal
  rendered characters.
- **Blocking — the CLI acceptance commands cannot verify the artifacts they
  claim to verify.** Plain `tassall TDM` calls `run_batch` with all three Excel
  flags false; it creates neither a per-run results workbook nor a batch summary
  workbook. The second plain run therefore also cannot demonstrate custom
  formatting in “both the per-run and batch/summary names.” Specify executable
  commands/flags (and the expected artifacts or captured INFO run IDs) that
  actually exercise both surfaces, such as an Excel-results plus Excel-summary
  run, and account for the CLI's auto-open behavior.
- **Blocking — the Model-removal acceptance command always fails before the
  asserted condition can be checked.** `Model` requires `name`, `description`,
  and `strategy`; `Model()` raises `TypeError` today and will continue to do so.
  Replace this with an executable assertion such as checking
  `"timestamp_format" not in Model.__dataclass_fields__`, or instantiate a
  minimally valid `Model(name=..., description=..., strategy=...)` and assert
  `not hasattr(...)`.
- **Test gap — explicitly preserve the stale-INI compatibility promise.** The
  implementation analysis is correct that ModelStore reads only known fields,
  so a stale section-local or default `timestamp_format:` line becomes inert.
  However, the listed fallout mostly removes such lines. Add one focused
  hydration test that leaves a stale line present, successfully hydrates, and
  confirms the resulting `Model` has no `timestamp_format` field. This guards
  the migration behavior stated as an owner-approved decision.
- The timestamp/run-ID seam otherwise checks out. The only timestamp-formatting
  sites in `src/` are the batch ID at `orchestrator.py:265` and the per-run ID
  at `orchestrator.py:338`; serial and spawned-worker execution both reach
  `_run_one_spec`, and carrying the value through `_worker_config()` and
  `from_config()` covers the worker rebuild. There are two other intentionally
  different sites: `orchestrator.py:555` stores an unformatted semantic
  `RunContext.timestamp`, and `analytics.py:339` creates a test-friendly,
  non-timestamped fallback run ID for direct Analytics callers. Neither should
  consume this setting; the spec's “both hardcoded sites” wording is correct
  when read specifically as timestamp-formatting sites.
- The removal side is consistent with the current contracts. Deleting the
  `_parse_core` entry is sufficient to remove the required-default behavior;
  no unknown-key validation exists that would reject stale INI values. The
  planned newest-first `DECISIONS.md` addendum properly supersedes only
  `timestamp_format` while preserving the remaining shared-defaults contract.
- Re-keying the cascade test to `benchmark_ticker` preserves the mechanism
  coverage. It is a default-owned string parsed as `TickerConfig`; the test
  should use valid distinct ticker tokens at all three tiers and compare
  `.benchmark_ticker.ticker` (and, if source-qualified tokens are used, the
  source as well).
- The fresh-install default `%Y%m%dT%H%M%S` is exactly the format hardcoded at
  both current Orchestrator sites, so per-run workbooks, debug workbooks, and
  the batch summary inherit today's format unchanged. The old model default
  `%Y%m%d_%H%M%S` is indeed never read by those sites.
- The fixed probe and illegal-character scan are acceptable within the spec's
  explicitly best-effort boundary. Locale-dependent directives can only be
  validated for the locale and probe value active at load time, so the docs
  should not promise stronger guarantees than “probe-rendered usable” or imply
  that every future locale/date rendering is proven safe.

NO-GO (fix the three blocking test/acceptance items above; add the stale-INI
regression coverage while revising the test plan).

## Spec-review request #2 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/260-mod-timestamp-format-app-config/spec.md (on
branch mod/timestamp-format-app-config, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three blocking
items and the stale-INI test gap were accepted and folded; the design itself
is unchanged. What changed in draft v2:
- the strftime ValueError test case no longer relies on a lone trailing "%";
  it monkeypatches tassall.config._TIMESTAMP_PROBE with a stub whose
  strftime raises ValueError, keeping the empty/whitespace and
  illegal-character cases as separate platform-independent value tests
- the CLI acceptance commands are now
  "tassall TDM --excel-results --excel-summary --info" (both runs), verifying
  logged batch + per-run run_id lines and both workbook filenames, with the
  auto-open behavior acknowledged as unsuppressed
- the Model-removal acceptance check is now a __dataclass_fields__ assertion
  instead of the invalid bare Model() construction
- a focused stale-INI regression test was added (stale timestamp_format line
  remains in the fixture, hydration succeeds, Model lacks the field)
- advisory folds: USAGE.md wording capped at best-effort probe-render
  guarantees; the re-keyed cascade test now specifies valid distinct ticker
  tokens and TickerConfig-aware comparisons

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

## Spec re-review #2 (Codex, 2026-08-29)

Findings:

- Review #1's three blocking items are folded cleanly. Replacing the probe with
  a stub whose `strftime` raises `ValueError` makes that branch deterministic
  on both the Windows development host and the Ubuntu CI runners, while the
  separate rendered-value cases preserve the owner-approved pass-through
  semantics.
- The revised real-CLI acceptance command actually exercises both naming
  surfaces: `--excel-results` writes the per-run workbook,
  `--excel-summary` writes the batch workbook, and `--info` exposes both run
  IDs. The acknowledged auto-open behavior matches the current CLI. The
  temporary custom value must of course be restored to the shipped
  `%Y%m%dT%H%M%S` before committing, as the spec's `tassall.toml` design
  requires.
- The `Model.__dataclass_fields__` assertion is executable without supplying
  the three required constructor arguments and directly verifies removal of
  the contract field. The added stale-INI hydration test independently pins
  the promised compatibility behavior rather than merely relying on removed
  fixture lines.
- The cascade-test clarification is sufficient: distinct valid ticker tokens
  and `TickerConfig`-aware assertions preserve section, file-default, and
  global-default precedence coverage.
- The worker seam, fresh-install default, ModelStore removal, documentation
  scope, and layer boundaries remain correct as assessed in review #1. No new
  scope creep or ambiguity was introduced.
- Mechanical existing-test updates remain discoverable and in scope: the
  committed-TOML exact mapping, CLI Orchestrator keyword assertion, and direct
  `OrchestratorConfig` construction will need the new field. These do not need
  further spec revision because the contract/pass-through requirements and
  listed test files already cover them.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at
issues/260-mod-timestamp-format-app-config/spec.md is the source of truth.
Suggested order (squashed at close, so for reviewability only): the add first
(loader + contracts + Orchestrator + CLI wiring), then the model-surface
removal and its test fallout, then docs. Watch the complexity budget in
config.py: the _timestamp_format helper exists to keep load_app_config under
the xenon B gate. Remember the mechanical existing-test updates review #2
flagged: the committed-TOML exact-mapping test, the CLI Orchestrator keyword
assertion, and any direct OrchestratorConfig constructions all gain the new
field. Restore tassall.toml to the shipped default after the custom-format
acceptance run.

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
- Work on the existing branch mod/timestamp-format-app-config (already
  created; the issue folder is its first commit). Commit your implementation
  there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-29)

Implemented the approved v2 spec on `mod/timestamp-format-app-config`.

Changes:

- Added validated `output.timestamp_format` application configuration with the
  shipped `%Y%m%dT%H%M%S` default, typed errors for non-strings, and
  warn-and-default handling for unusable probe renders.
- Added the setting to `AppConfig` and the picklable `OrchestratorConfig`,
  injected it from the CLI, preserved it across worker rebuilds, and applied it
  to both batch and per-run ID timestamps.
- Removed `Model.timestamp_format`, ModelStore hydration/required-default
  ownership, and the old `configs/defaults.ini` value. Added explicit coverage
  that missing values hydrate and stale user-INI values remain inert.
- Re-keyed the three-tier defaults cascade test to parsed
  `benchmark_ticker` values and removed the model-field fallout from fixtures.
- Added loader validation, unknown-key, custom run-ID, summary filename, CLI
  injection, and worker round-trip tests.
- Added the shipped `[output]` table and updated Model Store, usage, and
  architectural decision documentation. The temporary custom acceptance value
  was restored to `%Y%m%dT%H%M%S` before this report.

Verification:

- `python -m ruff format .` / `python -m ruff format --check .`: clean (84
  files already formatted on final check).
- `python -m ruff check .`: clean.
- `.venv\Scripts\python.exe -m mypy src\`: clean (46 source files).
- Focused tests: 911 passed.
- Full suite: 2,265 passed, 1 skipped in 34.27s.
- Xenon (`--max-absolute B --max-modules B --max-average A src\`): clean.
- `pip-audit -r requirements.txt --desc`: no known vulnerabilities.
- Model contract assertion passed:
  `timestamp_format not in Model.__dataclass_fields__`.
- Real CLI, shipped default:
  `.venv\Scripts\tassall.exe TDM --excel-results --excel-summary --info`
  produced/logged `TDM_Results_20260829T102037_1.xlsx` and
  `batch_Results_20260829T102037_Summary.xlsx`.
- Real CLI, temporary `%Y%m%d_%H%M%S` value: the same command produced/logged
  `TDM_Results_20260829_102049_1.xlsx` and
  `batch_Results_20260829_102049_Summary.xlsx`.
