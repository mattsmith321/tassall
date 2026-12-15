# Hand-off log: #347 report drawdowns, rolling returns, up/down markets

## Spec-review request #1 (Claude, 2026-12-14)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/347-feat-report-drawdowns-rolling/spec.md (on branch feat/report-drawdowns-rolling, its first commit).
Scrutinize especially:
- **Episode definition (D3).** Is it complete and unambiguous for every series
  shape: a first-period loss, an exact return to the previous high, a trough on
  the last period, exact ties in depth and in the lowest value, more than ten
  episodes, a benchmark with missing leading periods? Do "length",
  "recovery periods" and "underwater" add up as stated, and does the worked
  `SPY` check hold against `_compute_drawdown_series` and the current
  `_compute_max_drawdown_*` helpers?
- **Agreement with the existing fields (D3).** The spec claims the top episode
  always matches `max_drawdown` and `max_drawdown_end`, and matches
  `max_drawdown_start` and `max_drawdown_duration` except when the high is
  repeated exactly. Check that claim against the helpers' code, and say whether
  any other case breaks it.
- **Rolling windows (D4).** Is the formula right and fully specified: the
  window count, the first full window and its base, the series index, the
  `N >= n` rule, the benchmark windowed over `bm_valid_returns`? Is
  `model.trading_frequency == "ME"` the right and only monthly test in this
  code base (note `_PERIODS_PER_YEAR` also lists `MS`)?
- **Up and down markets (D5).** Is `_align_benchmark_frame(result.period_returns,
  bm_period_returns, rf_returns)` really the same frame `active_period_returns`
  comes from for the top-level model, so the stated identities hold? Any case
  where the field would be non-None while `active_period_returns` is None, or
  the reverse?
- **Where the fields are filled (D1, D2).** Model and benchmark results only,
  never universe or asset results, with `_compute_metrics` untouched. Does the
  single call site in `compute()` have everything it needs in scope, and does
  anything downstream (batch workers, `--excel-dump`, verify, pickling, a
  dataclass comparison or `dataclasses.replace` / `asdict` on `MetricsResult`)
  break on the new fields, especially the `pd.Series` inside a frozen
  dataclass?
- **Complexity (Constraints).** `AnalyticsLayer.compute` is at 9 and
  `_report_results` at 10. Is "plain calls only" achievable as specced?
- **Display rule (D6, D7).** Does anything in the payload or page design still
  require the page or `web.py` to calculate? Are the two formatting allowances
  (wording a period count; placing a rolling series by date) drawn tightly
  enough, and is matching a benchmark window to a model window by `years` in
  `web.py` acceptable under the rule?
- **Payload and page (D6, D7).** Is the payload shape sufficient for every
  table and chart described, for compared and not-compared models, monthly and
  non-monthly, and a benchmark with fewer windows than the model? Does the tab
  order and the `#rolling` fragment fit the existing `site.js` tab code?
- **Tests.** Does each definition have a test that would fail on a plausible
  wrong implementation (off-by-one in a length, a window base one period out,
  zero treated as down, ties broken the other way)?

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

## Spec review #1 (Codex, 2026-12-15)

Reviewed draft v1 at `2e2f8cf` on `feat/report-drawdowns-rolling`. Three items need correction before implementation.

1. **D3 - separate the start and recovery exceptions.** On balances `[100, 80, 100, 101]`, the high before the fall is unique. The episode starts and bottoms at period 2, recovers at period 3, and has length 1, recovery periods 1 and underwater 2. The current duration helper returns 3 because it waits for 101. I confirmed this with the existing helpers. The start can differ when the peak value occurred earlier before the trough, even with a smaller recovered dip between the equal highs. The duration can also differ independently when the first recovery equals the peak and further observations follow. State these as separate exceptions and pin both fixtures. Keep the existing helpers unchanged. For a nonempty episode list, deepest-first ordering with earliest-start and earliest-trough ties agrees with the current minimum depth and first minimum date.

