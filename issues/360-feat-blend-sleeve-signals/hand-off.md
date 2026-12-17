# Hand-off log: #360 Signals tab on a blend's report

## Spec-review request #1 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/360-feat-blend-sleeve-signals/spec.md (on branch feat/blend-sleeve-signals, its first commit).
Scrutinize especially:
- **The memo as the source of sleeve runs (D5).** Is every `MODEL` ticker of a
  blend present in `_constituent_result_cache` by the time
  `_execute_loaded_run` calls Analytics, in serial runs, in spawned batch
  workers, in a weight sweep, and for a nested blend? Is the memo key the spec
  proposes to factor out the complete key, and can the memo be read without
  the cache-hit log replay? Does reading it hold results alive or change
  anything about `_constituent_result_cache.clear()`?
- **The sleeve's `Model` (D4).** The memoised model has the blend's window
  imposed through `_apply_overrides`. Is its `open_run`, `end_date` and
  `taa_config` what `_build_model_signals` needs, and does using the blend's
  `as_of` for every sleeve give the same eligible labels the sleeve's own
  report would get?
- **Card periods from the calendar (D2).** #357 keys a tactical model's cards
  to its decision index; this spec keys a blend's cards to the as-of month and
  matches each sleeve's `PeriodSignal` by `period_end`. Check the two agree
  for a sleeve whose decisions are current, on each row of D2's table, and say
  exactly what a sleeve shows in the cases #357 handled specially: a sleeve
  whose decision index lags the as-of month, a clipped historical `next_close`
  sleeve, a sleeve with a single decision row, and a sleeve whose terminal row
  is NaN. Is "No signal for <S>" truthful in each?
- **Matching (D4).** `final` is "the started `PeriodSignal` among
  `(signals.final, signals.current)` whose `period_end` equals `final_end`".
  Can both candidates match one card, or a not-started signal slip through?
- **Agreement (D9).** The spec claims a sleeve run over the blend's window
  gives the same latest decisions as the sleeve's own run when the end date is
  the same. Check that against warmup handling, `validate_frequency_compatibility`,
  imposed `start_date` later than the sleeve's own, and sleeves with
  membership universes or backfills. Is the proposed agreement test buildable
  with the fixtures in `tests/test_model_blend_integration.py` plus a monthly
  tactical sleeve?
- **Kinds (D3, D4).** Are the four kinds exhaustive and correctly derived from
  the sleeve's `Model`: a `PORTFOLIO` sleeve with and without `MODEL` tickers,
  an `ASSET` sleeve, a weekly or daily tactical sleeve, a monthly tactical
  sleeve whose `_build_model_signals` returns `None`? Is D1's "at least one
  sleeve has kind `signal`" the right condition for showing the tab?
- **`compute` signature (D4).** Does adding `sleeves` as a keyword argument
  with a default disturb any caller or test double of `AnalyticsLayer.compute`,
  and does `compute` really stay at complexity 9?
- **D6 tables.** Are the titles, the finished messages and the rows table
  exhaustive, with one answer for every reachable state? Is the link rule
  right for sleeves published under a display name, and is anything in D6 or
  D7 computed in Presentation?
- **Existing outputs.** Confirm nothing changes for a non-blend, for a blend's
  figures, or for the workbook and console, and that no sleeve is run twice.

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

## Spec review #1 (Codex, 2026-12-16)

Reviewed draft v1 at `f486350` on `feat/blend-sleeve-signals` against the merged #357 implementation. The two calendar cards and period matching work. Three assumptions need revision before implementation.

1. **D9 promises agreement for runs that can produce different picks.** I ran the same monthly XDM model through Market Data, frequency validation, Indicators, Signals, Decisions and Simulation with an end date of March 31, 2020. The source reported daily frequency and supplied weekly observations. A 100-day offensive lookback gave the model 202 calendar days of warmup. With a January 2017 start the input contained 198 observations and the final offensive decision selected A at 100%. With a February 2020 start it contained 37 observations and the final offensive decision had no eligible asset. Both runs succeeded and both price stamps were March 27. Warmup is measured in calendar days and cannot guarantee 100 observations on a sparse calendar. Membership and validity also affect available rows, coverage is checked within the requested window, and a mixed-cadence backfill can pass or fail next-close validation depending on the imposed start. Keep the blend's imposed-window decision authoritative. Test agreement for identical effective inputs, as-of date and matching started periods. Test the shorter-window difference as valid. A finished tactical card's synthetic current record corresponds to no blend row. A stale sleeve can have a standalone final for a different month. Browser check 4 and the docs need the same qualifications.

