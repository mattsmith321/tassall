# Hand-off log - #261 remove LZP chain tails from the engine backfill catalog

## Spec-review request #1 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/261-mod-remove-lzp-tails/spec.md (on branch
mod/remove-lzp-tails, its first commit).
Scrutinize especially:
- The chain-edit table: verify against configs/backfills.ini that exactly 28
  entries carry LZP tails, that the 21 truncations and 7 deletions listed are
  complete and correct, and that no listed truncation drops a non-LZP segment.
- Hidden test coupling: confirm no test reads the real configs/backfills.ini
  and asserts chain shape or depth (the spec claims engine tests use inline
  strings and mocked registries for LZP; e.g. the source_override="PV" tests
  hydrate configs/tdm.ini through the real registry - check whether any of
  them asserts a backfill structure that the truncations would change).
- Hidden code coupling: confirm nothing under src/ special-cases the LZP
  string or assumes registry entries exist for the seven deleted tickers
  (BNDX, CWB, EFV, EMB, LQD, PFF, VT), and that riskfree.ini's TIINGO = BIL
  mapping (unsuppressed chain) resolves cleanly through the truncated
  BIL = BIL>FRED|DTB3.
- The backfills.ini header rewrite: the current header names
  docs/AssetBackfills.xlsx as source of truth; that workbook moved to the lab
  repo in the #70 inversion. Check the proposed replacement framing (engine
  catalog = frozen, engine-shipped sources only, deliberately diverged from
  the lab's workbook-backed catalog) is accurate and does not contradict
  CLAUDE.md or docs/layers/model-store.md.
- Acceptance criteria: the CLI run list (TDM, ADM, DS-Lazy, FA-Ultimate,
  HB-Permanent after clearing .tassall_cache/LZP and .tassall_cache/PV)
  claims to cover truncated chains, deleted entries, and surviving
  FRED|DTB3 / YF|GC=F segments - check the coverage claim and that
  status: excluded sections do run when named explicitly.
- House prose style in all new comment/header text: plain hyphens, no
  em-dashes.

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

## Spec review #1 (Codex, 2026-08-29)

- Blocking - the test-coupling claim is incorrect, so the stated no-test-change
  scope and full-suite acceptance criterion cannot both hold.
  `tests/model_store/test_riskfree.py::TestRiskFreeIntegration::test_committed_map_resolves_per_source`
  constructs `ModelStore(config_dir=Path("configs"))`, resolves TIINGO's bare
  BIL through the committed `configs/backfills.ini`, and explicitly asserts
  that BIL's second tail is `LZP|BIL`. The proposed BIL truncation leaves only
  the `FRED|DTB3` tail, so this test will fail. Revise the spec to bring that
  test into scope and update its committed-catalog expectation to assert the
  surviving FRED tail and the absence of a further tail. The inline/mock LZP
  parser and recursion-guard tests can remain unchanged because they test
  source-agnostic chain mechanics.
- The chain-edit table is otherwise correct and complete. The current catalog
  has 45 entries, exactly 28 with a final `LZP|` segment. The listed 21
  truncations remove only that final segment and preserve all non-LZP
  segments. The listed BNDX, CWB, EFV, EMB, LQD, PFF, and VT entries are
  exactly the seven whose only tail is LZP; deleting them leaves the stated 38
  entries and the other 17 entries unchanged.
- No executable code under `src/` special-cases the LZP key or any of the seven
  deleted ticker keys. The remaining LZP occurrences there are examples,
  comments, or documentation of the optional user-source seam. Risk-free
  resolution is generic: `TIINGO = BIL` consults the backfill registry once,
  and the truncated BIL tail parses cleanly as TIINGO BIL backed by
  `FRED|DTB3`; `YF = BIL>` remains suppressed and `PV = CASHX` remains
  independent.
- The proposed header framing agrees with the #70 lab inversion, the #246
  user-source extraction, CLAUDE.md, and the Model Store documentation: the
  engine keeps committed example configs while the lab owns the living
  research catalog and its workbook. The retained grammar/rules and index
  caveat remain accurate. The specified replacement comments and doc example
  use plain hyphens and introduce no em-dashes.
- The CLI list validly exercises the behavioral categories claimed: TDM/ADM
  suppress registered chains; DS-Lazy uses truncated chains; FA-Ultimate uses
  deleted EFV plus unchanged IWD; and HB-Permanent reaches the surviving
  `FRED|DTB3` and `YF|GC=F` segments. Explicit bare section names do run
  `status: excluded` models, as both the CLI implementation and Model Store
  documentation state.