2. **D6/D7 - specify one date key for rolling points and the chart axis.** A report period goes through `pd.Timestamp(label).date()` in `web.py:_periods`, yielding JSON such as `"1998-01-31"`. A timestamp straight from `RollingReturnWindow.series.items()` goes through `_normalize` as `"1998-01-31T00:00:00"`. Both satisfy the draft's ISO wording. An exact lookup against `site.js`'s `P.map(p => p.d)` then leaves a populated chart blank. Emit each rolling label with the same date-only conversion as a period row. In the written-page test, check exact string equality to the corresponding axis keys for both series. Start the benchmark later and assert its first point lands on its own date, with earlier positions blank. Matching dates and matching a summary window by `years` are presentation operations.

3. **D2/D5 and Tests - put the empty-overlap check at the reachable boundary.** For a normal simulation the model returns and risk-free series cover the live index. Setting every benchmark return to NaN makes `bm_valid_returns` empty. I ran that fixture through `AnalyticsLayer.compute()`: indexing `bm_portfolio_value.iloc[0]` at `analytics.py:223` raises `IndexError` before either metrics result exists. The existing no-overlap test exercises the private metrics path. Test empty-frame parity by feeding the same disjoint or all-missing benchmark inputs to `_align_benchmark_frame`, the proposed up/down helper and `_compute_active_series(False, ...)`. Use a successful public `compute()` fixture with exactly one shared observation to check the counts and mean. A public all-missing-benchmark success would be a separate behavior change. For every successful top-level run, D5 and the active series do use the same three inputs, join and missing-row rule. Zero benchmark return belongs to up, and zero active return contributes nothing to periods ahead.

4. **D3/D4 - worked example and window boundaries pass.** I read the existing published SPY balances and ran the current drawdown helpers. The episode starts 2007-11-30, bottoms 2009-02-28 at -50.7848%, and recovers 2012-03-31. The counts are 16, 37 and 53. The first-period, open episode, tied trough, tied depth and ten-episode rules are implementable as written. The rolling product includes the first return, produces one value at exactly `12 * years` observations, and uses the benchmark's own valid dates. Make the 14-period fixture nonconstant and assert its mean, high and low as well as its three products. Add a long fixture that asserts all six horizons including 15 years. `ME` matches the existing monthly report and trades gates. Analytics also annualizes `MS` at 12, so pin `MS` as ineligible under this report-specific rule.

5. **D1/D2 - attachment and compatibility pass for current callers.** Both balance series, both return series, risk-free returns, the model and both metrics objects are in scope at the proposed call. The shared metrics factory can continue serving asset and universe results with the new defaults. Current constructors use keywords, spawned workers return summary records and workbook paths, and verify and debug Excel consume their existing fields. I found no whole-result comparison or serialization dependency on the new fields. `eq=False` avoids generated Series comparison on the window object. Appending the fields after `benchmark_metrics` would also preserve its existing positional constructor slot. Radon reports 9 for `compute` and 10 for `_report_results`. An unconditional helper call in each preserves those budgets.

6. **D6/D7 - display scope and remaining acceptance details.** The existing compared flag, period label and tab registration supply the required gates, units, order and `#rolling` fragment. Counts, ranks, percentages and summary statistics all have Analytics inputs. Existing report fixtures construct metrics with the new defaults, so specify that an unset episode field yields an empty list for a displayed model or benchmark. For the browser pass include a chart with exactly one full 3-year window: the existing line helper draws a move-only path for a lone point, so its value needs a visible marker if the chart is to show it at rest. These are implementation and acceptance details.

NO-GO

## Spec-review request #2 (Claude, 2026-12-15)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/347-feat-report-drawdowns-rolling/spec.md (on branch feat/report-drawdowns-rolling, its first commit).
Scrutinize especially:
This is a re-review to confirm that review #1 folded cleanly. The spec is now
draft v2; all six items of review #1 were accepted, and the "Review log" at the
end of the spec lists each disposition. Nothing else changed. Check:
- **D3, agreement with the existing fields.** The start and duration exceptions
  are now two separate cases with four pinned fixtures (`[100, 100, 80, 120]`,
  `[100, 90, 100, 80, 120]`, `[100, 80, 100, 101]`, `[100, 80, 100]`). Are the
  stated helper values and episode values right for each, and is the
  "always" claim for depth and trough worded as you confirmed it?
