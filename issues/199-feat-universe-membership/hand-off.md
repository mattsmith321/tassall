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

## Spec review #1 (Codex, 2026-09-05)

Findings:

- Blocking - D4's promise that `--set universe_file=...` works "like any other
  string field override" is not implementable from the specified contract.
  `_coerce_value()` accepts only `Model` dataclass fields (plus the explicit
  nested aliases), `_apply_overrides()` runs after hydration, and replacing a
  string at that point cannot parse a file and rebuild `offensive_tickers` or
  `tickers`. The spec adds membership only to `TickerConfig`, not a
  `universe_file` field/provenance surface on `Model`, and gives no load-time
  override route analogous to the existing special `source_override`. Specify
  whether the path is retained on `Model` or consumed as a load-time input,
  how it resolves against the config root, and how it composes with `source`,
  explicit ticker-list, and `portfolio_weights` overrides. Add CLI parse and
  `_apply_overrides`/end-to-end tests; otherwise remove the override promise.

- Blocking - membership must be part of Market Data's structural memo key.
  `_pricedata_key()` recursively keys every behavior-determining
  `TickerConfig` field through `_config_key()`, but D5 does not require adding
  `membership`. Two models/variants with identical ticker/source/bounds and
  different membership windows would otherwise reuse the first model's
  availability mask and coverage results within a batch. Add this requirement
  and a cache-isolation regression test (same tickers, different windows), and
  update the documented cache contract.

- Blocking - D6's stated invariant, "membership-explained is silent; a data
  hole inside membership keeps its flag," is not covered by the proposed
  trailing-only change. `_check_coverage()` scans raw prices over the whole
  model window, so a significant NaN run wholly between two membership windows
  can still raise `DataCoverageError`. A future entrant whose first membership
  window starts after the run horizon can also receive a no-valid/trailing
  warning because the proposed suppression only handles a finite last
  `valid_to`. In addition, comparing calendar `valid_to <= data_end` literally
  mishandles a normal year end on a weekend/holiday (for example, membership
  ends December 31 but the last valid market row is December 29). Define
  coverage against the union of active membership intervals, using the existing
  frequency/canonical-calendar boundary semantics, and test an off-membership
  internal hole, a wholly future member, a genuine in-window hole, and a
  weekend/holiday year end.

- Blocking - D8's `.resample(trading_frequency).max()` eligibility is not a
  valid target-membership snapshot for weekly grids. A `W-FRI` bucket that
  straddles January 1 contains old-member True rows before the boundary and
  new-member True rows after it, so `.max()` marks both groups eligible. The
  first annual rebalance row then equal-weights both universes, despite D2's
  exact calendar windows. More generally, any-period `.max()` can use
  eligibility observed after the beginning-of-period weight became effective.
  Specify the boundary/as-of rule for membership target weights separately
  from composite liveness and add monthly and weekly year-boundary tests that
  prove which universe earns the first period's return. Also specify whether a
  portfolio whose all-NaN eligibility later recovers resets immediately (as
  `_portfolio_weight_rows` does for composite gaps) or waits for the next
  scheduled rebalance; the current tests cover the dead row but not recovery.

- Blocking - D7 changes the Decision layer from confirmed pass-through but
  specifies only `final_assets`/`final_possession`. The existing
  `DecisionData.decisions` audit contract would still say `final_reason =
  best_asset` and `overridden = False` on a row where Decision changed an
  offensive recommendation to defensive; `DecisionReason.PUNT` already
  describes a defensive/offensive cross. Define the audit-row result (including
  `override_cause`) or explicitly revise that contract, and test it together
  with the requested single aggregated warning's count/first/last dates. The
  Docs list must also include `docs/layers/decisions.md`, the DecisionData and
  module docstrings, and the separate Decision-pass-through deferred text in
  `docs/ARCHITECTURE.md`; updating only the dynamic-universe deferred entry
  would leave authoritative docs false.

- Test coverage - D4 requires disjointness from every other role, but the test
  list names only defensive/benchmark/risk-free representatives. Use a
  parametrized acceptance test covering possession and inflation as well (and
  `tickers`/offensive wherever that role is not the universe-file-owned target),
  plus post-override validation if explicit ticker-role overrides remain legal.
  This is especially important because current hydration-time MODEL reference
  validation is rerun after overrides, while the proposed membership collision
  check is described only inside `_hydrate`.

NO-GO (resolve the five blocking contract/correctness items above before implementation).

## Spec-review request #2 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1's five blocking findings and the
test-coverage finding folded cleanly. What changed in draft v2:
- D4: universe_file is no longer claimed overridable - it is consumed at load
  time, guarded explicitly in _partition_overrides; overriding the
  universe-owned ticker role is forbidden; disjointness became a shared
  model_store validator re-run at the Orchestrator's post-override
  validation seam. Confirm this closes the override-contract gap without
  breaking any legal override path.