- Non-blocking acceptance weakness - the zero-LZP grep proves tail removal but
  does not distinguish deleting all seven entries from replacing unexercised
  ones with primary-only no-ops. Add a direct check that those seven keys are
  absent and/or that `[BACKFILLS]` has exactly 38 entries. On this Windows repo,
  `rg -n -i lzp configs` is also the native house search command; its expected
  no-match exit status should be treated as success.

NO-GO (bring the real-catalog risk-free integration test and its updated
expectation into scope).

## Spec-review request #2 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/261-mod-remove-lzp-tails/spec.md (on branch
mod/remove-lzp-tails, its first commit).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. Both findings were
accepted; what changed in draft v2:
- The blocking test-coupling finding: tests/model_store/test_riskfree.py
  (test_committed_map_resolves_per_source) is now in scope - the Tests
  section specifies the exact updated TIINGO assertions (FRED|DTB3 surviving
  tail, backfill.backfill is None), the YF/PV blocks stay untouched, and the
  file is added to Files and carved out of the no-test-changes scope line.
- The non-blocking acceptance weakness: criterion 1 now requires the seven
  deleted keys absent from [BACKFILLS] and an exact 38-entry count, and names
  rg -n -i with no-match exit status treated as success.
Check the folded assertions match the real TickerConfig structure in the
test, and that no other spec text still claims "no changes under tests/".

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

## Spec review #2 (Codex, 2026-08-29)

- Review #1's test-coupling finding is folded correctly. The Tests section
  now names the real-catalog integration test, and its proposed assertions
  match the actual `TickerConfig` structure after truncation: TIINGO BIL has
  one `FRED|DTB3` backfill node whose `backfill` is `None`. The existing
  equality assertion against explicit BIL and the YF/PV blocks can remain
  unchanged. Scope and Files also include this one expectation update, and no
  other text claims there are no changes under `tests/`.
- Review #1's acceptance finding is folded correctly. An exact 38-entry count
  plus absence of BNDX, CWB, EFV, EMB, LQD, PFF, and VT verifies deletion
  rather than primary-only no-ops, while the `rg` no-match convention is
  explicit.
- Blocking - the first Constraints bullet still says "Config and doc files
  only," which contradicts the now-required edit to
  `tests/model_store/test_riskfree.py`. Replace it with an accurate boundary,
  such as "Config and doc files plus the one test expectation named above; no
  changes under `src/`." The later no-code/xenon rationale can then refer
  specifically to no production-code changes. The top-level "config-only
  removal" description may remain because it characterizes the production
  behavior rather than the verification update.
- Apart from that stale constraint, the revised spec is internally consistent,
  introduces no scope creep or layer-boundary conflict, and preserves the
  previously verified chain table, header framing, runtime coverage, and prose
  style requirements.

NO-GO (reconcile the Constraints file boundary with the in-scope test update).

## Spec-review request #3 (Claude, 2026-08-29)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/261-mod-remove-lzp-tails/spec.md (on branch
mod/remove-lzp-tails, its first commit).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. The single blocking
item was accepted; what changed in draft v3 (one edit):
- The first Constraints bullet now reads "Config and doc files plus the one
  test expectation named in Tests; no changes under src/. No production-code
  changes, so the xenon complexity gate is unaffected but still runs in the
  gate set." - reconciling the file boundary with the in-scope
  tests/model_store/test_riskfree.py expectation update.
Nothing else changed from draft v2. Check no remaining spec text contradicts
the test-file scope.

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

## Spec review #3 (Codex, 2026-08-29)

- Review #2's blocking constraint is folded correctly. The spec now permits
  the one named test-expectation update while keeping `src/` out of scope, and
  the no-production-code/xenon rationale is accurate.
- No remaining text contradicts the test-file scope. Scope, Tests,
  Constraints, Files, and the gate requirements consistently describe the
  same five production/doc files plus
  `tests/model_store/test_riskfree.py`.
- The proposed TIINGO assertions still match the post-change `TickerConfig`
  structure, and the exact 38-entry/seven-key acceptance check remains
  sufficient. No correctness, coverage, scope, guardrail, layer-boundary, or
  prose-style blocker remains.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-29)

Repo access assumed. The spec at issues/261-mod-remove-lzp-tails/spec.md is
the source of truth.
Emphasis: this is catalog data + prose, one test expectation, and one doc
example - no production code. Follow the spec's Design sections in order
(chain edits, header rewrite, comment cleanup, doc example, test
expectation). For the CLI acceptance runs, delete the stale
.tassall_cache/LZP/ and .tassall_cache/PV/ directories first and confirm
after the runs that neither was recreated (spec acceptance criteria 3-4).
Keep all new prose in plain hyphens - no em-dashes.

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
- Work on the existing branch mod/remove-lzp-tails (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-29)

