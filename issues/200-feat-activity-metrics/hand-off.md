# Hand-off log - #200 trade-count and turnover activity metrics

## Spec-review request #1 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/200-feat-activity-metrics/spec.md (on branch
feat/activity-metrics, its first commit).
Scrutinize especially:
- The weight-diff basis. Confirm `AllocationData.weights` is the right frame to
  diff: that its rows are exactly the rebalance periods, already `shift(1)`
  look-ahead-adjusted by the Allocation layer, and sum to 1.0 per row. Flag if
  the frame carries a benchmark column or risk-free/cash column that would
  distort `sum_i |dw|` (the spec assumes each row is a self-contained portfolio
  summing to 1.0).
- Live-window scoping. The spec aligns the weight frame to `result.period_returns`
  index before diffing so warmup/truncated rows are excluded. Confirm that index
  is the correct authoritative live-window row set and that reindexing to it does
  not introduce NaN rows (or, if it can, that the diff handles them).
- First-row exclusion. Confirm dropping the first live row is the right way to
  avoid counting entry into the initial book, and that it does not accidentally
  drop a legitimate first *transition* when the model was already invested at the
  window start.
- one-way (divide-by-2) turnover and `trade_count = count(one_way > 1e-9)`:
  correctness of the arithmetic and the EPS choice; whether any legitimate real
  rebalance could fall at or below 1e-9.
- Annualization: reuse of `_get_periods_per_year(model.trading_frequency)` -
  confirm that is the exact factor used elsewhere and is defined for all
  frequencies a model can carry here.
- Applicability / field shape: three Optional fields populated only on the
  top-level `MetricsResult` (None on benchmark, universe_metrics, asset_metrics),
  mirroring the `trades_report` precedent - confirm the compute site can set them
  without leaking into sub-metrics, and that this is genuinely all-models (not
  re-coupled to the `num_assets == 1 and trading_frequency == "ME"` trade-log
  gate).
- Presentation: batch column insertion between `Stdev` and `Best Year` in
  `_BATCH_SUMMARY_COLS`, Turnover added to `_BATCH_PCT_COLS`, both left out of the
  color-scale map; Performance Summary `-- Trading Activity --` section with N/A
  benchmark cells and correct integer/percent format registration. Flag any
  format-map or column-count coupling the spec misses.
- Orchestrator copy site: confirm `RunSummaryRecord` is populated from the
  top-level `MetricsResult` at the existing metric-copy location, and that the
  `0` / `0.0` defaults are consistent with the failed-run convention.
- Complexity budget: whether the Analytics helper as described can stay under the
  xenon gate (max-absolute B, CC <= 10).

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