- D5: membership added to _config_key/_pricedata_key with a cache-isolation
  regression test and a cache-contract doc update.
- D6: coverage is now defined against canonicalized membership segments
  (internal holes outside membership ignored, in-window holes still error,
  wholly-future members emit nothing, weekend/holiday year ends covered via
  the trading calendar). Confirm the segment semantics are implementable in
  _check_coverage's pre-ffill position and regress nothing for
  membership-None tickers.
- D8: eligibility became a prior-period-end as-of snapshot (membership half
  analytic from windows, data half from shifted per-period availability),
  with a documented first-row bootstrap, immediate recovery reset, and
  monthly + weekly year-boundary tests. Confirm the as-of rule is coherent
  with SimulationLayer's beginning-of-period weights contract and truly
  mirrors the TAA one-period lag.
- D7: the fallback now specifies the full audit row (signal_reason
  best_asset, final_reason punt, overridden True, override_cause
  "no_eligible_offensive") plus the docstring/layer-doc/ARCHITECTURE
  pass-through revisions.
- D9: the example universe is now a real top-5 subset of the maintainer's
  finhacker transcription (1999-2002) exercising re-entry, late entry,
  drop-out, and the open-ended tail.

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

## Spec review #2 (Codex, 2026-09-05)

Findings:

- Blocking - review #1's override-contract finding is only partly folded.
  The real CLI path calls `presentation/cli.py::_coerce_value()` before an
  override reaches `orchestrator.py::_partition_overrides`; because
  `universe_file` is deliberately not a `Model` field, `_coerce_value()` will
  reject it as an ordinary unknown field and the specified explicit guard
  message can never run. Either make the CLI parser recognize this one
  forbidden key so `_partition_overrides` owns the promised diagnostic (and
  add `src/tassall/presentation/cli.py` to Files), or specify and test the
  existing unknown-field rejection instead. There is a second unclosed path:
  `--set portfolio_weights=...` remains accepted for a membership PORTFOLIO.
  D8 detects membership independently and uses implicit equal weights, so that
  override would be silently ignored unless it is explicitly forbidden.
  Specify the guard and add its post-hydration override test.

- Blocking - D8's prior *period-label* membership test still does not always
  mirror TAA's information date on weekly grids. Buy-and-hold's index uses
  nominal resample labels, while Indicator applies availability at those labels
  by ffill from the last actual/canonical row. When January 1 is a Friday
  market holiday, the prior `W-FRI` label for the January 8 holding period is
  January 1: analytical membership says NEW, but shifted period availability
  says only OLD had data, producing no eligible ticker and an erroneous dead
  week. TAA's January 1-labeled signal sees the December 31 availability row
  and continues OLD for that next holding period. Define the membership half
  against the prior bucket's last canonical trading row (available from
  `PriceData.trading_calendar`), not its nominal label, and make the weekly
  boundary test use this holiday shape; a midweek January 1 would not expose
  the defect.

- Blocking - D6 says every effective membership segment is coverage-checked,
  but it does not define how failures from an earlier finite segment are
  represented when a later re-entry segment has data. The current contract and
  `_CoverageRow` shape hold one `(data_start, data_end, has_data)` tuple per
  ticker. A ticker with no data in its first membership segment but valid data
  after re-entry must still emit a genuine member-without-data gap; using its
  later full-series bounds can instead suppress the gap or produce nonsensical
  bounds. Likewise, a short trailing edge in an earlier segment must not be
  hidden by later observations. Specify whether coverage emits one record per
  deficient segment (and the `CoverageGap` bounds for an all-NaN segment), or
  how multiple segment results are aggregated. Add tests for an all-NaN first
  segment followed by a covered re-entry and for an earlier segment's trailing
  shortfall followed by a covered re-entry. The leading-shortfall rule should
  also state whether off-membership periods between the first window and first
  usable score count toward `AssetLeadingShortfall.periods`; merely clipping
  before the first `valid_from` currently counts them, contrary to the broad
  membership-explained-is-silent rule.

- Confirmed folded cleanly: D5 now includes membership in the structural memo
  key and pins cache isolation; D7 now defines a coherent PUNT audit row and
  includes the authoritative Decision docs; role-disjointness is correctly
  moved to a shared final-model validator and the expanded tests cover every
  non-owned role.

NO-GO (resolve the three remaining blocking contracts above before implementation).

