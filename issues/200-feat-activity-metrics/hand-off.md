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

## Spec review #1 (Codex, 2026-08-20)

Findings:

- **Blocking — consecutive `AllocationSeries.weights` rows are not a valid
  all-model transaction series.** TAA rows are target/post-decision weights, but
  `PORTFOLIO` deliberately uses a different state shape: in
  `_build_portfolio_allocation()` each row is the beginning-of-period weight
  after any scheduled reset and otherwise after passive price drift. For
  `rebalance_frequency = "none"`, those weights drift every period even though
  no trade occurs. The proposed `weights.diff().abs().sum(axis=1) / 2` therefore
  reports turnover and a trade on nearly every period of a no-rebalance
  portfolio. On an actual reset date it also compares the target against the
  prior period's *beginning* weights, not the immediately pre-trade weights
  after the prior period return. This contradicts the all-models, cost-relevant,
  and buy-and-hold claims. The spec must either (a) redefine/name the feature as
  target-allocation change and explicitly exclude `PORTFOLIO`, or (b) specify a
  true pre-trade-to-post-trade basis (and the upstream data/contract needed to
  compute it) for every strategy. Add `PORTFOLIO` acceptance cases: `none` must
  produce zero trades/turnover, and a periodically rebalanced portfolio must
  count only scheduled resets and measure the reset against drifted pre-trade
  weights.

- **Blocking — live-index alignment does not guarantee valid weight rows.**
  `result.period_returns.index` is the correct post-truncation/post-edge-clip
  row set and reindexing the original allocation frame to it should not create
  new dates. However, Simulation explicitly preserves internal dead periods,
  including an all-NaN weights row, and produces a NaN-free `period_returns`
  value for them. A plain diff across such a row yields NaNs for that row and
  the following transition; the usual row-wise `sum()` can silently turn an
  all-NaN diff into zero. The spec needs an explicit semantic policy for these
  rows and tests for an internal all-NaN live row before the helper can be
  implemented correctly.

- **Metric naming/denominator needs correction with the basis decision.** The
  proposed average is the mean over every adjacent live trading-frequency row,
  including rows with no trade; it is not an average over executed rebalances.
  That distinction is especially concrete for `PORTFOLIO`, whose
  `rebalance_frequency` is independent of `trading_frequency`. Rename it to an
  average-per-period measure or define the denominator as actual rebalance
  events. For a clean single-held-asset TAA series, the exact relationship to
  the existing episode report is normally `trade_count == len(trades) - 1`, not
  an approximate equality; make that acceptance criterion precise if retained.

- **Presentation has one missed column-count coupling.** Adding two batch
  columns shifts the hard-coded `set_column()` ranges at the end of
  `write_batch_summary()`. The current ranges end the metric block at column 21
  and assign the Notes width to column 22; after insertion they must extend
  through the shifted Real CAGR column and move Notes to its new index. Add this
  to the implementation and presentation test expectations.

Confirmed non-blocking points: `AllocationSeries` excludes a benchmark-only
column and includes the risk-free holding column; non-NaN TAA rows sum to 1.0;
the Allocation-layer `shift(1)` is already applied; first-row exclusion matches
the simulated book's initialization boundary; `_get_periods_per_year()` is the
same factor already required by Analytics; top-level-only optional fields can be
assigned after `_compute_metrics()` without populating benchmark/universe/asset
sub-results; the Orchestrator copy site and failed-record numeric defaults exist;
and the proposed Analytics helper can remain within the complexity gate.

NO-GO (resolve the transaction-weight basis and internal-NaN semantics before implementation).

## Spec-review request #2 (Claude, 2026-08-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/200-feat-activity-metrics/spec.md (on branch
feat/activity-metrics). This is a RE-REVIEW to confirm your review #1 NO-GO items
folded cleanly. What changed since v1:

- **PORTFOLIO excluded (your blocking #1).** The metrics now compute only for
  valid-basis strategies - TAA (`taa_config is not None`) and single-ticker
  `ASSET`. The gate is `model.portfolio_config is None`. `PORTFOLIO` leaves the
  three fields `None`; the true target-vs-drifted-at-reset basis is deferred. See
  Design -> "Strategy applicability" and the Scope out-of-scope note.
- **Internal all-NaN dead-period rows (your blocking #2).** Explicit policy added
  in Design -> "Basis": the one-way series is built only over consecutive non-NaN
  row pairs (mask on `weights.notna().all(axis=1) & weights.shift().notna()
  .all(axis=1)`), so a NaN row and both diffs touching it are excluded from
  `trade_count` and the average denominator. A dedicated dead-period test is
  listed.
- **Naming/denominator (your #3).** Field renamed
  `average_turnover_per_rebalance` -> `average_turnover_per_period`, defined as
  the mean over *all* valid live period-pairs (no-trade periods contribute 0) -
  the correct annualization primitive, per period not per event. The single-asset
  identity is now exact: `trade_count == len(trades) - 1`.
- **Presentation column coupling (your #4).** The hard-coded `set_column()` width
  ranges at the end of `write_batch_summary()` (~3213-3221) are updated:
  `set_column(14, 21, ...)` -> `(14, 23, ...)` and Notes `(22, 22, ...)` ->
  `(24, 24, ...)`; presentation tests assert the shifted Notes index and column
  order.

Confirm each folded correctly and did not introduce a new gap. Re-check in
particular: that the `portfolio_config is None` gate genuinely captures the
valid-basis set (ASSET included, PORTFOLIO excluded, all TAA included) and
nothing that should be excluded slips through; that the non-NaN-pair masking is
correctly specified against pandas semantics; that the per-period denominator and
the `len(trades) - 1` identity are mutually consistent; and that the shifted
`set_column` indices are arithmetically right for a two-column insertion after
index 14.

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