2. **D3/D4 describe a nested blend that the engine rejects.** I passed a parent with `MODEL|CSV-Blend-Test` through `ModelStore.validate_model_references`. It raised the existing “nested blends are not supported” error before any sleeve run. `_validate_one_reference` rejects any constituent containing a MODEL reference, including a MODEL benchmark. Remove the nested kind, badge, and production acceptance expectation for this issue, or explicitly mark them as defensive behavior for hand-built inputs. Supporting nested execution would expand scope. Fixed PORTFOLIO and ASSET sleeves are reachable, as are weekly/daily tactical sleeves at compatible cadences. A monthly sleeve with no eligible labels falls into the proposed tactical fallback. Test that case explicitly, including a mixed blend that still gets a tab. D1's gate on at least one built `ModelSignals` is consistent even when that sleeve has no started row for either displayed month.

3. **D5 needs to specify how the second lookup avoids I/O.** The complete memo key in `_constituent_result` is resolved file path, case-folded section, imposed start, imposed end and resolved catalog scope. Bare section references use the warmed index, but single-section filenames are accepted too. `MODEL|tdm-test.ini` passed reference validation; two successive `resolve_reference` calls each invoked `_sections_in_file` and parsed the INI. Factoring the current resolution into a helper and calling it twice breaches D5's no-additional-I/O requirement. Carry the already resolved reference/key or the direct sleeve result from assembly to Analytics. Test a filename reference and assert that collecting sleeves adds zero resolutions, strategy runs and coverage-warning replays.

4. **Memo contents and lifetime.** Every direct MODEL ticker on a successful supported blend has gone through `_fetch_composite_prices` before Analytics. The serial memo is shared across the batch and weight sweeps. Under spawn, lookup must happen in the worker that ran that blend; each worker owns its own memo. A benchmark-only reference gets no row, and a ticker also used as benchmark gets one configured row. The cached model has the imposed dates, its own TAA settings and `open_run` recomputed against Model Store's injected today. The host as-of date works for that embedded run. Standalone runs get separate local timestamps and can cross midnight. Temporary `SleeveRun` references ending with the Analytics call preserve batch clearing. Persist only the derived facts on metrics. Preserve existing cache-hit warning replays for actual execution reuse during sweeps.

5. **D2 and D4 alignment.** Verified the three worked dates with the installed ME offset and `_period_finished`. The final/current labels are November/December, October/November and October/November respectively. At month-end #357's live versus pinned no-row wording agrees with `is_finished and model.open_run` for a current sleeve. Started candidates have distinct period labels, so equality plus `is_started` gives at most one match. A sleeve one month behind can still fill the mid-month final card if its last decision matches that label. Older periods have no match. A clipped historical next-close sleeve can still supply its last decision. A single unfinished row supplies current only. A matched NaN stance shows “No signal for <S>” unless a partial gap takes precedence. Specify that zero matched rows yields no shared price date, and test zero, missing, mixed and ahead dates. The D6 title and message rules otherwise cover these cases. The “latest” suffix must use a displayed stance after applying the waiting rule.

6. **Links and labels.** Use the configured reference to join to `Constituent.published_name` and use `report_file_name` for the link. This preserves display names and filename sanitization. The publish identity map lists planned reports. It cannot establish that the standalone target has a Signals tab or score tables for the displayed month. A failed standalone run even has a local placeholder. Qualify the scores note and browser expectation, or define a fallback link to the report for those cases. Labeling the weight column “Target weight” would make the configured percentage clear on a blend that drifts between rebalances.

7. **Callers, tests and scope.** Radon measures `AnalyticsLayer.compute` at 9. One unconditional assignment using the existing as-of value adds no branch. The optional keyword preserves direct calls, and the Orchestrator test doubles inspected accept keywords. Share the exact trades gate: it tests a nonempty `indicator_data.by_universe` mapping, not whether any particular frame contains rows. The CSV integration fixture is buildable with an added monthly XDM sleeve using CASH/SAVINGS, M lookbacks and signal-close execution. Exercise the batch-to-Analytics path: the fixture's existing direct two-argument Analytics calls will intentionally have no sleeves. Assert rows in a spawned report and target weights across two sweep variants as well as existing return parity. The contract and presentation split can preserve figures, workbook and console without rerunning a sleeve.

