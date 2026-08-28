# Hand-off log - #243 vectorize next_close execution-price sampling

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/243-fix-next-close-sampling-hot-loop/spec.md (on
branch fix/next-close-sampling-hot-loop, its first commit).
Scrutinize especially:
- The positional-prefix equivalence claim: that clipping full-index
  `searchsorted` anchor positions to `n_signal - 1` reproduces the current
  code's anchor-within-`signal_native` semantics for every edge (boundary
  before all natives, boundary past signal_end, n_signal == 0, anchor at the
  prefix's last element).
- Preservation of the #215 open-run fallback boundary: fallback applies to the
  last boundary iff its status is exactly NO_SUCCESSOR - never NO_ANCHOR or
  MISSING_PRICE - once statuses become boolean masks.
- Parity of the MISSING_PRICE conditions: `get_indexer` returning -1 vs the
  current `in execution_prices.index` check, and NaN-value handling, including
  tickers absent from `native_observations` or with empty series.
- Whether the two new tests plus the four existing unmodified
  TestNextCloseSampling tests actually pin the equivalence surface, or a gap
  remains (e.g. duplicate/unsorted native index assumptions, W vs ME
  boundary labels).
- xenon budget: the new per-ticker helper's complexity (max-absolute B,
  CC <= 10) given the mask logic plus the fallback.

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

## Spec review #1 (Codex, 2026-08-25)

