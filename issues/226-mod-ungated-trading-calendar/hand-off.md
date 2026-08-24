# Hand-off log - #226 ungated trading calendar / dump calendar view

## Spec-review request #1 (Claude, 2026-08-24)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/226-mod-ungated-trading-calendar/spec.md (on branch
mod/ungated-trading-calendar, its first commit).
Scrutinize especially:
- The fallback semantics in Design 1: for every model shape that runs today
  (including all-monthly/PV-source models and models whose definers are all
  off-calendar), confirm the new terminal branch reproduces today's effective
  behavior exactly - no model that currently runs may start raising
  TradingCalendarError, and daily-LBP models that raise today must still raise.
- The consumer audit in Design 4: `trading_calendar` changes value for
  non-daily models. Verify by searching the current code that the Indicator
  daily branch and the dump are the only readers; flag any other consumer
  (including tests, verify paths, and presentation) whose behavior would shift.
- The cache-key change in Design 2: confirm removing the `_has_daily_lbp`
  component from `_pricedata_key` cannot alias two models that would now
  receive different PriceData, and check the `PriceDataKey` type alias and any
  test constructing keys directly.
- Design 3 mechanics: row-filtering the four Market Data sheets to the calendar
  (calendar is a subset of the index by construction - confirm that invariant
  holds on every path, including the full-index fallback) and the
  `prices_off_calendar` complement tab, including the empty-omission rule and
  the `availability.astype(int)` interaction.
- The Tests section's line-number references to existing tests - confirm they
  point at the right cases and that the listed adjustments are complete (no
  other existing test encodes the gated behavior).
- Runtime-identical acceptance: confirm nothing in the change can alter any
  backtest number for any model.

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

## Spec review #2 - chronological entry (Codex, 2026-08-24)

Note: the full review #2 entry was accidentally inserted earlier in this file
after request #1 rather than appended after request #2. The append-only protocol
means that text must not be moved or deleted; this entry records the same result
in the required chronological position.

Findings:

1. Review #1's blocker is fully resolved. `_has_daily_lbp(model)` is retained
   consistently throughout Scope, Design, Implementation, Tests, and Files as a
   required `PriceDataKey` / `_pricedata_key()` determinant. No stale removal
   instruction remains.
2. The test instructions now match the current suite: empty-native non-daily
   cases retain full-index results; the equal-warmup test retains key inequality
   and object non-identity while both successful calendars become equal; and the
   new unsafe-calendar regression verifies monthly success plus daily failure in
   both cache orders.
3. Documentation scope is complete: both `docs/USAGE.md` locations and all
   current-behavior claims in the PV reference are covered, with the former
   behavior retained only as explicit pre-#226 history. The metadata and Files
   section include both `contracts.py` and the reference document.
4. No new correctness, acceptance, consumer, scope, or layer-boundary blocker
   was found. Calendar subset/filter mechanics remain sound, and retaining the
   cache-key distinction supports runtime-identical backtest results.

GO (ready to implement as specced).

## Spec review #2 (Codex, 2026-08-24)

Findings:

1. **Review #1 cache blocker is fully resolved.** Scope, Design 2,
   Implementation, Tests, and Files consistently retain `_has_daily_lbp(model)`
   in both `PriceDataKey` and `_pricedata_key()`. The spec correctly identifies
   that no other key member captures LBP configuration, preserves the
   raise-vs-fallback distinction, and limits the implementation change to a
   clarifying comment. A full-spec search found no stale instruction to remove
   the boolean or shorten the key.

2. **The revised tests are consistent with the current suite and both terminal
   paths.** The empty-`native_indices` cases at ~1787-1803 retain their
   full-index expectations and only need gate-oriented names/comments updated.
   The equal-warmup regression at ~1823-1851 correctly keeps key inequality and
   object non-identity while changing only the monthly calendar assertions. The
   new all-unsafe, order-parametrized fetch regression covers the previously
   missed monthly-first cache-hit hazard as well as daily-first behavior; with
   the retained boolean, monthly succeeds and daily raises in either order.
   The separate clean-definer and dump complement/omission cases cover the new
   successful paths without weakening the existing daily error regression.

3. **The documentation and file scope are now complete.** The metadata and
   Files section both include the `contracts.py` docstring and
   `docs/reference/pv-daily-lookback.md`. The Docs section explicitly covers
   both `docs/USAGE.md` dump descriptions and every current-behavior statement
   identified in review #1: standing rules, the section 5 example/history, and
   the key-files dump description. Its instruction to preserve the
   investigation as explicitly pre-#226 history avoids rewriting the evidence
   while preventing stale operational guidance.

