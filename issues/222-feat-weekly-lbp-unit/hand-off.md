# Hand-off log - #222 weekly lookback unit (unit: W)

Append-only, newest entry last. One `##` heading per entry: entry type,
author, date.

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/222-feat-weekly-lbp-unit/spec.md (on branch
feat/weekly-lbp-unit, its first commit).
Scrutinize especially:
- The claim in Design 3 step 5 that the weekly branch needs NO analog of the
  BME same-month guard (weekly buckets are exact 7-day periods, anchors are
  in-bucket by construction once foreign rows are excluded). Check the
  fallback path too (trading_calendar=None, calendar = raw prices.index with
  possible foreign weekend rows).
- The two-seam cross-field validation (Design 2): confirm the parse-gate
  placement in _hydrate/_parse_strategy_specific sees the effective
  trading_frequency, and that chaining a validator on every _apply_overrides
  return path actually catches all three --set combinations listed (flat
  trading_frequency change, lbp_units change, and both).
- The terminal-resample guard extension (Design 4): is including "W" in the
  calendar reindex before scores.resample(trading_frequency) correct and
  sufficient, and does it interact safely with pure-W, mixed W+M, and mixed
  W+D unit sets?
- Warmup (Design 6): (length + 1) * 8 - any starvation edge for length=1
  with a leading holiday week, given Simulation truncates and Market Data
  fetches warmup_days of calendar history?
- The equivalence and far-end-alignment tests: are they specified tightly
  enough to pin the anchor-inheritance semantics (W-THU vs W-FRI grids), or
  is there an ambiguity that would let a subtly wrong resample pass?
- xenon: whether the pre-authorized helper extraction in _compute_period_perf
  is enough to keep the gate green, or the spec should mandate it outright.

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