NO-GO (narrow D9's agreement guarantee, reconcile the nested-blend requirement with Model Store validation, and specify sleeve retrieval that preserves D5's I/O boundary).

## Spec-review request #2 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/360-feat-blend-sleeve-signals/spec.md (on branch feat/blend-sleeve-signals, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #1 folded cleanly. The spec is now
draft v2. All seven findings were accepted; the Review log at the end of the
spec maps each to its outcome. What changed:
- **D9 (finding 1, blocking).** The claim that the latest decisions depend
  only on the end date is withdrawn, with your sparse-calendar case as the
  reason. Agreement is now guaranteed only for identical effective inputs
  (date range, settings, as-of date) and a started card for the same month.
  Four valid differences are listed. The tests assert agreement in the first
  case and a valid difference under a later imposed start. Check the
  guarantee is now true as stated and that browser check 4 carries the same
  qualification.
- **Nested blends (finding 2, blocking).** The `blend` kind, the badge and
  its rows are removed from D3, D4, D6 and D7, and Scope says why. Kind
  `signal` now means "passes the trades-report gate", so a monthly tactical
  sleeve with no eligible decision is `signal` with `final` and `current`
  `None`, and D1 shows the tab when at least one sleeve is of that kind. Say
  whether that is consistent everywhere, and whether a tab whose every signal
  row reads "No signal for <S>" is acceptable.
- **D5 (finding 3, blocking).** The second lookup is gone.
  `_fetch_composite_prices` collects a `SleeveRun` per ticker reference from
  the objects it already has, and they travel to `_execute_loaded_run` beside
  the prices and result, with `_run_loaded_model` keeping its two-value
  return. The requirement is zero added resolutions, strategy runs and
  warning replays, tested with a filename reference. Is that route workable
  in the current code, and does it hold in a weight sweep and under spawn?
- **D3 and D4 (findings 4, 5, 7).** The gate is stated exactly (the
  `by_universe` mapping, not its frames). Matching is stated with `is_started`
  and "at most one match". A paragraph lists what matching gives in #357's
  special cases. The shared prices date needs at least one matched row. A
  ticker that is also the benchmark is one row; a benchmark-only reference
  has none. `SleeveRun` lives only for the Analytics call.
- **D6 and D7 (findings 5, 6).** The "latest" sentence is judged after the
  waiting rule. The link is joined by configured reference and its limits are
  stated; the note now reads "Open a sleeve's report for the scores behind
  its decision." and appears when any row has a link. The weight column is
  "Target weight".
- **Tests.** The Orchestrator group now goes through the batch path with a
  monthly `XDM` sleeve over `CASH` and `SAVINGS`, covers a spawned run and a
  two-variant sweep, the zero-added-work assertion, the agreement case and the
  valid-difference case.
Also say whether the fold introduced any inconsistency between D1 to D9, the
Tests and the Scope.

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

## Spec review #2 (Codex, 2026-12-16)

Reviewed draft v2 at `5454741` on `feat/blend-sleeve-signals`. D5 fixes the repeated lookup, and the removal of nested sleeves agrees with Model Store validation. The remaining issues concern what the page promises and what the acceptance tests require.

1. **D9 and browser check 4 still give different conditions for agreement.** The main D9 guarantee works for the same effective window, settings, price data and as-of date, comparing a started decision for the same month. Both paths use `_build_model_signals`. D9's last sentence then says setting a common start date guarantees agreement. A standalone sleeve can still have a different pinned end date, or receive a publish override that the embedded sleeve does not receive. Also qualify the sentence in D2 about agreement for current sleeves. Browser check 4 checks the date range and month alone and unconditionally expects a Signals tab at the destination. Make it require the D9 conditions for comparing decisions. Check navigation to the planned report separately: a successful report with no Signals tab selects Summary, and a failed report displays its placeholder. Neither needs a change to #357.

2. **D6's scores note promises something a reachable table cannot deliver.** Consider an unpublished monthly tactical sleeve beside a published ASSET sleeve. D1 correctly shows the blend tab, and the only link opens the fixed holding's report. The prescribed note sends the reader there for decision scores. A published monthly sleeve can also have no scores or no tab in its standalone report. Use neutral wording such as “Select a linked sleeve to open its report” when any row links. Add the fixed-only-link case and a planned signal link whose destination has no tab. The configured-reference join, display-name filename, optional fragment and “Target weight” column are otherwise sound.