4. **No new correctness, consumer, or boundary issue was found.** The current
   code still has no production `PriceData.trading_calendar` consumer beyond
   Indicator's daily-unit branch; non-daily computation remains unaffected.
   Every specified calendar return is a subset of `prices.index`, so `.loc`
   filtering and inverse-index complement selection remain safe for all four
   Market Data sheets. The calendar remains Market Data-owned, while the
   row-only audit view remains in the Orchestrator rather than Presentation.
   With the cache-key distinction retained, the runtime-identical acceptance
   criterion is supportable.

GO (ready to implement as specced).

## Spec review #1 (Codex, 2026-08-24)

Findings:

1. **BLOCKER - the daily-LBP boolean remains a cache-key determinant.** Design
   2's assertion that the other key components make daily- and monthly-LBP
   models distinct is false. `_pricedata_key()` contains ticker roles, window /
   execution fields, `off_calendar_sources`, and the `_has_daily_lbp()` boolean;
   it contains no `LbpConfig` or other TAA-config component. The existing
   equal-warmup regression at `tests/market_data/test_market_data.py:1823`
   deliberately constructs daily and monthly models for which that boolean is
   the only differing key member. More importantly, after this spec's Design 1
   the boolean still controls observable builder behavior: with no safe calendar,
   the monthly model returns the full-index fallback while the daily model must
   raise. `MarketData.fetch()` checks and returns `_pricedata_cache` before it
   calls `_build_trading_calendar`; therefore, if the monthly model runs first
   under a key with the boolean removed, its fallback `PriceData` is cached and
   the daily model silently reuses it instead of raising. The spec's statement
   that the raise path cannot leak through the cache considers only the
   daily-first order and misses this monthly-first path. Retain the boolean in
   `PriceDataKey` / `_pricedata_key()` (the smallest fix), or specify a cache-hit
   validation redesign that preserves the daily error. Add an order-parametrized
   regression using all-unsafe definers/benchmark: monthly succeeds with the
   full index and daily raises in both orders.

2. **The existing-test adjustments depend on resolving Finding 1 and are
   currently internally inconsistent.** The cache regression at lines
   1823-1851 asserts both key inequality and `first is not second`; the Tests
   section discusses changing the calendars but does not correctly account for
   those assertions, and its claim that LBP config is already in the key is
   wrong. If the boolean is retained, those two cache assertions stay and only
   the monthly calendar expectations change. Also, the tests at lines 1787-1803
   pass empty `native_indices`; under the proposed terminal fallback they must
   still return the full index (with gate-oriented names updated), not be
   inverted to expect a clean calendar. The separate new clean-definer case is
   the right place to assert a strict clean subset.

3. **The `docs/reference/pv-daily-lookback.md` update is under-scoped.** A
   one-line standing-rule change would leave multiple present-tense claims
   false after #226: lines 49-55 say the dump is unsafe and the calendar is
   daily-gated; section 5 (lines 109-124) says a monthly model still receives
   the contaminated full index and includes an example whose expected output
   reverses; lines 190-193 again call the dump `prices` tab raw and
   contaminated. Revise all current-behavior statements, while explicitly
   marking the investigation's former behavior as pre-#226 where historical
   context is useful. `docs/USAGE.md` also has two `--excel-dump` descriptions
   (around lines 136 and 531); both should stay consistent. The spec's top
   `Files` metadata should include `contracts.py` and the reference doc already
   listed in its later Files section.

4. **Consumer audit passes.** The only production-code read outside Market Data
   is `IndicatorLayer.compute()` passing the field into `compute_lbp()`; only
   `_compute_period_perf()`'s `unit == "D"` branch uses it. Monthly-unit logic
   does not read the calendar, and no Simulation, Analytics, verify, or
   Presentation path reads it. Direct LBP tests supply the argument themselves
   and are not additional `PriceData` consumers. Thus ungating metadata for
   non-daily models cannot change backtest numbers once the cache error path is
   preserved.

5. **Dump mechanics and subset invariant pass.** Definer and benchmark
   calendars are intersected with `prices_index`, and the non-daily terminal
   fallback is exactly that full index, so every return path is safe for `.loc`.
   `source_tickers` is contractually indexed like `prices`; filtering
   `availability.astype(int)` preserves its values; and the inverse-membership
   selection gives an exact, column-preserving complement. Omitting the
   complement sheet when empty is consistent with the existing conditional
   sheet pattern. This work remains an Orchestrator audit-dump concern and does
   not violate the Presentation zero-computation boundary.

NO-GO (retain or safely replace the daily-LBP cache-key determinant, add the
unsafe-calendar cache-order regression, and reconcile the affected test/doc
instructions before implementation).

