# Hand-off log - #245 feat/model-of-models

## Spec-review request #1 (Claude, 2026-08-28)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/245-feat-model-of-models/spec.md (on branch
feat/model-of-models, its first commit).
Scrutinize especially:
- The PORTFOLIO leading-gap claim (spec D3): verify what
  `_build_portfolio_allocation` and Simulation's dead-zone clipping
  actually do today when one asset in a fixed-weight basket has leading
  NaNs. The spec asserts "all-assets-required" clipping with a flagged
  shortfall falls out of existing machinery - check whether that is true
  or needs new code the spec must name.
- The Market Data merge API (spec step 5): audit the full set of PriceData
  invariants against the current `MarketData.fetch()` construction
  (availability-before-ffill ordering, returns from ffilled prices,
  trading_calendar subset-of-prices.index, observation_bounds,
  coverage_gaps) and flag any invariant the spec's merge description
  misses or gets wrong. Also check the calendar-definer exclusion
  mechanism the spec assumes ("the same way off-calendar sources are
  excluded today") actually has a reusable hook.
- Frequency validation (spec D4): confirm `validate_frequency_compatibility`
  keys off `PriceData.source_frequencies` such that reporting a synthetic
  series' frequency as the constituent's trading_frequency really does
  reject finer composites; check weekly-alias handling (W vs W-FRI) for
  weekly constituents.
- The imposed-window path (spec D3): check how start/end/open_run/today
  resolution flows for a programmatically re-windowed Model - is there a
  clean existing path (e.g. what sweeps use to override dates) or does the
  spec understate this?
- The memo (spec D7): its keying vs the existing PriceData batch memo and
  the spawned-parallel worker model - is per-process memoization actually
  reachable in the paths sweeps take, and is the key (section, window,
  catalog) sufficient given `--set` overrides can alter a run?
- Sweep expansion for `portfolio_weights` (spec D7/tier 3): check whether
  `_expand_sweeps` / `_coerce_value` can already carry a space-separated
  int list; if not, whether the spec's "extend it minimally" is honest
  about the blast radius.
- The xenon complexity budget (max-absolute B, CC <= 10) for the merge
  routine and the orchestrator composition path.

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
