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
