# Hand-off log - #199 point-in-time universe membership

## Spec-review request #1 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, its first commit).
Scrutinize especially:
- The availability-mask generalization (D5): multi-window masking must compose
  correctly with the existing NaN mask and valid_from/valid_to bounds, and the
  mask is built BEFORE the general ffill - confirm the spec's claims against
  MarketData.fetch ordering and that no consumer of availability breaks on the
  new False regions (indicators masking, simulation dead-period detection,
  buy-and-hold eligibility, orchestrator --excel-dump).
- Ticker-keyed config maps: `_build_availability_mask` and
  `_partial_candidates` key configs by bare ticker (last-wins on collision).
  Verify the D4 role-disjointness validation actually closes every collision
  path (including risk-free/benchmark/inflation reference tickers and the
  #245/#258 composite synthetic columns), or flag the ones it misses.
- The three warning-suppression seams (D6) against the #292 partial-last-row
  machinery and the #216/#283-adjacent coverage logic: suppressing
  membership-explained noise must not suppress genuine member-without-data
  flags, and must not regress any existing test pinning those diagnostics.
- D8's new PORTFOLIO weight-row builder against SimulationLayer's
  beginning-of-period weights contract (weights[t] dotted with
  asset_return[t]): drift/renormalization timing, the per-ticker NaN freeze,
  dead-period (all-NaN row) handling, and that the static-list and composite
  paths are provably untouched.
- D7's decision fallback vs warmup rows, possession-NaN rows, and the #279
  Excel stance surfaces that consume final_possession.
- D2 expansion boundary exactness: the year+1 shift, consecutive-year merge,
  open-ended tail, and the accepted January one-period lag - confirm the
  windows produce that lag (and not an off-by-one year) given monthly ME
  signals and Allocation shift(1).
- Complexity budget: the touched functions plus new helpers must clear the
  xenon max-absolute B / CC <= 10 gate.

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