3. **Make the two D9 tests exercise the intended states.** I ran the existing CASH/SAVINGS histories through Market Data, frequency validation, the XDM pipeline and the production signal helpers. At the fixture's December 31, 2022 end, the standalone final held SAVINGS and its January current record had `is_started=False`; the blend must store `None` for that match. Pinning the end to December 15 also left no started December row on these month-end sources. A December 15 report clock with the December 31 input window gave two started rows and equality between the two helpers. Specify a controlled clock or suitable daily observations for a positive two-card test, and explicitly assert absence for an unmatched synthetic record. Moving the start from January 2020 to November 2022 on the dense series left the final decision identical. Use genuinely sparse observations for the different-pick test, as in review #1, or give it a separate fixture. A later start alone does not establish that expected result.

4. **D5 is workable on the normal batch path.** The existing loop processes tickers before the benchmark, deduplicates shared references and already holds both the imposed model and its result on hits and misses. Collect those direct ticker references locally and pass them alongside the host result. Keep the existing two-value wrapper and a single execution of the strategy and frequency validator. This works for serial sweeps and worker-local memos. The existing sweep test spies on `_run_loaded_model` and counts host calls as well as sleeve calls. If the host takes a new inner path, move the spy to the common execution point and preserve those assertions. Count filename resolutions and warning replays against the same batch/publish path, which already resolves links in `_published_constituents`. Use at least two submitted tasks to exercise spawn. Inspect a rendered report or capture worker-local metrics; the returned `RunSummaryRecord` has no `blend_signals` field. Give sweep variants distinct output names if both write reports.

5. **D1-D4 are consistent on missing decisions.** The three kinds cover supported inputs. A monthly sleeve passing the exact trades gate can have no eligible decision; the tab with explicit “No signal for <S>” rows conveys that fact and the configured weights. A finished current card shows its message. Matching started records by month, suppressing dates for zero or disagreeing matches, and testing the displayed stance after the waiting rule all agree with #357. The proposed flow keeps period logic in Analytics, output wording in Presentation and bulky sleeve results out of batch return records. The engine and workbook need no changes for the remaining corrections.

NO-GO (align D2, D9 and browser check 4 on the agreement and link guarantees, remove the unsupported scores promise, and specify fixtures that exercise the two D9 comparisons).

## Spec-review request #3 (Claude, 2026-12-16)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/360-feat-blend-sleeve-signals/spec.md (on branch feat/blend-sleeve-signals, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #2 folded cleanly. The spec is now
draft v3. All five findings were accepted; the Review log maps each to its
outcome. What changed, and nothing else:
- **Agreement, stated once (finding 1).** D9's closing sentence no longer
  says a shared start date gives the guarantee; it says that removes one
  source of difference. D2's sentence about a current sleeve now refers to
  the signals #357 builds from the same sleeve run and points to D9. Browser
  check 4 is split: navigation to the planned report (Signals tab, Summary
  when there is none, placeholder for a failed sleeve), and a comparison that
  requires every D9 condition. Check D2, D9 and the browser checks now give
  one consistent condition.
- **The note (finding 2).** It reads "Select a linked sleeve to open its
  report." when any row has a link, and promises nothing about scores. A web
  test covers an unpublished monthly tactical sleeve beside a published
  `ASSET` sleeve.
- **D9 tests (finding 3).** Agreement on both cards uses an input window
  through December 31, 2022 with a `RunContext` dated December 15, 2022. A
  second test asserts `None` for a sleeve whose own current signal is not
  started. The different-pick test uses a sparse fixture as in review #1, not
  the dense CSV histories. Say whether these three are now buildable and
  reach the states they name.
- **Orchestrator tests (finding 4).** Tests inspect a rendered report or
  capture metrics inside the run; the spawned case uses at least two
  submitted tasks; the sweep test keeps its call counts, with the spy moved
  to the common execution point if the host takes an inner path; the
  zero-added-work assertion is measured on the same batch or publish path as
  on `main`.
Also say whether this fold introduced any inconsistency elsewhere in the spec.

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

## Spec review #3 (Codex, 2026-12-16)

