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