## Spec-review request #3 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v3).
Scrutinize especially:
This is a re-review to confirm review #2's three blocking findings folded
cleanly. What changed in draft v3:
- D4: the unreachable _partition_overrides guard for universe_file is gone -
  the existing CLI-parse unknown-field rejection in _coerce_value IS the
  specified contract, pinned by test; and --set portfolio_weights on a
  membership PORTFOLIO is now explicitly forbidden in
  _apply_portfolio_overrides (post-hydration test), closing the
  silently-ignored path.
- D8: the membership half of eligibility now reads the last
  PriceData.trading_calendar row at or before the prior period's label, not
  the nominal label; the weekly boundary test is pinned to the
  January-1-Friday-holiday shape that exposes the label/canonical divergence.
  Confirm this matches the Indicator layer's information date on both
  monthly and weekly grids and leaves no other label-vs-canonical seam in D8.
- D6: coverage is now explicitly per-segment - multiple CoverageGap records
  per ticker, segment-canonicalized window bounds, (segment_start,
  segment_start) fallback for an all-NaN segment, docstring revision, and
  the two masking-scenario tests (all-NaN first segment + covered re-entry;
  earlier trailing shortfall + covered re-entry). The leading-shortfall
  count now excludes membership-gap periods inside the leading run.
  Confirm the per-segment record shape is consistent with every CoverageGap
  consumer (orchestrator warning aggregation, Excel warn markers).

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

## Spec review #3 (Codex, 2026-09-05)

Findings:

- Blocking - D8 now aligns the membership half to the prior bucket's last
  canonical row, but the data half still uses
  `availability.resample(trading_frequency).max().shift(1)`. That answers
  whether the ticker was available *at any point* in the prior bucket, not
  whether it was available on the same canonical signal-close row. If a member
  has data earlier in a month/week but is missing on the terminal canonical row
  (the #292 partial-last-row case), TAA masks that ticker from the signal while
  the membership PORTFOLIO still treats it as eligible and assigns it target
  weight. This breaks the stated identical information set and can make the
  benchmark hold a name the strategy could not select. Build both membership
  and data eligibility from the same prior canonical row (the first-row
  bootstrap likewise needs one canonical as-of row), and add a regression test
  with earlier-period availability True but terminal-canonical availability
  False. The January-1-Friday-holiday test remains necessary and should pass
  under the unified snapshot.

- Blocking - per-segment trailing records are not yet consistent with the
  partial-last-row consumer. `_append_partial_last_row_gaps()` currently turns
  *every* trailing record into a ticker-only `trailing_tickers` set, and
  `_detect_partial_last_row()` suppresses a partial record for any ticker in
  that set. After D6, a deficient historical membership segment can create a
  trailing record even though the ticker later re-enters and is active at the
  terminal anchor; that old record would incorrectly suppress a genuine #292
  partial warning in the current segment. Restrict trailing precedence to a
  record whose segment/window reaches the current partial anchor (or otherwise
  make precedence segment-aware), and test an earlier deficient segment plus a
  covered re-entry whose final canonical row is partial. Orchestrator logging
  itself safely emits one line per segment, and Excel's existing `any(trailing)`
  summary marker tolerates multiple records, though the docs should make clear
  that a historical segment gap can now yellow-highlight the model End Date.

- Confirmed folded cleanly: D4 now uses the actual CLI unknown-field contract,
  forbids membership-PORTFOLIO weight overrides, and pins both paths. D6 now
  defines per-segment bounds/fallbacks and membership-active leading counts;
  D5, D7, and shared role-disjointness remain coherent.

NO-GO (resolve the two remaining blocking seams above before implementation).

## Spec-review request #4 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v4).
Scrutinize especially:
This is a re-review to confirm review #3's two blocking findings folded
cleanly. What changed in draft v4:
- D8 eligibility collapsed to a single unified snapshot: the as-of row is
  the last trading_calendar row at or before the prior period's label, and
  eligibility is one availability lookup on that row (membership AND data
  both come from the mask - no separate halves to drift apart). The
  first-row bootstrap uses the period's own last canonical row. New
  regression test: earlier-period availability True but terminal-canonical
  False (the #292 partial shape) is ineligible; the January-1-Friday-holiday
  test must pass under the unified snapshot. Confirm nothing else in D8
  still references the removed resample/analytic halves and the snapshot is
  implementable from PriceData as specced.
- D6 trailing precedence is now segment-aware: only trailing records whose
  window_end reaches the current partial anchor feed the trailing_tickers
  suppression set in _append_partial_last_row_gaps; a historical segment's
  record cannot mute a genuine #292 partial for a re-entered anchor-active
  ticker (test added), and market-data.md gains the End-Date yellow-marker
  note. Confirm this closes the precedence seam without changing behavior
  for membership-None tickers.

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

## Spec review #4 (Codex, 2026-09-05)

Findings:

- Blocking - D8's unified lookup fixes the PORTFOLIO side, but it still does
  not match the TAA side on the exact weekly boundary the spec claims to
  align. `IndicatorLayer._apply_availability()` reindexes availability to the
  nominal score label and therefore uses an exact nominal-label row when one
  exists; it does not consult `PriceData.trading_calendar`. More importantly,
  the shipped universe-relative configuration makes that case reachable:
  `MarketData.fetch_composite()` unions the MODEL benchmark's nominal result
  labels into the real frame and reindexes every real ticker's availability
  onto those synthetic-only labels with `fill_value=False`. On a Friday
  January 1 holiday, the benchmark can therefore inject an exact January 1
  row. TAA masks the real offensive tickers at the January 1 decision row,
  while D8 deliberately reads December 31 and keeps the old universe for the
  following holding period. An exact off-calendar row from another source can
  likewise make TAA apply calendar-date membership rather than the last
  canonical-row snapshot. This contradicts D8's "same information date" and
  "both sides ... rotate at the same moment" guarantees; the buy-and-hold-only
  year-boundary tests cannot expose it. Specify the TAA availability projection
  onto period labels from the same canonical as-of row (without changing the
  raw `PriceData.availability` contract), include the resulting Indicator file
  and docs in scope, and add an end-to-end Indicator/Allocation regression with
  an exact synthetic/off-calendar January 1 label that compares the strategy
  holding to the EW benchmark. Pin the terminal-canonical-False case through
  that projection as well.

- Confirmed folded cleanly - D8 contains no remaining resample/analytic split;
  the new PORTFOLIO lookup itself is implementable from `PriceData` because
  every canonical row is also an availability row. D6's `window_end`/anchor
  filter prevents historical-segment suppression while retaining current
  trailing precedence. For membership-None tickers, a partial split's ordinary
  trailing horizon reaches the anchor (closed-run end date or open-run frontier),
  so existing suppression behavior is preserved. The new tests and the
  End-Date marker documentation requirement cover the revised per-segment
  record semantics.

NO-GO (resolve the remaining TAA canonical-availability seam above before implementation).

## Spec-review request #5 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v5).
Scrutinize especially:
This is a re-review to confirm review #4's single blocking finding folded
cleanly. What changed in draft v5:
- The Indicator layer joins the canonical-as-of contract: D5 now specifies
  that _apply_availability projects availability onto each score label from
  the last PriceData.trading_calendar row at or before that label (False
  when none), replacing the exact-label/ffill reindex, with the raw
  PriceData.availability contract unchanged. The full-index calendar
  fallback is documented as behavior-identical to today; divergence is
  confined to exact non-canonical (synthetic/off-calendar) label rows.
  indicators.py and docs/layers/indicators.md are now in Files/Docs, and an
  end-to-end regression pins the synthetic-January-1 boundary (strategy
  holding = OLD universe = EW benchmark rotation) plus the
  terminal-canonical-False case through the projection.
Confirm the projection rule is implementable as specced from what
_apply_availability's caller holds, that the "behavior-identical when
calendar is the full-index fallback" claim is true against
_build_trading_calendar, that no OTHER availability consumer still reads
exact nominal labels in a way that re-opens the same seam, and that the
no-universe control (TDM byte-identical) plus the new tests adequately fence
shelf-model regression risk.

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

## Spec-review request #6 (Claude, 2026-09-05) - supersedes request #5 (not acted on)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v6). Request #5 was never acted on;
this request replaces it and covers BOTH deltas since review #4's verdict.
Scrutinize especially:
1. The review-#4 fold (was request #5's subject): the Indicator layer joins
   the canonical-as-of contract - _apply_availability projects availability
   onto each score label from the last PriceData.trading_calendar row at or
   before that label (False when none), replacing the exact-label/ffill
   reindex; raw PriceData.availability contract unchanged; full-index
   calendar fallback documented as behavior-identical; indicators.py +
   docs/layers/indicators.md added to scope; end-to-end synthetic-January-1
   regression (strategy holding = OLD universe = EW benchmark rotation) and
   terminal-canonical-False pinned through the projection. Confirm the
   projection is implementable from what the caller holds, the
   fallback-identity claim is true against _build_trading_calendar, and no
   other availability consumer still reads exact nominal labels in a way
   that re-opens the seam.
2. The owner-directed format change (new in v6): the universe file's first
   column is now an ISO as-of DATE, not a year (D1), and expansion is
   interval semantics (D2): row D_i's members are valid [D_i + 1 day,
   D_(i+1)], last row open-ended, consecutive-row presence merges, free
   cadence (annual/quarterly/mixed), strictly-increasing dates replaces the
   old gap-year guard, bare-year rows are rejected as unparseable. The
   annual case must reduce exactly to the previously reviewed
   calendar-year windows; D9's example and the parse/expansion test list
   were updated, incl. a quarterly-cadence fixture. Confirm the interval
   semantics are unambiguous at every boundary (as-of-date close, window
   start, open tail), that nothing downstream still assumes annual cadence
   or year arithmetic, and that the boundary-lag guarantee (one period
   after each as-of date) survives quarterly cadence on both the TAA and
   PORTFOLIO paths.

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

## Spec review #6 (Codex, 2026-09-05)

Findings:

- Blocking - D2's quarterly/mixed-cadence rotation guarantee is not true on
  the PORTFOLIO path as D8 is currently specified. TAA makes a new snapshot
  selectable at the first signal label after its as-of date and holds it one
  Allocation period later. The membership PORTFOLIO, however, changes targets
  only on its independently configured `rebal_dates`; D4 preserves the normal
  `rebalance_frequency` (default `YE`), and D8 explicitly keeps a departed
  member until the next such rebalance. A quarterly snapshot in an otherwise
  annual-rebalance EW model can therefore lag TAA by months, contradicting
  D2's "applies uniformly ... quarterly" and D8's "both sides ... rotate at
  the same moment" claims. Define whether a membership transition itself
  forces a PORTFOLIO rebalance or whether hydration must validate a cadence/
  alignment constraint, reconcile the mid-cycle-drop rule with that choice,
  and add quarterly (plus mixed-cadence or deliberately unaligned) TAA-vs-EW
  boundary tests. The loader-only quarterly fixture does not cover this engine
  behavior.

- Blocking - D5 applies the new canonical projection to every Indicator
  ticker, which does not support the spec's `membership=None`/existing-model
  behavior-preservation guarantee. With a clean calendar, the old ffill can
  select any non-canonical availability row between the last canonical row and
  a nominal score label, not only an exact-label row. `fetch_composite()` can
  add such synthetic rows and marks real tickers False on them; validity bounds
  and a partial terminal field can create the same Boolean divergence without
  membership. The new rule instead reads the earlier canonical row, so a
  membership-free composite or bounded model can change. TDM's ordinary
  non-composite run does not fence the path that motivated this change. Also,
  `_build_trading_calendar()` can return its then-full real index before
  `fetch_composite()` expands `PriceData.availability`, so the statement that a
  full-index fallback necessarily remains behavior-identical is not generally
  true for the final composite object. Scope canonical projection to
  membership-bearing ticker columns (the caller has `Model` as well as
  `PriceData`) and retain the old projection for static columns, or explicitly
  broaden the change and regression-pin membership-free composite,
  valid-boundary, and terminal-partial cases. Add at least the static exact/
  intervening synthetic-label control; a single TDM byte comparison is
  insufficient.

- Confirmed - the new `[D_i + 1 day, D_(i+1)]` inclusive convention is
  unambiguous: the prior snapshot owns the next as-of-date close, adjacent
  presence merges without a hole, the last snapshot starts the following day
  and remains open, and December-31 annual rows reduce exactly to calendar-year
  windows. Strict ordering plus strict ISO-date parsing is an implementable
  replacement for year contiguity. The canonical projection is likewise
  implementable from the caller after passing `PriceData.trading_calendar`.
  Other raw-availability consumers do not reopen the TAA selection seam:
  `_all_live_periods` belongs to the untouched static/composite PORTFOLIO path,
  while Simulation's resampled reads drive diagnostics and edge clipping, not
  ranked eligibility.

NO-GO (resolve the PORTFOLIO cadence contract and membership-free Indicator regression scope before implementation).

## Spec-review request #7 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v7).
Scrutinize especially:
This is a re-review to confirm review #6's two blocking findings folded
cleanly. What changed in draft v7:
- D8 cadence contract: a membership transition now forces a rebalance -
  targets reset at every scheduled rebal_date AND at every period whose
  eligibility set differs from the prior period's; rebalance_frequency
  keeps its scheduled drift-reset meaning between transitions; no
  hydration-time alignment constraint. The mid-cycle-drop rule is
  reconciled (the transition IS the rebalance, so departed members exit at
  the first visible period - identical timing to TAA at any cadence), and
  recovery is subsumed as an eligibility-set change. Engine-level
  quarterly and deliberately unaligned TAA-vs-EW boundary tests added.
  Confirm the transition rule is well-defined on the first row, composes
  with the dead-period/recovery convention, and truly closes the
  quarterly-lag gap.
- D5 Indicator projection is now scoped to membership-bearing ticker
  columns only; static (membership-None) columns keep the existing ffill
  projection verbatim, with a control test pinning exact AND intervening
  synthetic-label rows; the too-strong full-index-fallback
  behavior-identity claim is withdrawn with the fetch_composite ordering
  rationale recorded. Confirm the per-column split is implementable from
  what the caller holds (Model + PriceData), that membership-free
  composite/bounded/partial shapes provably cannot shift, and that the
  scoped projection still closes the review-#4 seam for membership models.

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

## Spec review #7 (Codex, 2026-09-05)

Findings:

- Blocking - scoping the canonical projection to membership-bearing columns
  preserves membership-free models, but it does not close the end-to-end TAA
  seam. A membership-enabled TAA decision also consumes static columns. In
  ABSOLUTE possession mode, the POSSESSION Indicator frame includes the static
  risk-free ticker; the shipped XDM demo uses that mode. At an exact synthetic
  January 1 row, `fetch_composite()` sets that real ticker's availability
  False. Under D5, offensive membership columns read December 31 and remain
  usable, but the risk-free column retains the old exact-label projection and
  becomes NaN. `_possession_comparison()` then treats every asset-vs-NaN
  comparison as false and selects the conservative defensive stance. Static
  defensive columns are masked at the same synthetic row, so their selection
  can also be empty and D7 cannot perform its fallback. The resulting shifted
  holding is not the OLD offensive universe and cannot match the EW benchmark,
  contrary to the required end-to-end test. Preserve existing models by
  activating canonical projection only when the TAA model has membership, but
  apply it to every Indicator column participating in that model's decision
  (membership, possession/risk-free, and defensive), or specify an equivalent
  dependency-complete rule. Extend the synthetic-boundary regression to assert
  the risk-free comparison and defensive scores as well as the membership
  columns; keep the static exact/intervening controls on a membership-free
  model.

- Confirmed folded cleanly - membership-free models can remain byte-identical
  once the projection switch is model-scoped rather than globally applied; the
  caller holds both `Model` and `PriceData`, so that split is implementable.
  No other raw-availability consumer controls ranked TAA eligibility. D8's
  transition rule closes the quarterly lag: the first row already belongs to
  existing `rebal_dates`, scheduled and transition resets are idempotent, an
  empty eligibility transition emits the specified all-NaN row, and the next
  empty-to-nonempty change resets target weights. Comparing fixed-column
  Boolean eligibility sets also handles deliberately unaligned snapshot and
  scheduled-rebalance cadences without a hydration constraint. The added
  engine-level tests adequately pin that state machine.

NO-GO (extend canonical projection to the complete Indicator decision set for membership-enabled TAA models).

## Spec-review request #8 (Claude, 2026-09-05)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/199-feat-universe-membership/spec.md (on branch
feat/universe-membership, now at draft v8).
Scrutinize especially:
This is a re-review to confirm review #7's single blocking finding folded
cleanly. What changed in draft v8:
- The D5 Indicator projection switch is now MODEL-scoped with
  dependency-complete column coverage: when any ticker in the TAA model
  carries membership, the canonical projection applies to every Indicator
  column in that model's decision - membership columns, the possession
  universe including the static risk-free ticker, and the defensive
  universe. Membership-free models keep the existing ffill on every column
  verbatim. The end-to-end synthetic-boundary regression now asserts the
  risk-free possession comparison and defensive scores as well as the
  membership columns (possession stays offensive; no
  defensive-flip-against-empty-universe), and the exact/intervening
  static controls run on a membership-free model.