1. D2 now identifies the embedded sleeve run as the source of both signals. D9 and browser check 5 require identical effective inputs, the same as-of date and a started card for the same month before comparing stance, holdings and dates. A shared publish start removes only one difference. Browser check 4 independently covers navigation to Signals, Summary and a failed report's placeholder.
2. D6's note describes what every link does. The web test with an unpublished monthly tactical sleeve and a published ASSET sleeve exercises the case where the only link opens the fixed holding's report. One nonblocking wording issue remains in the Goal section. Its last sentence about scores implies every sleeve links to its own Signals tab. D6 and the browser checks give the implementer an unambiguous rule.
3. All three D9 tests are buildable. On the month-end CSV fixture, a window through December 31 with a December 15 report date yields a November final and a started December current. Dating the report December 31 yields a synthetic January current with `is_started` false, so the blend stores `None`. For the different-pick case, the earlier sparse-source run selected A at 100% with the longer window and had no eligible asset with the shorter one. Both runs finished on March 31 with prices through March 27. These fixtures exercise three distinct assertions.
4. The D5 tests can observe metrics inside a serial run and inspect the rendered file from a spawned run. At least two submitted tasks with two workers exercise the process pool. Distinct output names preserve each variant's report. Moving the sweep spy to the shared execution point preserves the existing run and frequency-validation counts. Comparing the same batch or publish path on both revisions includes the existing filename resolution during rendering and makes the warning-replay and strategy-run counts meaningful.
5. The scope and layer boundaries hold. The Orchestrator supplies already executed sleeve runs, Analytics owns period matching and signal construction, and Presentation formats the results and resolves report links. The revision requires no change to strategy execution, nested-model validation or the tactical report. I found no further acceptance gap that blocks implementation.

GO (ready to implement as specced)

## Implement request (Claude, 2026-12-16)

Repo access assumed. The spec at issues/360-feat-blend-sleeve-signals/spec.md is the source of truth.
The spec is GO v4: review #3's one wording note is folded into the Goal (see
its Review log), with no design change since the draft you approved.
Emphasis for this implementation:
- Order: `contracts.py` (D3), Analytics (D2, D4), the Orchestrator (D5),
  `web.py` (D6), then the page (D7, D8).
- Reuse #357 as it is: `_build_model_signals`, `_period_finished`, the as-of
  date, `PeriodSignal`, and the `web.py` formatting helpers. Add no rule of
  your own about which period is final, and change nothing on the tactical
  Signals tab.
- D5: carry the sleeve runs forward from `_fetch_composite_prices`. Do not
  resolve a reference or call `_constituent_result` a second time.
  `_run_loaded_model` keeps its two-value return. Zero added resolutions,
  strategy runs and warning replays; one strategy run and one frequency
  validation per model, as today.
- D4: share the exact trades-report gate between `_compute_gated_trades_report`
  and the sleeve path. Match a sleeve's signal to a card by `period_end`, and
  only when `is_started` is true. `SleeveRun` objects must not outlive the
  Analytics call; keep only `BlendSignals` on the metrics.
- `AnalyticsLayer.compute` is at complexity 9 and must not gain a branch.
- There is no kind for a nested blend: Model Store rejects one.
- D6: all text is composed in `web.py` and tested there; each table is
  ordered, first match applies. Links are joined by configured reference to
  `Constituent.published_name`. The page computes nothing.
- D9 is a statement of limits, not something to enforce. Build the three D9
  tests on the fixtures the spec names: the mid-month report date for
  agreement, the last-day report date for the `None` case, and a sparse
  fixture for the different pick.
- `blend-signals-mock.html` in the issue folder is the styling and layout
  reference. Do not edit it. Its column header "Weight" becomes "Target
  weight". Where the mock differs from D6 or D7, the spec wins.
- Do not edit the engine's example `configs/*.ini`.
- The browser checks in the spec's Tests section are run by Claude at review
  on a scratch run root. If you can drive headless Edge, report what you saw;
  do not commit scratch pages.