- Blocking test gap: no existing or proposed test exercises the new
  `execution_prices.index.get_indexer(execution_dates) == -1` branch. The
  existing missing-price test covers a present execution row whose ticker
  value is NaN, while the foreign-union test covers the inverse condition (an
  execution-frame date absent from one ticker's native calendar). Add a case
  where the genuine native successor date is absent from
  `execution_prices.index`; it must stay NaN, and making it the final boundary
  of an `open_run` should also prove that this MISSING_PRICE condition does not
  receive the NO_SUCCESSOR fallback. Without this, an implementation can
  accidentally gather position `-1` or misclassify the missing row and still
  pass the stated suite.
- The positional-prefix equivalence claim is correct for a sorted, unique
  native index. `n_signal` is the prefix length, clipping to `n_signal - 1`
  reproduces the scalar search within that prefix, boundaries beyond
  `signal_end` select the prefix's last row, and `n_signal == 0` clips every
  anchor to `-1`. Computing NO_SUCCESSOR from `anchor_pos + 1` also leaves a
  nonempty-native NO_ANCHOR at execution position zero, so the two masks remain
  distinct. The implementation must restrict `take` and value gathering to
  positions that are neither NO_ANCHOR nor NO_SUCCESSOR.
- The sorted/unique assumption is an acceptable statement of the scalar
  helper's existing precondition, not a newly introduced behavior restriction:
  the current `searchsorted` already assumes monotonic order and its
  `get_indexer([anchor])` requires unique labels. Market Data sorts normalized
  source frames and spliced output. Duplicate or unsorted synthetic inputs do
  not need parity tests unless the scope is expanded to define new behavior for
  currently unsupported input.
- Correct the test inventory and preservation criterion. The current
  `TestNextCloseSampling` class has 14 test methods and collects 16 cases, not
  four tests. Some cover downstream clipping rather than the sampler directly,
  but all are part of the existing next-close regression surface. The spec
  should require every pre-existing test in the class to remain unmodified and
  pass. ME, W-FRI, D, and B labels are already represented there.
- The absent/empty `native_observations` behavior is clear in the design only
  if the existing caller-level `None`/empty guard is retained. Make that
  retention explicit in the implementation steps or cover missing and empty
  entries in the multi-ticker test so moving the guard into the helper cannot
  silently change the all-NaN-column result.
- The #215 boundary is otherwise specified correctly: fallback is gated only
  by the final boundary's NO_SUCCESSOR bit, so neither NO_ANCHOR nor either
  form of MISSING_PRICE qualifies. The proposed NO_ANCHOR test and the existing
  NaN-value test cover two of those exclusions once the missing-index test
  above is added.
- The xenon acceptance limit is usable, but its baseline note is inaccurate:
  current radon reports `_compute_execution_period_prices` at B (10), not CC 6,
  and `_execution_price_for_boundary` at A (5). Keep each modified/new helper at
  CC 10 or below as stated. The proposed mask formulation does not inherently
  exceed that budget.
- For exact empty-input preservation, the per-ticker helper should return an
  empty float result without indexing the last boundary when `boundaries` is
  empty. The scalar implementation currently returns an empty sampled frame in
  that case. This can be an explicit design sentence rather than another test
  if empty signal frames are outside validated runtime inputs.

NO-GO (add the missing-execution-index regression test and correct/strengthen
the existing-test preservation criterion; the remaining clarifications can be
folded into the same revision)

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/243-fix-next-close-sampling-hot-loop/spec.md (on
branch fix/next-close-sampling-hot-loop, now at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. All review #1
  findings were accepted; the changes are:
  - Tests: new case 2 covering the missing-execution-index branch
    (`get_indexer == -1`), including its exclusion from the open-run
    NO_SUCCESSOR fallback when it lands on the final boundary.
  - Tests: preservation criterion corrected to every pre-existing
    `TestNextCloseSampling` test (14 methods / 16 cases) unmodified and
    passing, replacing the wrong "four tests" count; acceptance criteria
    updated to match.
  - Tests: the multi-ticker case now also covers a ticker absent from
    `native_observations` and one with an empty series.
  - Design: explicit constraints that `take`/gathering is restricted to
    positions that are neither NO_ANCHOR nor NO_SUCCESSOR (never gathering a
    `-1`), that the caller-level None/empty native guard is retained as-is,
    and that empty boundaries return an empty result without touching the
    last-boundary fallback logic.
  - Constraints: xenon baseline corrected to
    `_compute_execution_period_prices` B (CC 10, at the ceiling) and
    `_execution_price_for_boundary` A (CC 5); requirement that every
    modified/new helper stays CC <= 10, extracting mask steps rather than
    growing the outer function.
- Confirm no review #1 finding was dropped or weakened in the fold, and that
  the new test wording pins the blocking gap as intended.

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

## Spec re-review #2 (Codex, 2026-08-25)

- Review #1 folded cleanly. The new missing-execution-index test now directly
  exercises `get_indexer == -1`, requires the sampled value to remain NaN, and
  places the condition at the final open-run boundary so misclassifying it as
  NO_SUCCESSOR would fail the test. Together with the existing present-row NaN
  test, both MISSING_PRICE paths are pinned.
- The mask constraints preserve the scalar status boundaries: native `take`
  excludes NO_ANCHOR and NO_SUCCESSOR positions, an execution-frame indexer of
  `-1` is never gathered, and only the final boundary's NO_SUCCESSOR bit can
  activate the #215 fallback. The NO_ANCHOR test separately pins the
  `n_signal == 0`/last-boundary exclusion.
- The caller-level `None`/empty guard and the mixed-calendar test now preserve
  absent and empty native series as all-NaN columns. The explicit empty-boundary
  constraint also preserves the scalar empty-frame result without indexing a
  nonexistent final boundary.
- The preservation criterion now accurately covers all 14 existing methods / 16
  collected cases in `TestNextCloseSampling`, unmodified, including ME, W-FRI,
  D, and B labels. No duplicate/unsorted parity case is needed because the
  revised helper documents the same sorted/unique precondition already required
  by the scalar implementation.
- The corrected radon baselines match the current code, and the explicit CC 10
  ceiling for every modified/new helper is sufficient to prevent the outer
  function from growing beyond the xenon budget.
- Non-blocking editorial cleanup: the Files section still says
  `tests/simulation/test_simulation.py` receives "two new tests", while the
  authoritative Tests section now specifies three. The three enumerated tests
  are clear and should all be implemented; changing that stale count to three
  would make the document internally consistent.
- No scope creep, layer-boundary conflict, or remaining correctness ambiguity
  blocks implementation.

GO (ready to implement as specced; implement all three enumerated new tests)

## Implement request (Claude, 2026-08-25)

Repo access assumed. The spec at
issues/243-fix-next-close-sampling-hot-loop/spec.md is the source of truth.
Emphasis: this is a behavior-preserving optimization - the sampled
execution-price frame must be identical before and after. Implement all three
enumerated new tests (re-review #2 flagged a stale "two" in the Files section;
it is corrected - three is authoritative). Run the temporary A/B equivalence
scaffold against a real next_close config (TDM in configs/tdm.ini is public)
and record the result in your hand-off entry, then delete the scaffold before
your final commit. Note the xenon ceiling: the outer function is already at
CC 10; extract mask-step helpers rather than growing it.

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
- Work on the existing branch fix/next-close-sampling-hot-loop (already
  created; the issue folder is its first commit). Commit your implementation
  there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-27)

- Replaced the per-(ticker, boundary) scalar sampler and status enum with a
  per-ticker vectorized helper. It computes the signal prefix once, searches all
  boundaries together, gathers only valid native successors and present
  execution-frame rows, preserves the distinct NO_ANCHOR / NO_SUCCESSOR /
  MISSING_PRICE outcomes as masks, and applies the #215 fallback only for a
  final-boundary NO_SUCCESSOR.
- Retained the caller-level absent/empty native guard and empty-boundary result.
  The helper documents the existing sorted, unique DatetimeIndex precondition.
- Added all three specified regressions: final open-run NO_ANCHOR, missing
  execution-index (`get_indexer == -1`) without fallback, and independent mixed
  native calendars including absent and empty ticker provenance. All 14
  pre-existing `TestNextCloseSampling` methods remained unmodified.
- Updated `docs/layers/simulation.md` to document per-ticker vectorized boundary
  sampling without changing execution semantics.
- Temporary real-data A/B scaffold (deleted before commit): public
  `tdm.ini:TDM-NC`, 379 boundaries x 5 tickers, old and new frames passed
  `pd.testing.assert_frame_equal(..., check_exact=True)`. Three direct scalar
  calls took 0.620698s; three vectorized calls had 0.012s cumulative sampler
  time. Three complete serial backtests succeeded in 0.972957s, with sampler
  cumulative time 0.012595s (1.295% of total, below the 5% target).
- Runtime verification: `.venv\Scripts\tassall.exe tdm.ini:TDM-NC --workers 1`
  completed successfully and printed the TDM-NC run summary.
- Verification gates: `python -m ruff format .` clean after formatting the two
  changed Python files; `python -m ruff check .` passed; strict
  `python -m mypy src/` passed (50 source files); `python -m pytest tests/`
  passed (2212 passed, 1 skipped); xenon passed at max-absolute B / max-modules
  B / max-average A, with `_compute_execution_period_prices` B (CC 6) and
  `_execution_prices_for_ticker` A (CC 4); `python -m pip_audit -r
  requirements.txt --desc` reported no known vulnerabilities.
- Existing unrelated config, documentation, spreadsheet, and reference-output
  worktree changes were preserved and excluded from this implementation.