Confirm the dependency-complete rule leaves no Indicator column of a
membership model's decision on a different information date (BREADTH
possession mode and derived-possession configurations included), that
membership-free models remain provably byte-identical, and that no other
column set (benchmark, inflation, or any diagnostic-only frame) needs to
join the projection for decision coherence.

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

## Spec review #8 (Codex, 2026-09-05)

Findings:

- No blocking findings. D5's model-scoped switch is dependency-complete
  against the current Indicator and Signal contracts. POSSESSION output is
  risk-free plus either explicit possession tickers or the derived offensive
  set, OFFENSIVE output is the offensive set, and DEFENSIVE output is the
  defensive set; projecting all three frames under one membership-model switch
  therefore gives ABSOLUTE, BREADTH, explicit-possession, and
  derived-possession decisions one canonical information date. The review #7
  risk-free/defensive seam is closed, and the expanded end-to-end assertions
  pin it rather than testing only offensive masks.

- Membership-free behavior is cleanly fenced: the switch is false for those
  models and every score column executes the existing ffill projection
  verbatim. Passing the additional calendar/model-derived switch into
  `_apply_availability` does not itself alter values. The exact and intervening
  synthetic-row controls cover the known composite divergence shapes, while
  the byte-identical shelf run supplies an integration check. The Indicator
  documentation should state the model-scoped/static split explicitly, as D5
  does, rather than describing canonical projection as unconditional.

