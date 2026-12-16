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