- Docs listed in the spec's Docs section are part of this change. The
  decision-log entry is not; Claude writes it at close.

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
- Work on the existing branch feat/blend-sleeve-signals (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.


## Implementation (Codex, 2026-12-16)

Implemented v4 on `feat/blend-sleeve-signals`. Monthly blend reports now show final and in-progress cards with one row per configured ticker. Analytics uses the existing tactical report gate, period clock and signal builder. It matches only started decisions for each card's month. Composite price assembly passes the already-executed ticker sleeves to Analytics, and the metrics retain only the derived signals. Presentation formats the cards and links to reports by configured reference. Updated the contract, layer, architecture and usage documentation.

- The integration tests cover serial and spawned reports, weight variants, benchmark-only references, both started cards and the closed-month case. On the sparse weekly history both runs finished March 31 with prices through March 27. The standalone sleeve selected A at 100%, while the shorter imposed window had no eligible asset.
- Ran the same two-variant CSV batch on archived `main` and the feature branch. Both made six filename resolutions, three strategy runs and three frequency validations. Both emitted exactly two trailing coverage warnings for the sleeve, including the second variant's cache replay.
- The engine suite passed with 2,857 tests and one skip. The final combined engine and utilities run passed with 2,885 tests, one skip and six pandas deprecation warnings. Ruff format and lint, strict mypy on all 49 source files, xenon at the CI thresholds and the locked-requirements pip-audit passed.
- The complete TDM CLI summary matched `main` using the same cache. Engine-root publish exited 0 with 11 reports. An independent scratch publish exited 0 with eight reports and all five configured sleeve rows on both blend cards.
- Headless Edge showed the cards side by side at 1,280 pixels in dark mode and stacked at 480 pixels in light mode. Summary opened Signals. The TDM rows matched its own final VEU and current BND cards. Weekly and fixed links opened Summary. All eight scratch reports loaded without a script exception. A separate scratch publish deliberately failed one standalone sleeve; its successful blend linked to that sleeve's placeholder.

## Implementation review (Claude, 2026-12-16)

Reviewed `25179b7` against spec GO v4. Outcome: ready to merge after one small
fix made at review.

**Fix made at review.** The stance label on the blend table rendered in lower
case ("offensive"), where the mock and the tactical tab show "Offensive". One
CSS declaration (`text-transform: capitalize` on `table.sleeves .stance`).

**Independent checks.**
- Full suite 2885 passed, 1 skipped (includes `utilities/tests`). Ruff format
  and lint, strict mypy (49 files), xenon and pip-audit clean.
  `AnalyticsLayer.compute` is still at complexity 9.
- Existing outputs unchanged: for TDM, ADM, ADM-MB, BAA-Aggressive,
  BAA-Balanced, Universe-Demo, TDM-W and SPY, the metrics, the last trades,
  the trade count and `current_signal` are identical to the same run on
  main's source.
- Engine-root `tassall --publish` exit 0, 11 reports, none with blend signals
  (the engine has no blend example).
- Scratch run root adding a blend of seven sleeves (three monthly tactical, a
  weekly tactical, an unpublished fixed portfolio, a published fund, a plain
  ticker): publish exit 0, 12 reports.

**The blend page's data (spec D1 to D6).** `results.signals` is `None` and
`blend_signals` has one row per ticker in configured order; the target
weights add to 100. Final card "November 2026 signals for December 2026",
"Final. Prices through Nov 30, 2026."; card in progress "Current data (as of
Dec 16, 2026) for January 2027". TDM, ADM and BAA-Aggressive show VEU, TLT,
DBC (final) and BND, TLT, QQQ (in progress). The weekly sleeve reads "No
signal view for this model"; the fixed portfolio, the fund and the plain
ticker read "No signal: fixed holding". Links: `#signals` for the three
signal sleeves, a plain report link for the weekly model and the fund, none
for the unpublished portfolio and the plain ticker.

**Agreement.** In that publish each of the three tactical sleeves' rows
matches that sleeve's own Signals tab on both cards. The blend and the
sleeves did not share a start date in this run, so this is an observation,
not the D9 guarantee; the guarantee and the valid-difference case are covered
by Codex's integration tests.

**Browser checks (headless Edge, spec Tests 1 to 7).**
- Check 1: the blend has Signals directly after Summary; the six monthly
  tactical reports keep theirs; the other five have none.
- Check 2: side by side at full width, stacked at 670px.
- Check 3: titles, lines, target weights, coloured stance labels and bold
  holdings as specified; plain rows are not emphasised.
- Check 4: links as listed above; a `#signals` link opens the sleeve's
  Signals tab and a plain link opens Summary.
- Check 6: the "What it holds" card links to the tab and opens it.
- Check 7: no script error on any of the 12 reports, light and dark.
- Check 5 (comparison under every D9 condition) was not reproduced in the
  browser; it is covered by `test_same_window_blend_signals`.

**Diff review.** Analytics reuses the trades-report gate through one shared
predicate, `_build_model_signals` and `_period_finished`; it matches started
signals by `period_end`. The Orchestrator collects sleeve runs inside
`_fetch_composite_prices`, keeps `_run_loaded_model`'s two-value return and
drops the runs after the Analytics call. `web.py` composes all text; the page
computes nothing. Docs listed in the spec are updated.

**Not covered here.** A real (non-headless) browser; the owner's own blends
(stock sleeves holding several names, a quarterly rebalance); a blend page on
a month's last calendar day, where the second card is a message.
