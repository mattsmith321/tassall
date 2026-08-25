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

## Spec review #1 (Codex, 2026-08-25)

Findings:

- BLOCKER - Design 3's no-guard claim is false for the documented
  `trading_calendar=None` fallback. In that path `calendar` is exactly
  `prices.index`, so `calendar.intersection(prices.index)` excludes nothing. A
  terminal foreign Saturday after a W-FRI close is assigned by pandas to the
  following W-FRI bucket; `resample(...).last()` creates a price for that
  bucket, the proposed relabel puts its score on the Saturday, and Design 4
  reindexes to the same raw calendar, so the spurious bucket survives. Being
  in-bucket is not proof that a row is canonical. Revise the design to define a
  safe fallback behavior (or explicitly remove/support-gate that fallback) and
  require a regression with `trading_calendar=None` plus a terminal foreign
  weekend row. The runtime canonical-calendar path is sound.
- BLOCKER - The file inventory and design miss the named-weight resolver.
  `src/tassall/model_store/lbp_weights.py::_months` explicitly accepts only M
  and D, and `tests/model_store/test_lbp_weights.py` explicitly asserts that KW
  rejects W. Thus an otherwise valid weekly model with `lbp_weights: KW` (or a
  CLI KW override combined with W units) still fails before normal LBP
  validation. Decide and specify W's KW conversion (with implementation, docs,
  and tests), or explicitly make and document KW+W as a validation restriction.
  Leaving this implicit contradicts the stated W unit vocabulary and the
  existing documented weight-symbol surface.
- BLOCKER - Bare `trading_frequency: W` is accepted and is required to parse in
  the tests, while pandas interprets bare `W` as `W-SUN`; the spec also says the
  resample rule is used verbatim but lists W-SUN as out of scope because nothing
  trades weekends. Define whether bare W deliberately means Sunday-labeled
  periods whose last canonical close is normally Friday, or whether it is
  normalized to a weekday alias. Add an exact indicator expectation for that
  case so its inherited anchor is not left to an undocumented pandas default.
- The W-FRI/W-THU test language is not tight enough by itself. A branch that
  hard-codes W-FRI can still emit W-THU-labeled output after the caller's final
  resample, and a holiday-free 5N equivalence check naturally favors W-FRI.
  Require hand-calculated near-end and far-end close pairs for both W-FRI and
  W-THU on data where those closes differ, and assert the exact returns at both
  output grids. Keep the holiday far-end case as a separate exact assertion.
- Current tests that use W as the unsupported sentinel are broader than the
  spec identifies: besides `tests/indicators/test_lbp.py::test_unknown_unit`,
  `tests/model_store/test_model_store.py::test_unknown_lbp_unit_fails_during_hydration`
  and
  `tests/test_orchestrator.py::TestApplyOverrides::test_unknown_lbp_unit_override_fails_during_recompute`
  must move to Q (and the KW unsupported-unit test must change according to the
  decision above). Conversely,
  `TestMonthlySourceRestrictions::test_monthly_source_weekly_lbp_unit_raises`
  already covers `_SUB_MONTHLY_LBP_UNITS` containing W, so Design 5 should say
  retain/confirm that test rather than add a missing one.
- The two-seam cross-field placement is otherwise correct. `_parse_core`
  supplies the stripped effective `core["trading_frequency"]` before
  `_parse_strategy_specific` builds the TAA config, and validating the final
  Model on all three `_apply_overrides` returns catches a flat frequency-only
  change, an LBP-units-only change, and both changes together. Scanning the
  default plus three explicit universe configs can name the offending context.
- Design 4's `{D, W}` terminal canonical reindex is correct and sufficient when
  the canonical calendar is supplied. It is safe for pure W, W+M, and W+D: all
  period branches restore the common input index before accumulation, and the
  one canonical sub-selection occurs only before the terminal resample. It does
  not repair the raw-index fallback described in blocker 1.
