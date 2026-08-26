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