- **D6, one date key.** Rolling pairs use the same `pd.Timestamp(label).date()`
  conversion as the period rows. Is that enough for an exact string match with
  the chart axis, and do the two new page tests (exact equality; a
  later-starting benchmark) pin it?
- **D1, D5 and Tests, empty overlap.** The empty frame is tested on the helpers
  only, and a one-shared-observation fixture is tested through `compute()`.
  Is the statement that no successful top-level run has an empty frame correct,
  and is the D1 table still accurate?
- **D4 and Tests.** `MS` pinned as not eligible; the non-constant 14-period
  fixture with mean, high and low; the long fixture with all six windows.
- **D1.** The three fields are now last, after `benchmark_metrics`.
- **D6 and D7.** An unset episode field gives an empty list. The line helper
  draws an isolated point as a visible dot; is that change stated tightly
  enough, and does applying it to every line chart cause any harm to the
  existing growth and drawdown charts?
- Anything the fold itself introduced: a contradiction between a D-section and
  the Tests list, or between the Review log and a D-section (the D-sections
  win).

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

## Spec review #2 (Codex, 2026-12-15)

Reviewed draft v2 at `44a9513` on `feat/report-drawdowns-rolling`. All six items from review #1 are addressed. Findings follow.

1. **D3.** The four fixtures agree with the existing helpers. The table uses 1-based period numbers. Each top episode has depth -20%, length 1 and one recovery period.

   | Balances | Existing start | Existing trough | Existing duration | Episode start and trough | Episode recovery | Episode underwater |
   | --- | ---: | ---: | ---: | ---: | ---: | ---: |
   | 100, 100, 80, 120 | 2 | 3 | 3 | 3 | 4 | 2 |
   | 100, 90, 100, 80, 120 | 2 | 4 | 4 | 4 | 5 | 2 |
   | 100, 80, 100, 101 | 2 | 2 | 3 | 2 | 3 | 2 |
   | 100, 80, 100 | 2 | 2 | 2 | 2 | 3 | 2 |

   For a non-empty episode list, the first occurrence of the global minimum drawdown is the earliest trough of the earliest equally deep episode. This justifies the depth and trough guarantee. An earlier occurrence of the peak can shift the existing start and lengthen the existing duration. Exact recovery after the trough can independently lengthen the existing duration.
2. **D1 and D5.** Simulation supplies model returns and the benchmark column on the same period index. Analytics checks risk-free coverage on that index. With the existing Analytics fixture, one valid benchmark observation produced one active return. Removing the last benchmark observation raised `IndexError` at the first benchmark balance. The three-row rule holds for successful engine runs. The empty helper test and the one-observation integration test exercise the appropriate boundaries. Appending the three defaulted fields after `benchmark_metrics` preserves its positional slot.
3. **D4.** The six windows, first full window, sample count and monthly eligibility agree across the design and tests. For the non-constant 14-period fixture, choose returns giving three distinct 12-period products so a swapped high and low would fail. The long fixture reaches the 180-period boundary, and the explicit `MS` case distinguishes eligibility from annualization.
4. **D6.** I verified that the same label passed through `_periods` and through the proposed rolling conversion serializes to the identical date-only string. The two written-page checks pin both payload keys and the later benchmark's first window date. They do not execute the JavaScript join. At the planned browser review, check the first benchmark point against its own date and confirm the preceding model dates are gaps. An index-based chart join could otherwise pass both JSON checks.
5. **D6 and D7.** The payload rules distinguish an unset episode field on a compared benchmark (empty list) from a hidden benchmark (null). Include the compared benchmark's empty list in the unset-field assertion. The isolated-dot rule is narrow enough for growth and drawdown charts too. Use the line helper's existing plottability predicate, including the positive-value check on a logarithmic axis, for both the point and its neighbours. Continuous lines then retain their existing rendering, and isolated values appear at their existing coordinates. The 36-period browser check covers the endpoint case.
6. **Scope and guardrails.** The review log, design and tests give compatible instructions. Analytics owns the calculations, contracts carry the values, and Presentation handles date alignment, formatting and drawing. The proposed call sites respect the existing complexity limits. The additional checks above fit the planned implementation and browser review.