- The `(length + 1) * 8` warmup is sufficient for length 1 with an ordinary
  leading holiday/empty partial week: 16 calendar days still supplies the two
  non-empty weekly points needed by `pct_change(1)`, and surplus history remains
  inert under Simulation truncation. A first-live-score regression would be
  stronger than checking only the integer formula, but the formula is not a
  blocker.
- Xenon helper extraction need not be mandatory. Radon measures the current
  `_compute_period_perf` at B(8); the straightforward additional W branch makes
  it B(9), still below the CC 10 gate. The pre-authorization plus an explicit
  xenon acceptance gate is adequate, especially once the fallback correction
  determines how much branch logic is actually needed.

NO-GO (resolve the raw-calendar fallback, KW+W behavior, and bare-W anchor semantics).

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/222-feat-weekly-lbp-unit/spec.md (on branch
feat/weekly-lbp-unit, revised to draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three blockers
were resolved as follows; check each resolution against the current code:
- Blocker 1 (raw-calendar fallback): the W branch now REQUIRES an explicit
  trading_calendar (None raises ValueError; regression test specced), and
  Design 3b extends the market_data clean-calendar fail-fast gate
  (_has_daily_lbp, market_data.py:78 and the TradingCalendarError at
  :633-638) to W units. Confirm this eliminates the spurious-terminal-bucket
  path end to end, and that leaving D's legacy None-fallback untouched is
  coherent.
- Blocker 2 (KW+W): decided to SUPPORT it - _months gains
  length * 5 / _TRADING_DAYS_PER_MONTH for W (Design 5b), with the existing
  KW-rejects-W test flipped to acceptance. Confirm the conversion and test
  inventory are complete.
- Blocker 3 (bare W): decided to NORMALIZE bare trading_frequency W to
  "W-FRI" before any validation, at both the INI parse gate (_parse_core)
  and the --set flat-override resolution, for ALL models (Design 2).
  Confirm both seams are correctly identified, that no other surface reads
  the raw pre-normalization value, and that the weekly set dropping bare
  "W" is consistent everywhere the spec references it.
Also folded: exact two-grid (W-FRI/W-THU) hand-computed test requirements,
the full unsupported-unit sentinel migration to Q (three tests), Design 5
reworded to retain the existing monthly-native-W test, a first-live-score
warmup regression, and the softened xenon note (B(9) measured).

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

## Spec review #2 (Codex, 2026-08-25)

Findings:

- BLOCKER - The missing-calendar resolution does not yet close the public
  fallback path in the current call graph. `compute_lbp` replaces
  `trading_calendar=None` with `prices.index` at line 183 and passes that
  non-None raw index through `_accumulate_weighted_scores` to
  `_compute_period_perf`. A None check only in the new W branch therefore
  cannot fire for `compute_lbp(..., trading_calendar=None)`, and the original
  foreign-Saturday failure remains reachable through the Indicator module's
  public entry point. Specify an early W-containing-config check in
  `compute_lbp` before its legacy fallback (or preserve Optional through the
  call chain), and require the missing-calendar regression to exercise
  `compute_lbp`, not only the private period helper. D can retain its existing
  fallback independently.
- BLOCKER - Every new Market Data layer-doc path is misspelled as
  `docs/layers/market_data.md`; the tracked authoritative file is
  `docs/layers/market-data.md`. The underscore path conflicts with
  `docs/AGENTS.md`'s explicit content-doc naming rule and could create a second,
  non-authoritative layer document. Correct the header, Docs, and Files
  inventories to the dash path.
- The Market Data design is correct if `_has_daily_lbp` is truly generalized
  at all of its existing call sites: `_pricedata_key` already includes that
  helper at line 103, so making it D-or-W both preserves the fail-fast behavior
  across memo hits and prevents an M-unit full-index result from being reused by
  a W-unit model. The acceptance inventory should explicitly extend the
  existing equal-warmup cache-key and both-fetch-order regressions from D/M to
  W/M. A direct `_build_trading_calendar` raise alone would not pin this
  end-to-end cache invariant. Update the cache-key comment's current
  "daily raise vs non-daily fallback" wording at the same time.
- The KW fold is complete and mathematically consistent. `length * 5 / 21`
  converts W to the same approximate-month basis as D, the constant cancels for
  pure-W KW vectors, and the specified mixed W/M/D hand calculation covers the
  only unit-sensitive resolver. Flipping the current W-rejection test plus the
  mixed-unit test is sufficient.
- The bare-W normalization seams are correctly identified. `_parse_core` is
  the sole hydration read of `trading_frequency`, and its result feeds every
  later validator and Model consumer. `_resolve_override_value` runs before
  every final `dataclasses.replace`, so normalizing the flat override there
  also composes correctly with simultaneous LBP overrides. The CLI variant
  label may retain the user's raw alias, but no execution surface consumes it.
  The W-unit cross-field set should contain only explicit W-<day> aliases;
  retaining bare W in general sub-monthly helper sets is harmless defensive
  compatibility for directly constructed Models, not an anchor ambiguity.
- The exact W-FRI/W-THU near-end and far-end assertions now pin the inherited
  grid adequately, and the separate holiday and drift cases cover the two
  distinct failure modes from review #1.
- The xenon fold is internally inconsistent but not a code-design blocker:
  Design 3 still says the added branch will "likely break" the gate, while the
  Constraints section correctly records measured B(8) -> B(9), under CC 10.
  Replace the stale Design 3 sentence so the spec consistently says helper
  extraction is optional and gate-driven.
- The 16-day length-1 warmup remains sufficient for an ordinary leading
  holiday/empty partial bucket, and the added first-live-score regression now
  tests the actual outcome rather than only the formula.

NO-GO (enforce the missing-calendar rule at the public compute_lbp seam and correct the Market Data layer-doc path).

## Spec-review request #3 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/222-feat-weekly-lbp-unit/spec.md (on branch
feat/weekly-lbp-unit, revised to draft v3).
Scrutinize especially:
This is a re-review to confirm review #2 folded cleanly. Both blockers and
both accepted refinements were resolved as follows:
- Blocker 1 (public fallback path): Design 3 step 1 now places the
  missing-calendar check in compute_lbp itself, BEFORE the lbp.py:183 legacy
  fallback ("W" in config.units and trading_calendar is None -> ValueError),
  with the W branch keeping only a defensive equivalent; the regression test
  is required to exercise the public compute_lbp entry point. Confirm this
  closes the reachable path.