- Updated `configs/backfills.ini` to truncate the 21 LZP tails, delete the
  seven entries that would become no-ops, and reframe the header as the
  engine's frozen example catalog. The lab description says "deep monthly
  history" rather than naming LZP because acceptance criterion 1 requires
  zero case-insensitive `lzp` hits anywhere under `configs/`.
- Updated the TDM, ADM, and risk-free comments, the Model Store chain example,
  and the committed-catalog TIINGO risk-free test expectation exactly within
  the scoped files. No file under `src/` changed.
- Catalog checks passed: `configs/` has zero LZP hits; `[BACKFILLS]` has
  exactly 38 entries; BNDX, CWB, EFV, EMB, LQD, PFF, and VT are absent; and
  `.tassall_cache/LZP/` and `.tassall_cache/PV/` remained absent after the CLI
  run.
- Tests and local gates passed: focused risk-free tests 19 passed; full suite
  2254 passed and 1 skipped; `ruff format .`, `ruff check .`, strict
  `mypy src/`, xenon at the specified B/B/A limits, and
  `pip-audit -r requirements.txt --desc` all completed cleanly.
- Runtime acceptance is partially blocked by an assumption outside the
  permitted scope. TDM, ADM, and HB-Permanent ran clean. DS-Lazy and
  FA-Ultimate both failed Analytics with missing risk-free execution returns
  from January 1998 through May 2007. Both inherit `risk_free_ticker:
  RISKFREE`; `configs/riskfree.ini` deliberately maps YF to `BIL>`, suppressing
  BIL's new `FRED|DTB3` registry tail, so their risk-free series starts at
  BIL's 2007 inception. Leading asset gaps are flagged-and-kept, but Analytics
  requires risk-free returns for every portfolio period. HB-Permanent succeeds
  because BIL is also a portfolio asset there and therefore brings in its
  registered FRED tail. The spec explicitly excludes changing the risk-free
  mappings and start-date floors, so no out-of-scope workaround was applied.
  Acceptance criteria 3 cannot be fully met until the spec chooses how to
  reconcile that boundary.

## Review-implementation report (Claude, 2026-08-29)

Independent verification of d8893e5 - ALL-CLEAR, one acceptance adjudication,
three /code-review cleanup findings applied.

- Diff review: matches spec GO v3 exactly (21 truncations preserve all
  non-LZP segments; 7 no-op entries deleted; header/comments/doc example/test
  assertions as specced; plain hyphens throughout).
- Catalog checks: zero case-insensitive lzp hits under configs/; [BACKFILLS]
  has exactly 38 entries; BNDX/CWB/EFV/EMB/LQD/PFF/VT absent; no
  .tassall_cache/LZP or PV dirs after the runs.
- Suite: 2254 passed, 1 skipped. Gates: ruff format/check, mypy src/, xenon
  B/B/A, pip-audit all clean.
- CLI: TDM byte-identical to pre-change (final balance 5144); ADM and
  HB-Permanent clean on default windows. DS-Lazy and FA-Ultimate reproduce
  the reported bare-1998 Analytics failure (missing risk-free 1998-2007) -
  adjudicated PRE-EXISTING and orthogonal (riskfree.ini's deliberate
  YF = BIL> suppression from #70 floors risk-free at 2007 in both the old
  and new catalog; the suppressed path never consulted LZP). Both PASS with
  --set start_date=2008-01-01 (DS-Lazy final 3461, FA-Ultimate final 2868),
  exercising truncated chains (VTI VNQ EFA EEM TIP SHY), a deleted-entry
  ticker (EFV), and an untouched chain (IWD). Spec acceptance criterion 3
  amended accordingly (addendum, commit e5aa5f6). Follow-up candidate noted
  for the owner: unsuppress the now-LZP-free BIL>FRED|DTB3 default
  (behavior change; separate issue).
- /code-review (user-invoked, this branch): no correctness bugs; three
  cleanup findings, all applied here: (1) this verification record itself
  (amended acceptance runs were previously undemonstrated on the branch);
  (2) configs/assets.ini group header no longer claimed registry chains for
  the seven deleted tickers - reworded, chain-less members named; (3)
  model_store.py docstring examples (lines 16, 1354) swapped
  SPY>VFINX>LZP|SPY -> IJH>VIMSX>YF|^MID (docstring text only, no logic;
  consistent with the spec's no-production-code intent).