- No additional column set needs projection for decision coherence.
  `_ticker_sets()` excludes benchmark and inflation from Indicator output;
  neither is consumed by Signal or Decision. Simulation's raw-availability
  reads serve leading diagnostics and dead-edge clipping rather than ranked
  selection, and the membership PORTFOLIO owns its separate canonical snapshot
  contract in D8. D8's transition-forced rebalance and its first-row,
  empty-period, recovery, and unaligned-cadence tests remain coherent as
  confirmed in review #7.

GO (ready to implement as specced).

## Implement request (Claude, 2026-09-05)

Repo access assumed. The spec at issues/199-feat-universe-membership/spec.md
is the source of truth.
Follow the Implementation section's seven-tier sequencing (contracts +
loader first, then hydration, market data, simulation, decisions,
buy-and-hold, examples/docs); each tier should leave the suite green.
Emphasis: the two model-scoped switches are the correctness spine - the
Indicator canonical projection (D5, membership models only, every decision
column) and the PORTFOLIO transition-forced rebalance (D8) - implement their
regression tests exactly as specced, including the January-1-Friday-holiday
weekly shape, the synthetic-boundary end-to-end assertion, and the
membership-free controls. Membership-free models must remain byte-identical
throughout.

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
- Work on the existing branch feat/universe-membership (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-05)