- Blocker 2 (layer-doc path): every reference now reads
  docs/layers/market-data.md (dash); header, Docs, and Files inventories
  corrected.
- Cache-key finding: Design 3b now requires generalizing _has_daily_lbp at
  ALL call sites including _pricedata_key (market_data.py:103), updating the
  cache-key comment wording, and the test inventory extends the equal-warmup
  cache-key and both-fetch-order regressions from D/M to W/M.
- Xenon consistency: the stale "likely break" sentence in Design 3 is
  replaced; Design 3 and Constraints now both record measured B(8) -> B(9),
  helper extraction optional and gate-driven.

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

## Spec review #3 (Codex, 2026-08-25)

Findings:

- Review #2 blocker 1 is fully resolved. The required early check at the
  public `compute_lbp` seam runs before line 183 can replace None with the raw
  price index, so mixed configs containing W cannot enter the unsafe fallback.
  Keeping the equivalent private-branch check provides the direct-helper
  backstop, while the unchanged D fallback preserves existing behavior.
- The runtime path is closed end to end. Generalizing `_has_daily_lbp` to D-or-W
  at every call site makes `_build_trading_calendar` fail before Indicator when
  no clean calendar exists, and using that same predicate in `_pricedata_key`
  prevents an earlier M-unit full-index memo from bypassing the gate. The
  specified equal-warmup and both-fetch-order W/M regressions pin the cache
  invariant rather than testing only the helper in isolation.
