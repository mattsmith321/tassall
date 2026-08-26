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