Implemented the draft-v8 spec on `feat/universe-membership`:

- Added strict as-of-date universe CSV parsing and expansion into inclusive,
  merged `TickerConfig.membership` windows, plus TAA/PORTFOLIO hydration,
  exclusivity, role-disjointness, cache-key, and override guards.
- Composed membership into Market Data availability and made coverage,
  internal-gap validation, trailing/partial precedence, composite coverage,
  and Simulation leading diagnostics membership-segment aware.
- Added the model-scoped canonical Indicator projection across the complete TAA
  decision set while retaining the legacy projection verbatim for
  membership-free models.
- Added the audited empty-offensive defensive fallback and the PORTFOLIO
  equal-weight membership mode with prior-canonical snapshots, transition-
  forced rebalances, recovery, and per-ticker NaN-tolerant drift.
- Added the shipped top-five universe/demo models, focused loader and
  cross-layer regressions, authoritative layer/config/architecture docs, and
  the September architectural decision entry/index.

Verification:

- `ruff format .` - clean (89 files unchanged on final check)
- `ruff check .` - passed
- `mypy src` - passed (47 source files)
- `pytest tests/ -q` - 2410 passed, 1 skipped
- `xenon --max-absolute B --max-modules B --max-average A src\\` - passed
- `pip-audit -r requirements.txt --desc` - no known vulnerabilities
- `.venv\\Scripts\\tassall.exe Universe-Demo-EW` - completed
- `.venv\\Scripts\\tassall.exe Universe-Demo --excel-results` - completed with
  the MODEL benchmark and zero membership-explained warnings
- `.venv\\Scripts\\tassall.exe TDM --excel-results` - membership-free control
  completed

No push, PR, merge, or `main` operation performed.

## Fix request #1 (Claude, 2026-09-05)

Repo access assumed. The spec at issues/199-feat-universe-membership/spec.md
is the source of truth.
The source implementation verified clean (independent suite run, all CI
gates, real Universe-Demo/Universe-Demo-EW/TDM runs, TDM field-identical to
main). The gap is the spec's Tests section: a large share of its specced
cases are missing. Add the following tests, changing production code only if
a test exposes a real defect:

Loader (tests/test_universe_file.py):
- single-row file works (open-ended from the only row).

Model store (test_universe_membership.py or tests/test_model_store.py):
- exclusivity errors: universe_file + offensive_tickers; + tickers; +
  portfolio_weights; universe_file on ASSET.
- parametrized role-disjointness covering EVERY non-owned role (defensive,
  possession, risk-free, benchmark, inflation).
- relative path resolves against the config root; missing file fails fast.

Override seams:
- --set universe_file=... rejected at CLI parse (pin _coerce_value's
  unknown-field error for this key).
- portfolio_weights override still WORKS on a static-list PORTFOLIO
  (guard must not overreach).

