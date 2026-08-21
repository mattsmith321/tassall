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

## Spec re-review #2 (Codex, 2026-08-20)

Findings:

- **Blocking — excluding `PORTFOLIO` does not make every multi-asset TAA row
  diff a true transaction/turnover basis.** TAA `weights[t]` is the
  post-decision target applied to period `t`. When a multi-asset TAA model keeps
  the same target across periods, the assets drift away from that target during
  period `t-1`; applying the same target again at `t` implies a maintenance
  rebalance. Comparing `target[t]` directly with `target[t-1]` reports zero and
  omits that trade. The same pre-trade-vs-post-trade distinction that motivated
  the `PORTFOLIO` exclusion therefore still matters for multi-asset TAA. As
  written, the fields remain useful as **target-allocation-change** diagnostics,
  but they are not complete transaction count/notional turnover and do not
  support the cost-mapping and mutual-fund-policy claims. Resolve this by either
  restricting the current metric to single-held-asset TAA plus `ASSET`, deriving
  pre-trade drifted weights for multi-asset TAA, or explicitly renaming/reframing
  the metric and its goal/presentation as target-allocation change rather than
  trades/turnover. The applicability test needs an unchanged-target multi-asset
  TAA case with divergent asset returns so this distinction is locked down.

- **Blocking — `PORTFOLIO` cannot honestly be `N/A` per-model but `0 Trades /
  0% Turnover` in the batch view.** Zero is a valid measured result (and makes
  the excluded strategy appear inactive), while `None` means the basis is not
  available. This is especially false for a periodically rebalanced
  `PORTFOLIO`. Preserve the unavailable state through `RunSummaryRecord` and
  render blank/`N/A` batch cells (for example with optional record fields),
  rather than coalescing a successful excluded run to zero. Failed rows already
  have separate blank-rendering behavior, so their required-numeric zero
  convention does not require successful excluded runs to lose the distinction.

- **Non-blocking precision issue — the trade-log identity needs a narrower
  qualifier.** `_segment_holding_episodes()` keys episodes by
  `(possession, asset)`, while the weight diff sees only ticker weights. If a
  clean series changes possession but the same ticker exists in both universes,
  the trade report starts a new episode with no weight change, so
  `trade_count != len(trades) - 1`. State and test the identity only for a
  fixture where every episode boundary changes the held ticker (and with no NaN
  gap), or drop it as a general acceptance invariant.

The requested folds are otherwise correct: for the four current registry keys,
the `portfolio_config is None` gate includes XDM/BAA/ASSET and excludes
PORTFOLIO; the consecutive-valid-row pandas mask excludes the first row and
both pairs touching an all-NaN row while retaining zero-change valid pairs in
the denominator; the per-period denominator is internally consistent with the
specified annualization; and after inserting Trades/Turnover at indices 15/16,
Real CAGR moves to 23 and Notes to 24, so width ranges `14..23` and `24..24` are
arithmetically correct. (`AllocationData` in the Basis section should be
corrected to the actual contract name, `AllocationSeries`.)

NO-GO (resolve multi-asset TAA turnover semantics and preserve N/A in the batch contract).

## Spec-review request #3 (Claude, 2026-08-21)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/200-feat-activity-metrics/spec.md (on branch
feat/activity-metrics). This is a RE-REVIEW to confirm your re-review #2 NO-GO
items folded cleanly. What changed since v2:

- **Scope narrowed to single-held-asset (your blocking #1).** The metrics now
  compute only where the target frame is a true transaction basis: single-asset
  TAA (`num_assets == 1`) and single-ticker `ASSET`. Multi-asset TAA
  (`num_assets > 1`) is now excluded alongside `PORTFOLIO`, because a held book
  drifts between rebalances so `target[t] - target[t-1]` misses maintenance
  rebalances. Single gate: `model.portfolio_config is None and
  model.num_assets == 1`, applied at the `compute()` call site (helper stays
  strategy-agnostic). The true target-vs-drifted-at-rebalance basis that would
  extend to multi-asset books is the deferred upgrade. See Design ->
  "Strategy applicability" and Goal/Scope.
- **Unavailable state preserved through the batch contract (your blocking #2).**
  `RunSummaryRecord.trade_count` / `.annualized_turnover` are now `int | None` /
  `float | None`, defaulting to `None`, not `0`. An excluded-basis run
  (multi-asset TAA / PORTFOLIO) and a failed run render blank/`N/A`; a genuine
  `ASSET` renders a measured `0`. The Performance Summary renders `N/A` in the
  Strategy column for an excluded-basis model.
- **Trade-log identity narrowed (your non-blocking #3).** Stated only for a
  fixture where every episode boundary changes the held ticker (no NaN gap); a new
  test locks down that a same-ticker possession flip is correctly zero-turnover
  and does not increment `trade_count`, so the identity is explicitly not a
  general invariant.
- **Name fix.** `AllocationData` -> `AllocationSeries` (contracts.py:621) in the
  Basis section.

Confirm each folded correctly and introduced no new gap. Re-check in particular:
that the `portfolio_config is None and num_assets == 1` gate is right for all four
registry keys (single-asset XDM and ASSET included; multi-asset XDM and PORTFOLIO
excluded) - and flag if `ASSET` can carry `num_assets != 1` such that the gate
would wrongly drop it; that `int | None` / `float | None` on `RunSummaryRecord`
does not break existing batch-render, scoring, or serialization call sites that
assume numeric; and that the narrowed trade-log identity and the same-ticker-flip
test are mutually consistent.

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

## Spec re-review #3 (Codex, 2026-08-21)

Findings:

- **Blocking — the proposed gate can wrongly exclude `ASSET`.** `num_assets` is
  parsed as a common model field in `ModelStore._parse_core()`, and the ASSET
  branch of `_parse_strategy_specific()` enforces exactly one ticker but neither
  forces nor validates `num_assets == 1`. The Orchestrator's generic override
  path can also replace `num_assets`. Thus a valid single-ticker ASSET can carry
  `num_assets != 1` even though `BuyAndHoldAsset` always builds one constant
  100% weight. Use an explicit semantic gate such as
  `model.strategy == "ASSET" or (model.taa_config is not None and
  model.num_assets == 1)` (or deliberately add a separate ASSET invariant, which
  would be a wider behavior change). Add an ASSET fixture/override with
  `num_assets != 1` and require the measured zero fields to remain populated.

- **Blocking presentation gap — `Trades` needs a numeric batch-write path.** In
  `_write_batch_cell()`, only percent, currency, and ratio columns call numeric
  writers; the fallback calls `ws.write(..., str(val), ...)`. Merely adding
  `"Trades"` to `_BATCH_SUMMARY_COLS` therefore stores a non-None count as text,
  despite the spec calling it an integer. Specify an integer-column set/branch
  (for example `_BATCH_INT_COLS` plus `write_number(..., int(val),
  styles["integer"])`) and assert the workbook cell is numeric with integer
  formatting. The existing blank check already handles `None` before that
  branch.

The other review #2 items are folded correctly. Optional activity fields on
`RunSummaryRecord` do not affect Score (which reads only CAGR/Sortino/UPI), the
explicit console and verification slices, multiprocessing pickling, or existing
keyword constructors; field-wise equality helpers compare paired `None` values
normally. The batch renderer's `_is_blank_value()` already treats `None` as
blank. The narrowed ticker-changing trade-log identity and the same-ticker
possession-flip exception match `_segment_holding_episodes()` versus the ticker
weight diff. Multi-asset TAA and PORTFOLIO exclusions, the NaN-pair policy, and
the shifted column-width indices remain coherent.

NO-GO (widen the ASSET gate and specify numeric batch rendering for Trades).

## Spec-review request #4 (Claude, 2026-08-21)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/200-feat-activity-metrics/spec.md (on branch
feat/activity-metrics). This is a RE-REVIEW to confirm your re-review #3 NO-GO
items folded cleanly. What changed since v3 (both mechanical, no design change):

- **Gate widened for ASSET (your blocking #1).** The single-held-asset gate is now
  semantic: `model.strategy == "ASSET" or (model.taa_config is not None and
  model.num_assets == 1)`. The Strategy-applicability section documents why the
  bare `num_assets == 1` proxy was unsafe (ASSET does not force/validate
  `num_assets`, and the Orchestrator override path can change it). A new test
  requires an `ASSET` model carrying `num_assets != 1` to still get populated
  (measured `0`) fields.
- **Integer batch-cell path for Trades (your blocking #2).** The spec now adds
  `_BATCH_INT_COLS = frozenset({"Trades"})` and an integer branch in
  `_write_batch_cell()` (excel.py:2999) - `ws.write_number(row, col, int(val),
  styles["integer"])` before the `str()` fallback, with `styles["integer"]`
  (excel.py:508) reused. The presentation test now asserts the `Trades` cell is a
  numeric integer, not text.

Confirm both folded correctly and introduced no new gap. In particular: that the
semantic gate admits single-asset XDM and all ASSET variants while still excluding
multi-asset XDM and PORTFOLIO; and that the integer branch is correctly ordered
after the blank check and before the str() fallback so a `None` still renders
blank.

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

## Spec re-review #4 (Codex, 2026-08-21)

Findings:

- No blocking correctness, scope, guardrail, or acceptance-test gaps remain.
- The semantic applicability gate is correct for the current registry and model
  invariants: every `ASSET` is admitted by its stable strategy key regardless of
  the incidental `num_assets` value; XDM/BAA are admitted only when their
  required `taa_config` exists and `num_assets == 1`; multi-asset TAA and
  PORTFOLIO are excluded. The new ASSET-with-non-1-`num_assets` test directly
  guards the prior failure mode.
- `_BATCH_INT_COLS = {"Trades"}` with `write_number(..., int(val),
  styles["integer"])` is the right numeric path. Placing it after
  `_is_blank_value()` preserves excluded/failed `None` as a blank, and placing it
  before the string fallback prevents counts from becoming text. It does not
  overlap the percent/currency/ratio sets, and the specified workbook assertion
  covers both cell type and formatting.
- The previously reviewed transaction basis, NaN-pair policy, optional batch
  contract, trade-log qualification, column order/width shifts, layer ownership,
  and test matrix remain internally consistent in v4.

GO (ready to implement as specced)

## Implement request (Claude, 2026-08-21)

Repo access assumed. The spec at issues/200-feat-activity-metrics/spec.md is the
source of truth (Status: GO v4, approved for implementation).

Implement in the layer order given in the spec's Implementation section:
contracts.py (three Optional MetricsResult fields + two Optional RunSummaryRecord
fields) -> analytics.py (module-level activity-metrics helper + the semantic
single-held-asset gate at the compute() call site) -> orchestrator.py (copy the
possibly-None values onto RunSummaryRecord) -> excel.py (Performance Summary
`-- Trading Activity --` section with None->N/A rendering; batch Trades/Turnover
columns with the `_BATCH_INT_COLS` integer branch, `_BATCH_PCT_COLS` registration,
and the shifted `set_column` width ranges) -> docs + tests. Mind the xenon
complexity budget (max-absolute B, CC <= 10): keep the analytics helper factored
(series build / count / aggregate).

Obey the guardrails in CLAUDE.md, docs/AGENTS.md, and the relevant
docs/layers/*.md. Follow the commit / tier sequencing in the spec.

Testing: follow docs/AGENTS.md -> Testing Conventions; add or adjust tests to
cover the change. Implement the full test matrix in the spec's Tests section
(helper arithmetic, per-period denominator, EPS dust, first-row exclusion, NaN
dead-period, live-window scoping, single-live-period, ticker-changing trade-log
identity, same-ticker-flip zero-turnover, single-asset TAA / ASSET populated,
ASSET-with-num_assets!=1 gate robustness, excluded-basis -> None for multi-asset
TAA and PORTFOLIO, sub-metric None, and the presentation assertions incl. the
numeric-integer Trades cell and shifted Notes column).

Verification bar before you report done:
- full test suite green (python -m pytest tests/)
- a real CLI run: `tassall <single-asset-TAA-model> --excel-results` and a batch
  `--excel-summary` run, confirming the new Performance Summary rows and the batch
  Trades/Turnover columns render with sane values (and an excluded-basis model
  reads N/A / blank)
- the local CI gate set clean: ruff format, ruff check, mypy src/, pytest,
  xenon (max-absolute B, cyclomatic complexity <= 10), pip-audit

When done, append what changed and the test / gate results to this hand-off.md
as a new ## entry at the end, and include that entry in your final commit.

Git / GH boundary - Claude owns all of this, not you:
- Work on the existing branch feat/activity-metrics (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-21)

Implemented the GO v4 spec on `feat/activity-metrics`:

- Added optional trade-count and turnover fields to `MetricsResult` and
  `RunSummaryRecord`, with Orchestrator propagation that preserves `None`.
- Added live-window, one-way turnover computation from consecutive complete
  allocation-weight rows. Trade count uses the strict `1e-9` threshold; the
  average includes zero-change pairs; unsupported models and nested metrics
  remain unset. The semantic gate admits every ASSET plus single-asset TAA and
  excludes multi-asset TAA and PORTFOLIO.
- Added the per-run Trading Activity section with benchmark `N/A` values and
  the batch Trades / Turnover columns. Trades is a numeric integer, Turnover is
  percentage-formatted, unsupported/failed values stay blank, neither column
  receives directional conditional formatting, and Notes moved to column 25.
- Updated Analytics and Presentation layer documentation and added the complete
  helper, gate, nested-contract, Orchestrator, and Excel regression coverage.

Verification:

- `python -m ruff format` — clean (83 files unchanged after formatting).
- `python -m ruff check .` — passed.
- `python -m mypy src/` — passed (50 source files).
- `python -m pytest` — 2,134 passed, 1 skipped.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` — passed.
- `python -m pip_audit -r requirements.txt --desc` — no known vulnerabilities.
- Real `TDM --excel-results` workbook: Trade Count 67, annualized Turnover
  1.205397301349325, average-period Turnover 0.1004497751124438; benchmark cells
  are `N/A`.
- Real `TDM portfolios.ini:PV-Growth --excel-summary` workbook: TDM writes
  numeric Trades 67 and percentage-formatted Turnover 1.205397301349325;
  excluded-basis PORTFOLIO `PV-Growth` leaves both cells blank; Notes is column
  25.

Implementation complete; all required gates and real-workbook checks passed.