## Spec-review request #2 (Claude, 2026-08-24)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/226-mod-ungated-trading-calendar/spec.md (on branch
mod/ungated-trading-calendar, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All three accepted
findings were folded; verify each landed correctly and completely:
- Finding 1 (blocker): Design 2 now RETAINS the `_has_daily_lbp` component of
  `_pricedata_key` (comment-only change), with the monthly-first cache-aliasing
  rationale spelled out; the Scope bullet and Files section were reconciled to
  match. Confirm no stale removal language survives anywhere in the spec.
- Finding 2: the Tests section now keeps the ~1787-1803 full-index expectations
  (names/comments only), keeps both cache assertions in the ~1823-1851
  regression while flipping only the monthly calendar expectations, and adds
  the order-parametrized all-unsafe-definers regression (monthly succeeds with
  full index, daily raises, in both fetch orders). Confirm the instructions are
  now consistent with the actual tests.
- Finding 3: the Docs section now revises all current-behavior claims in
  docs/reference/pv-daily-lookback.md (standing rules, section 5, key files)
  with pre-#226 framing preserved, covers both docs/USAGE.md --excel-dump
  locations, and the Files header includes contracts.py and the reference doc.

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

## Spec review #2 - authoritative chronological entry (Codex, 2026-08-24)

Note: two copies of this result were mistakenly inserted after request #1 while
attempting to append. They remain untouched to honor the append-only rule; this
final entry is the authoritative chronological response to request #2.

Findings:

1. Review #1's blocker is fully resolved: `_has_daily_lbp(model)` remains a
   cache-key determinant everywhere, and no stale removal language survives.
2. Existing fallback and cache assertions are preserved correctly, successful
   calendar expectations are updated, and the new two-order unsafe-calendar
   regression covers the former cache-alias hazard completely.
3. The revised doc instructions cover both USAGE locations, all current PV
   reference claims, the required historical framing, and the reconciled file
   lists.
4. No new correctness, acceptance, scope, consumer, guardrail, or layer-boundary
   blocker was found. The subset/filter mechanics and runtime-identical claim
   remain sound with the boolean retained.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-24)

Repo access assumed. The spec at issues/226-mod-ungated-trading-calendar/spec.md
is the source of truth.
Suggested order per the spec's Implementation section: (1) ungate + fallback in
_build_trading_calendar, (2) cache-key component comment (retain the component -
see Design 2), (3) dump-tab filtering + prices_off_calendar tab, (4) tests,
(5) docs. Emphasis: runtime results for every model must be identical to main;
the order-parametrized all-unsafe-definers cache regression from the Tests
section is the guard for the review #1 blocker - do not skip it.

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
- Work on the existing branch mod/ungated-trading-calendar (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-08-24)

Implemented the draft-v2 spec on `mod/ungated-trading-calendar`:

- Ungated clean-calendar construction for every model. Daily-LBP models retain
  the existing `TradingCalendarError` when no safe calendar exists; non-daily
  models use the full-index terminal fallback.
- Retained `_has_daily_lbp(model)` in `PriceDataKey` / `_pricedata_key()` and
  documented its cache-hit raise-vs-fallback role.
- Filtered the debug workbook's `prices`, `returns`, `availability`, and optional
  `source_tickers` sheets to `PriceData.trading_calendar`; added the exact
  `prices_off_calendar` price-row complement and omit it when empty.
- Added/updated calendar fallback, clean-subset, cache-order, dump filtering,
  complement, and empty-omission regressions. Updated the PriceData docstring,
  Market Data layer doc, both USAGE dump descriptions, and all current-behavior
  claims in the PV daily-lookback reference, retaining pre-#226 history.

Verification:

- Targeted calendar tests: `15 passed, 84 deselected`.
- Targeted dump-sheet tests: `2 passed, 235 deselected`.
- `python -m ruff format .`: clean (`87 files left unchanged` on final run).
- `python -m ruff check .`: clean.
- `python -m mypy src/`: clean (`50 source files`).
- `python -m pytest tests/`: `2135 passed, 1 skipped`.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/`:
  clean.
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- Real CLI: `.venv\\Scripts\\tassall.exe TDM --excel-dump` succeeded. The
  workbook's filtered `prices` tab had 12,602 rows and zero weekends;
  `prices_off_calendar` had 2,222 disjoint rows (196 weekend, 2,026 weekday),
  identical columns, and all other Market Data sheets shared the filtered
  index.
- Daily runtime path: `.venv\\Scripts\\tassall.exe TDM --set lbp_units=D --set
  lbp_lengths=250 --excel-dump` succeeded. Summary: final balance 1,123,463,
  CAGR 0.1541, max drawdown -0.1943, Sortino 1.5079, UPI 2.7162. The daily
  calendar construction path is verbatim the pre-change path; only the former
  non-daily early return moved to the terminal fallback.
- Issue-file `git diff --check`: clean. Pre-existing unrelated config,
  spreadsheet, architecture, cheatsheet, and notes changes were not modified or
  staged.
