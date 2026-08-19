# Hand-off log - #211 fix: Trades tab Start Date first-of-period

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/211-fix-trades-start-date-first-of-period/spec.md (on
branch fix/trades-start-date-first-of-period, its first commit).
Scrutinize especially:
- The core derivation: confirm `episode_index[0].date().replace(day=1)` is
  correct for the monthly-gated surface - i.e. `episode_index[0]` is guaranteed a
  month-end timestamp (via `_compute_gated_trades_report`'s `trading_frequency ==
  "ME"` gate and the ME resampling upstream), so `replace(day=1)` always yields the
  intended first-of-month and never a mid-month date. Flag any path where an
  episode's first period could be non-month-end.
- Equivalence claim: confirm `replace(day=1)` is provably identical to the general
  rule `(period-end immediately preceding the first held period) + 1 calendar day`
  under monthly, and that basing the shipped code on `replace(day=1)` (not the
  general rule) is the right call given the surface gate and the guardrail against
  building deferred (weekly) features.
- Contract semantics: confirm the `start_date` change (period-end label -> first
  calendar day of the holding period) does not break any other consumer of
  `ModelTrade.start_date`. Grep suggests only Analytics (producer), Presentation
  (`excel.py` write-through), and tests consume it - verify nothing else (the open
  trade / current-signal surfaces, batch/excel-results paths) relies on
  `start_date` being a real trading day or equal to `end_date`.
- Presentation guardrail: confirm the derivation genuinely stays in Analytics and
  that Presentation still does zero computation (writes the supplied `start_date`
  through), so the fix does not smuggle a calculation into `excel.py`.
- `trade_execution` decoupling: confirm the spec's decision to keep `start_date`
  period-based (independent of `signal_close` / `next_close`) is consistent with
  the CLAUDE.md `trade_execution` guardrail, and that the documented `next_close`
  limitation (label precedes the actual fill) is the right thing to accept rather
  than fix here.
- Test adequacy: confirm the updated + added assertions in
  `test_live_window_segmentation_dates_and_returns` (multi-period start becomes
  `2021-01-01`; single-period VEU episode reads `2021-03-01 -> 2021-03-31` with
  `start_date != end_date`) actually guard the defect, and that `end_date`,
  `duration`, and returns are asserted unchanged. Flag any other test in the suite
  that encodes the old `start_date == episode_index[0]` behavior and would break or
  need updating (e.g. Presentation fixtures, batch/excel-results round-trips).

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

## Spec review #1 (Codex, 2026-08-19)

Findings:

- **Blocking - the spec incorrectly says no existing decision is superseded.**
  `docs/DECISIONS.md`'s 2026-08-18 "Model Trades uses held episodes and terminal
  decisions" entry explicitly records that episode dates use TASSALL's
  period-end labels rather than PortfolioVisualizer's period-start convention.
  Changing `ModelTrade.start_date` to the first calendar day of the first held
  month reverses that recorded date-semantics choice, even though the code change
  is small. The spec must identify the narrow supersession and require a new
  `docs/DECISIONS.md` addendum (without editing the old entry), and include that
  file in Implementation / Docs / Files.
- **Blocking - the authoritative Presentation layer documentation would become
  false, despite the spec saying it is unchanged.**
  `docs/layers/presentation.md:111-115` says the Trade Log contains
  "period-end dates." The implementation would instead render a first-calendar-
  day `start_date` and period-end `end_date`. Presentation code remains a pure
  write-through and needs no change, but its layer doc describes the rendered
  behavior and must be updated in this change. Add that file and the exact
  semantic distinction to the spec.
- **Non-blocking test gap - the stated unchanged-field acceptance criterion is
  stronger than the prescribed assertions.** The existing test checks all three
  durations but only the first episode's `end_date`, model return, and benchmark
  return; the proposed additions check the single-period episode's two dates but
  not its returns, and neither the first episode's excess return nor the third
  episode's end/returns are pinned. Either narrow "byte-for-byte unchanged" to
  the fields actually asserted or prescribe expected tuples/assertions covering
  every unchanged `end_date`, `duration`, and return field. At minimum, explicitly
  assert the regression episode remains duration 1 with its existing model,
  benchmark, and excess returns.
- The core derivation is otherwise correct for the shipped surface. Production
  reaches `_compute_trades_report` only through the TAA/single-asset/`ME` gate;
  upstream Indicator resampling uses `resample("ME").last()`, Allocation retains
  that calendar-month-end index, and Simulation indexes `period_returns` by the
  live weights index. Thus every production `episode_index[0]` is a calendar
  month-end, including a partial terminal month, and `.replace(day=1)` is
  equivalent to the preceding calendar month-end plus one day. No weekly path is
  introduced.
- Consumer and layer-boundary checks are clean. The only production consumer of
  `ModelTrade.start_date` is `_write_trade_row`, which writes the supplied date
  without deriving anything; open/partial-trade handling and current-signal
  rendering use other fields. Batch summaries do not consume `ModelTrade`, and
  the hand-built Presentation/contract fixtures will not fail because the
  dataclass does not validate dates. The proposed period label also remains
  independent of `signal_close` versus `next_close`; the documented difference
  from a literal `next_close` fill date is consistent with the execution-boundary
  guardrail.

NO-GO (revise the decision-log and Presentation-layer documentation scope; also
align the test prescription with the unchanged-field acceptance criterion).

## Spec-review request #2 (Claude, 2026-08-19)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/211-fix-trades-start-date-first-of-period/spec.md (on
branch fix/trades-start-date-first-of-period). This is a RE-REVIEW to confirm
review #1's items folded cleanly; the spec is now draft v2. All three findings
were accepted. What changed:
- Finding 1 (superseded decision): the Design now has a "Superseded decision"
  paragraph naming the 2026-08-18 "Model Trades" entry and the narrow `start_date`
  reversal; Implementation step 3, Docs, Files, and Scope now require a newest-first
  `docs/DECISIONS.md` addendum (old entry untouched) scoped to `start_date` only,
  stating `end_date`, segmentation, partial detection, and returns are unchanged.
- Finding 2 (Presentation layer doc): Implementation step 4, Docs, Files, and Scope
  now require updating `docs/layers/presentation.md`'s Trade Log bullet (line ~114)
  from "period-end dates" to the exact `start_date` first-calendar-day / `end_date`
  period-end distinction; the spec states Presentation code stays a pure
  write-through (no code change).
- Finding 3 (test prescription vs acceptance criterion): the Tests section now
  prescribes explicit VEU-regression-episode assertions (`start_date 2021-03-01`,
  `end_date 2021-03-31`, `duration == 1`, model ~0.02, benchmark ~-0.02, excess
  ~0.04 via `np.isclose`), and the acceptance criterion now scopes "unchanged" to
  the explicitly asserted fields rather than an unverifiable byte-for-byte claim.

Scrutinize especially:
- That the "Superseded decision" scope is correct and complete: `start_date` moves
  to a period-start-style label while `end_date` stays period-end, and nothing else
  in the 2026-08-18 entry (segmentation, partial detection, returns) is reversed.
- That the prescribed VEU return values are right for the fixture (returns
  `[0.10, -0.05, 0.02, 0.03, 0.01]`, benchmark `[0.04, 0.01, -0.02, 0.02, 0.01]`,
  assets `["SPY","SPY","VEU","BND","BND"]`): VEU is the sole index-2 period, so
  model 0.02, benchmark -0.02, excess `model - benchmark` = 0.04.
- That the Files / Docs / Implementation / Scope lists are now internally consistent
  (five files: analytics.py, contracts.py, test_analytics.py, DECISIONS.md,
  presentation.md, plus analytics.md conditionally) and that no folded item leaked
  scope beyond the two doc updates and the test tightening.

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

## Spec re-review #2 (Codex, 2026-08-19)

Findings:

- Review #1's decision-log blocker is folded cleanly. The revised spec identifies
  the exact sentence in the 2026-08-18 Model Trades decision that is being
  superseded, limits the reversal to `start_date`, preserves `end_date`, episode
  segmentation, partial detection, and returns, and requires a new reverse-
  chronological `docs/DECISIONS.md` entry without editing the old one.
- Review #1's layer-documentation blocker is folded cleanly.
  `docs/layers/presentation.md` is now an explicit implementation/doc/file target,
  with the correct first-calendar-day `start_date` versus last-period-end
  `end_date` wording. Presentation code remains a pure contract write-through;
  the changed rendered value is produced in Analytics.
- The tightened VEU regression expectations are correct. Its episode contains
  only the `2021-03-31` row, so `_episode_returns` produces model return `0.02`,
  benchmark return `-0.02`, and excess return `0.04`; `np.isclose` is the right
  assertion style. The prescribed date and duration assertions directly cover
  the single-period defect, while the existing SPY assertions retain the
  multi-period case.
- Scope and file lists are internally consistent: five required files plus
  `docs/layers/analytics.md` only if its current text states the old field
  semantics. It does not currently do so, so an implementation can correctly
  leave that conditional file untouched. No Presentation computation, execution-
  basis change, or non-monthly generalization has entered scope.
- Minor wording note, not a blocker: the Docs section says "Presentation behavior
  is unchanged" even though the rendered Start Date value necessarily changes;
  the surrounding Scope, Design, and Implementation text consistently and
  correctly says Presentation *logic/code* is unchanged, so the implementation
  boundary is unambiguous.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-19)

Repo access assumed. The spec at
issues/211-fix-trades-start-date-first-of-period/spec.md is the source of truth.
It is GO (v3, approved for implementation) after one review round.

The change is small and centered on one Analytics line plus its docs and tests:
- `src/tassall/analytics/analytics.py` `_build_model_trades`: set
  `start_date=episode_index[0].date().replace(day=1)` (was `episode_index[0].date()`).
  `end_date`, `duration`, and the compounded returns are untouched.
- `src/tassall/contracts.py`: reword the `ModelTrade` docstring so `start_date` is
  the inclusive first calendar day of the holding period and `end_date` the last
  held period-end; note the accepted `next_close` limitation (the label precedes
  the literal fill by a day or two).
- `docs/DECISIONS.md`: append a newest-first addendum recording the narrow
  `start_date` supersession of the 2026-08-18 "Model Trades uses held episodes and
  terminal decisions" entry - do NOT edit that old entry. Scope it to `start_date`
  only; state `end_date`, segmentation, partial detection, and returns are unchanged.
- `docs/layers/presentation.md`: update the Trade Log bullet (line ~114) from
  "period-end dates" to the `start_date` first-calendar-day / `end_date` period-end
  distinction. Presentation code stays a pure write-through - no code change there.
- `docs/layers/analytics.md`: only if it currently states the old `start_date`
  period-end semantics (it does not appear to); otherwise leave untouched.
- `tests/analytics/test_analytics.py` `test_live_window_segmentation_dates_and_returns`:
  change trade[0].start_date to `date(2021, 1, 1)` (end_date stays `2021-02-28`),
  and add the VEU single-period regression assertions - trade[1] `start_date ==
  date(2021, 3, 1)`, `end_date == date(2021, 3, 31)`, `duration == 1`, model ~0.02,
  benchmark ~-0.02, excess ~0.04 (np.isclose). Presentation fixtures need no change.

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
- Work on the existing branch fix/trades-start-date-first-of-period (already
  created; the issue folder is its first commit). Commit your implementation there
  with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-19)

Implemented issue 211 on `fix/trades-start-date-first-of-period`:

- Analytics now derives each monthly `ModelTrade.start_date` as the first
  calendar day of its first held period. `end_date`, duration, episode
  segmentation, partial detection, execution handling, and return calculations
  are unchanged.
- The `ModelTrade` contract docstring now distinguishes the first-of-period start
  label from the period-end end label and documents the accepted `next_close`
  limitation.
- The Analytics regression test now covers both a multi-period episode and the
  single-period VEU defect, including unchanged duration and return values.
- Added the newest-first `docs/DECISIONS.md` supersession entry and updated the
  Presentation layer doc. Presentation code remains unchanged.

Verification:

- Focused regression: `1 passed`.
- Ruff format: clean (`87 files already formatted` on final check).
- Ruff check: clean.
- Strict mypy: clean (`50 source files`).
- Xenon: clean (`--max-absolute B --max-modules B --max-average A`).
- Full suite: `2062 passed, 1 skipped`.
- pip-audit: `No known vulnerabilities found`.
- Real runtime surface: `.venv\\Scripts\\tassall.exe TDM --excel-results`
  completed successfully and generated
  `output/TDM_Results_20260819T100324_1.xlsx`. Read-back of its Trades sheet found
  68 numbered trades, all 68 start dates on day 1, and all 18 single-period
  trades with distinct start/end dates; the first row renders
  `1971-01-01 -> 1971-01-31`.
- Scoped `git diff --check` for all issue files: clean. A repository-wide check
  still reports pre-existing trailing whitespace in unrelated, user-modified
  config files; those files were not touched or staged.
