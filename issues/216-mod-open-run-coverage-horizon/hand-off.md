# Hand-off log - #216 open-run coverage horizon

## Spec-review request #1 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/216-mod-open-run-coverage-horizon/spec.md (on branch
mod/open-run-coverage-horizon, its first commit).
Scrutinize especially:
- The closed-run no-change guarantee: does the two-pass restructure of
  `_check_coverage` (market_data.py) really reproduce today's records
  byte-for-byte when `open_run` is False, including the no-valid-rows branch
  and gap ordering as tests observe them?
- The frontier definition's edge cases: single-ticker universes (frontier ==
  own last_valid, so an open run can never flag - is that acceptable and
  covered?), tickers present in config but absent from the price frame, and
  mixed-granularity comparisons via `_after_window_end`.
- The `CoverageGap.window_end` semantics change: any consumer beyond
  `_log_coverage_gaps` and excel's `has_trailing` that reads `window_end` and
  would be affected by it carrying the frontier for open runs.
- The months-short arithmetic in `_log_coverage_gaps` against a frontier
  `window_end` (same-month lag -> "0 month(s) short" - is the message still
  sensible, or does the wording need a floor/period-aware phrasing?).
- xenon headroom: `_check_coverage` is already large; check the suggested
  restructure keeps it at B or forces the helper extraction the spec allows.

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

1. **Blocking - the suggested two-pass shape does not preserve closed-run gap
   ordering.** The current single loop appends each ticker's trailing record at
   that ticker's position in the `universe_tickers` set traversal. The proposed
   pass 1 appends no-valid-rows records immediately, while pass 2 appends
   ordinary trailing records, so a mixed case can change from `[ordinary,
   no-valid]` to `[no-valid, ordinary]`. That violates the byte-for-byte
   closed-run record guarantee even though the record fields are unchanged.
   Require both kinds of trailing record to be emitted in the original encounter
   order after the horizon is known (or otherwise preserve the existing order),
   and add a closed-run regression containing one no-valid ticker plus one
   valid-but-trailing ticker that asserts exact list equality/order.

2. **Blocking - the open-run frontier is undefined when there are no valid
   checked rows.** `max(last_valid)` has an empty input when every present
   universe ticker has no valid row in the window, and also when every configured
   universe ticker is absent from the price frame. Design 5 defines the records
   for individual no-valid tickers but does not define how the between-pass
   horizon selection avoids `max([])`. Specify the empty-frontier behavior (an
   early return of the already-created no-valid records is consistent with the
   stated semantics) and test both all-present-but-all-NaN and all-configured-
   but-absent open runs.

3. **Blocking - the proposed months-short message is not honest for daily or
   weekly frontier gaps.** `_after_window_end` can flag D/B dates or W-* ISO
   weeks that differ while `window_end` and `data_end` remain in the same
   calendar month; the existing year/month subtraction then logs `0 month(s)
   short`. The new D/B and W-* cases make that user-visible edge part of this
   feature. Revise the parenthetical to a unit/wording that represents sub-month
   lags accurately (or omit it) and add same-calendar-month D/B and W-* logging
   assertions. Flooring the count to one would still misstate a one-day lag as
   one month.

4. **Blocking - the requested `CoverageGap` contract text contradicts the
   no-valid exception.** Design 3 says open-run `window_end` is the frontier and
   is the horizon actually used, while Design 5 requires an open-run no-valid
   record to retain `model.end_date` even though no frontier comparison occurs.
   The docstring acceptance must explicitly document that exception rather than
   claiming every open-run trailing record carries the frontier. The field's
   inline comment (`# model.end_date`) also needs synchronization; limiting the
   change to the prose block would leave the contract internally inconsistent.

5. **Test coverage is weak for two explicitly called-out frontier boundaries.**
   A valid single-ticker open universe is necessarily clean because its own
   `last_valid` is the frontier. That is consistent with the owner-approved
   uniform-staleness trade-off in Design 6, but it should be stated explicitly
   and pinned with a test. Likewise, the existing closed-run absent-column test
   does not prove that an absent configured ticker is excluded from an open-run
   frontier; add an open-run case with present peers plus an absent configured
   ticker.

6. **No additional `CoverageGap.window_end` production consumer was found.**
   Outside Market Data, only `Orchestrator._log_coverage_gaps` reads the value;
   Excel uses only the existence of a trailing record. Other occurrences are
   tests or whole-contract equality checks, so no Excel behavior change is
   needed.

7. **Xenon headroom is adequate but not unlimited.** Current radon output rates
   `_check_coverage` B at CC 7. A careful second pass plus open-run selection and
   empty-frontier handling should remain at or below B/10; the spec's permitted
   helper extraction remains sufficient if implementation branches exceed that.

NO-GO (resolve blocking findings 1-4 before implementation)

## Spec-review request #2 (Claude, 2026-08-25)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/216-mod-open-run-coverage-horizon/spec.md (on branch
mod/open-run-coverage-horizon, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1's blocking findings 1-4 folded
cleanly (findings 5-7 were accepted as test additions / confirmations).
What changed in v2:
- Finding 1: Design 7 added - traversal becomes `sorted(universe_tickers)`
  (the old set order was never deterministic), all trailing records emitted
  in single-traversal encounter order with the horizon resolved first;
  Implementation restructured to collect-then-emit; exact-order closed-run
  mixed-kind regression test added. Check the sorted-traversal amendment is
  sound and the "byte-for-byte" language is now consistently "contents
  unchanged, order deterministic" everywhere.
- Finding 2: Design 1 defines the empty frontier (all-NaN and all-absent
  open runs skip lag emission; max() never sees empty input); both tests
  added.
- Finding 3: owner chose calendar days - message parenthetical is now
  `(N day(s) behind)` computed as `(window_end - data_end).days`; Design 4
  updated, same-calendar-month D/B and W-* logging assertions added. Check
  the wording/unit is fully consistent across Design 4, Implementation, and
  Tests.
- Finding 4: Design 3 now documents the no-valid exception explicitly
  (open-run no-valid records keep model.end_date) and requires the
  contracts.py inline comment on window_end to be synchronized with the
  prose.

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