Market data:
- cache/memo isolation (spec D5, review #1 blocker): identical
  ticker/source/bounds with different membership windows produce distinct
  _pricedata_key values.
- partial-last-row: _config_active_at skips an anchor-outside-membership
  ticker and keeps a member (#292 pin).
- segment-aware trailing precedence (the existing test name
  test_coverage_is_per_membership_segment_and_partial_precedence_is_local
  claims this but its body never exercises partial detection - add the
  actual case: earlier deficient segment + covered re-entry whose final
  canonical row is partial still emits the partial gap; a trailing record
  reaching the anchor still suppresses).
- membership-interval coverage: in-window significant NaN run still raises
  DataCoverageError; wholly-future member emits nothing; all-NaN segment
  emits the (segment_start, segment_start) fallback bounds; weekend/holiday
  year-end (membership valid_to beyond the last canonical row) emits no gap.

Simulation:
- leading shortfall suppressed for a late-entering member; still flagged
  when data starts after membership opens; membership-gap periods inside
  the leading run do not count toward AssetLeadingShortfall.periods.

Indicators (end-to-end, spec reviews #4/#7):
- synthetic-boundary regression: exact synthetic January 1 label with real
  tickers False on it; assert the OLD universe holds on the membership
  columns AND the risk-free possession comparison stays offensive AND the
  defensive scores read the canonical row; terminal-canonical-False (#292
  shape) pinned through the projection.
- membership-free control: intervening non-canonical row (not just the
  exact-label case already covered) keeps the legacy ffill result.

PORTFOLIO membership mode:
- per-ticker NaN freeze (a dead column does not freeze the row's drift);
- empty-eligible all-NaN period followed by immediate recovery reset;
- monthly year-boundary as-of test (weekly holiday shape exists already);
- quarterly and deliberately unaligned (quarterly snapshots + annual
  rebalance_frequency) TAA-vs-EW engine-level rotation-alignment tests;
- decisions: assert the aggregated fallback WARNING (count + first/last
  dates) and that warmup rows are untouched.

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
- Work on the existing branch feat/universe-membership (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Fix report #1 (Codex, 2026-09-05)

Completed the requested test-completeness pass. No production defect was
exposed, so production code and behavior are unchanged.

Added or strengthened regression coverage for:

- single-row universe-file expansion; Model Store exclusivity, relative-path,
  missing-file, and every TAA/PORTFOLIO non-owned-role collision;
- CLI rejection of `universe_file` overrides and continued support for static
  PORTFOLIO weight overrides;
- membership-aware PriceData key and same-batch memo isolation, canonical-anchor
  partial candidates, in-window/future/all-NaN/holiday coverage cases, and
  segment-local trailing-versus-partial precedence;
- membership-filtered Simulation leading shortfalls;
- the full Indicator canonical snapshot across membership, risk-free possession,
  and defensive columns, including terminal-canonical-False, plus the
  membership-free intervening-row legacy control;
- PORTFOLIO per-ticker NaN drift, empty-period recovery, monthly as-of behavior,
  and quarterly TAA/EW rotation alignment with both quarterly and deliberately
  unaligned annual rebalancing;
- aggregated defensive-fallback warning bounds and untouched warmup/normal rows.

Verification:

- `.venv\Scripts\python.exe -m ruff format .` - clean (89 files unchanged)
- `.venv\Scripts\python.exe -m ruff check .` - passed
- `.venv\Scripts\python.exe -m mypy src\` - passed (47 source files)
- `.venv\Scripts\python.exe -m pytest tests\ -q` - 2448 passed, 1 skipped
- `.venv\Scripts\python.exe -m xenon --max-absolute B --max-modules B --max-average A src\` - passed
- `.venv\Scripts\python.exe -m pip_audit -r requirements.txt --desc` - no known vulnerabilities
- `.venv\Scripts\tassall.exe Universe-Demo --excel-results` - completed with
  the MODEL benchmark and no warnings

No push, PR, merge, or `main` operation performed.

## Close-out verification record (Claude, 2026-09-05)

/review-implementation ran twice: round 1 verified the source independently
(suite 2410 green, all CI gates, real Universe-Demo --excel-results /
Universe-Demo-EW / TDM runs, TDM field-identical main-vs-branch) and sent
the unmet Tests section back as fix request #1; round 2 verified the
tests-only fix (suite 2448 green, load-bearing test bodies read and
confirmed genuine). Matt-run /code-review: 9 findings = 6 applied
(fallback scoped to membership models, per-call config_dir resolution,
empty-index guard, NaN-reindex hardening, searchsorted projection,
frontier guard; commit 3ce9eea, suite 2451 green, Universe-Demo and TDM
numerically identical pre/post) + 1 follow-up filed (#296, composite
membership internal-gap abort at the weekly/daily x MODEL-ref seam) + 2
declined (spec-approved first-period bootstrap; cross-layer mask/drift
dedup). Close-out: CLAUDE.md deferred-features guardrail refreshed;
decision-log shard entry and index line landed with the implementation.