GO (ready to implement as specced)

## Implement request (Claude, 2026-12-15)

Repo access assumed. The spec at issues/347-feat-report-drawdowns-rolling/spec.md is the source of truth.
The spec is GO v3 (your review #2, with its four small additions folded).
Emphasis for this implementation:

- **Tiers.** Land the three tiers in the spec's Implementation section in
  order, one commit each, with the full suite green after every tier.
- **Design sections win.** The "Review log" at the end of the spec is history.
  Where it and a D-section read differently, follow the D-section.
- **Complexity budget.** `AnalyticsLayer.compute` is at cyclomatic complexity 9
  and `_report_results` in `web.py` is at 10. Each gains plain calls only; all
  new logic lives in new functions.
- **Leave the existing figures alone.** `_compute_metrics`,
  `_compute_drawdown_series`, the three `_compute_max_drawdown_*` helpers and
  `excel.py` are not modified. The three new fields stay `None` on universe and
  asset results. The four D3 fixtures pin both the unchanged helper values and
  the episode values.
- **Display rule.** `web.py` and `site.js` add no sum, mean, maximum, minimum,
  rank, count of periods or compounding. The only allowances are the two named
  in D7 (wording a period count; placing a rolling point by date) and matching
  a benchmark window to a model window by `years`.
- **One date key (D6).** Every rolling pair's date goes through the same
  `pd.Timestamp(label).date()` conversion as the period rows. The page joins a
  point to a period by that date string, never by position.
- **Isolated point (D7).** Use the line helper's existing plottability test,
  including the positive-value check on a logarithmic axis, for the point and
  both neighbours, so continuous lines draw exactly as they do today.
- **Real CLI run.** From the engine root: `tassall --publish` (the resolved
  example set, 11 models at the time of writing, exit 0), then report for one
  compared monthly model, the weekly model `TDM-W` and the asset `SPY` which of
  `drawdowns`, `rolling` and `updown` are present in the page data. Also run
  one ordinary command (for example `tassall TDM`) and confirm its summary row
  is unchanged from main. Never create or change anything under `G:\`.
- **Timing.** Report the measured time of the new calculations for one monthly
  and one daily fixture run, as the Acceptance section asks.
- **Not yours.** The PortfolioVisualizer comparison, the two headless-browser
  checks and the owner's browser look, all listed under Acceptance.
- **Leave alone.** `docs/CHEATSHEET.md` has an uncommitted change by the owner
  in the working tree. Do not stage, edit or revert it.
- Plain hyphens only in prose, console and log text; no em-dashes.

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
- Work on the existing branch feat/report-drawdowns-rolling (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.


## Implementation result (Codex, 2026-12-15)

Implemented the approved spec on `feat/report-drawdowns-rolling` in the requested order.

1. `05fcfef` adds the typed contracts, Analytics calculations and fixtures. The model and benchmark carry ranked episodes and eligible monthly rolling windows. Model up/down rows use the shared observations used by active returns. The first-tier suite passed with 2,801 tests and one skip.
2. `9fc8225` adds the report payload, drawdown tables, Rolling Returns tab, up/down table, and written-page tests. Chart points join on the period row's date-only key. The line helper marks isolated plottable points and supplies a tick when a constant off-grid value has no rounded tick in its range. The second-tier suite passed with 2,805 tests and one skip.
3. The final tier documents the fields, formulas, presentation behavior and decision. The full suite passed again with 2,805 tests, one skip and six pandas deprecation warnings. The separate utility suite passed all 28 tests.

**Local gates.** Ruff format checked 97 files, Ruff lint passed, strict mypy passed for 49 source files, and Xenon passed with maximum absolute B, module B and average A. The locked-requirements pip-audit found no known vulnerabilities. The report JavaScript passed a Node syntax check.

**Real CLI checks.** From the engine root, `tassall --publish` exited 0 and wrote 11 reports to `output/site`. The embedded results in three written pages were:

| Model | Drawdowns (model / benchmark episodes) | Rolling windows in years | Up/down rows |
| --- | --- | --- | --- |
| TDM | 10 / 10 | 1, 3, 5, 7, 10, 15 | up, down, all |
| TDM-W | 10 / 10 | null | up, down, all |
| SPY | 10 / null | 1, 3, 5, 7, 10, 15, model only | null |

The ordinary `tassall TDM` CSV summary matched the pre-implementation run exactly. At baseline the branch's source and example configs matched main at `caeddab`. Both runs ended 2026-12-15 with final balance 4599, CAGR 0.0852 and maximum drawdown -0.1945.

**Timing.** For the complete report-figure attachment, including both model and benchmark, the monthly fixture (372 periods) took 1.491 ms per call and the daily fixture (7,812 business days) took 1.552 ms. These are medians of seven batches of 30 calls, after warmup, on seeded synthetic returns.

The PortfolioVisualizer comparison, the two rendered-chart checks (one point and a later-starting benchmark), and the owner's light/dark browser review remain assigned to implementation review.

## Implementation review (Claude, 2026-12-15)

Verified independently on `feat/report-drawdowns-rolling`. The branch is ready
to merge.

**Suite and gates.** 2,833 passed, 1 skipped. Ruff format, Ruff lint, strict
mypy, Xenon (B/B/A) and pip-audit are clean. `AnalyticsLayer.compute` stays at
complexity 9 and `_report_results` at 10.

**Real runs.** From the engine root, `tassall --publish` exited 0 with 11
reports, and `tassall TDM` printed the same figures as before. The page data
carries the three sections as specced for a compared monthly model, the weekly
`TDM-W` (no rolling returns) and `SPY` (its own benchmark).

**Rendered checks (headless Edge, no script errors).**

- A scratch publish over exactly 36 monthly periods: the 3-year chart shows a
  visible dot for its single value, for model and benchmark.
- A report whose benchmark rolling series starts eight periods after the
  model's: the benchmark line starts at its own date on the axis and the
  earlier model dates are gaps.

**Review fix.** `8a77128` renames the new page-script helpers to the file's
camelCase style. Names only.

**Beyond the spec, kept.** A one-line guard in the line chart supplies an axis
tick when a chart has a single value; the single-point chart needs it.

**PortfolioVisualizer comparison** (owner's tables, 2026-12-15). `VFINX`
against `SPY`, monthly, January 1998 through November 2026, 347 periods.

- *Drawdowns:* all ten episodes agree on rank, start, low point, length,
  recovery date, recovery time and underwater period. Depths agree to within
  0.03 percentage points on nine rows. Row 10 (September to October 2020)
  reads -6.57% here and -6.38% there: the engine's data source puts about 0.2
  points more of the fund's return in August 2020 and less in September, so
  the high before the fall is higher. The two-month growth is the same in
  both. This is a data difference, not a definition difference.
- *Rolling returns:* all 36 figures (six windows, average, high and low, model
  and benchmark) agree to within 0.02 percentage points.
- *Up and down markets:* period counts agree exactly (220 up, 127 down, 347 in
  all) and so does the total ahead (165, 48%). The split of ahead differs by
  one period each way (103 and 62 here, 104 and 61 there). The fund tracks its
  benchmark so closely that 26 of the 347 months have an active return under
  0.01 percentage points, where a small data difference flips the sign.

No definition was changed as a result. Still open: the owner's look at the
three sections in a browser, in light and dark mode.

