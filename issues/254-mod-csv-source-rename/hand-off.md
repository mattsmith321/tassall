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