- Review #2 blocker 2 is fully resolved. Every Market Data layer-doc reference
  now targets the tracked `docs/layers/market-data.md`; the header, Docs, and
  Files inventories comply with the repository's content-doc naming rule.
- Bare-W normalization remains complete at the two effective input seams, and
  the cross-field validator receives only the normalized Model value. The
  explicit weekday set, override-composition cases, and normalization tests are
  sufficient to keep pandas' W-SUN default out of execution.
- KW's W conversion, the three unsupported-unit sentinel migrations, the exact
  W-FRI/W-THU value assertions, holiday/far-end regressions, mixed-unit and
  foreign-row coverage, first-live-score check, and retained monthly-native
  guard form a complete acceptance inventory for the new behavior.
- The complexity language is now consistent: B(8) -> B(9) remains within the
  CC 10 gate, with extraction optional if implementation details change that
  measurement. No layer-boundary, contract, registry, or deferred-scope
  guardrail is violated.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-25)

Repo access assumed. The spec at issues/222-feat-weekly-lbp-unit/spec.md is the
source of truth.
Follow the Implementation section's suggested order (model_store normalization/
vocabulary/validator/warmup -> lbp_weights KW -> orchestrator override path ->
market_data gate -> lbp.py W branch -> contracts docstring -> tests -> docs).
Emphasis: the compute_lbp early missing-calendar check must land BEFORE the
line-183 legacy fallback, and the _has_daily_lbp generalization must cover
every call site including _pricedata_key. The acceptance-level honesty check
(2 6 10 W vs 10 30 50 D allocation diff) is run and recorded at close by
Claude/Matt - do not block on it; implement and verify the rest.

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
- Work on the existing branch feat/weekly-lbp-unit (already created; the issue
  folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation (Codex, 2026-08-25)

Changed:

- Added `W` to the LBP unit vocabulary, normalized bare `trading_frequency: W`
  to `W-FRI` at INI and CLI override seams, and enforced the explicit
  `W-MON` through `W-FRI` cross-field rule after hydration and every override
  composition path.
- Added KW weekly conversion using `length * 5 / 21` approximate months and
  weekly warmup derivation using `(length + 1) * 8` calendar days.
- Added the Indicator weekly branch using the model's weekly alias verbatim,
  canonical calendar rows, last-in-bucket anchors, N-week returns, and
  same-index forward fill. Public `compute_lbp` now rejects a W-containing
  configuration without an explicit trading calendar before the legacy
  fallback. The terminal canonical-row guard now covers D and W.
- Generalized the Market Data clean-calendar gate and PriceData cache-key
  determinant from D-only to D/W.
- Added regression coverage for parsing, validation contexts, all override
  compositions, warmup, KW weights, exact W-FRI and W-THU anchors, Friday
  holidays, D/W equivalence and holiday drift, mixed W/M units, foreign rows,
  the public missing-calendar seam, first-live scoring, Market Data failure,
  and both cache fetch orders. Unsupported-unit sentinels now use `Q`.
- Updated `docs/MODEL-CONFIG.md` and the Indicator, Model Store, and Market Data
  layer docs. Per the implementation request, the close-stage
  `docs/DECISIONS.md` and `CLAUDE.md` updates and the allocation honesty check
  remain for Claude/Matt.

Verification:

- `python -m ruff format .`: clean, 87 files unchanged on the final full run.
- `python -m ruff check .`: passed.
- `python -m mypy src/`: passed, 50 source files.
- `python -m pytest tests/`: 2174 passed, 1 skipped.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/`:
  passed. `_compute_period_perf` is B (10).
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- Real CLI: `.venv\\Scripts\\tassall.exe TDM-W --set lbp_lengths=2,6,10
  --set lbp_units=W,W,W --set lbp_weights=EQ --excel-results` completed.
  Run Summary: 1998-01-01 through 2026-08-25, final balance 9592, CAGR 8.18%,
  max drawdown -29.25%.

Implementation complete. No push, PR, merge, or main-branch action performed.
