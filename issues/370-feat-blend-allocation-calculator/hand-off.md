# Hand-off log: #370 allocation calculator on a blend's Signals tab

## Spec-review request #1 (Claude, 2026-12-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/370-feat-blend-allocation-calculator/spec.md (on branch feat/blend-allocation-calculator, its first commit).
Scrutinize especially:
- D5 ownership. The spec splits a shared fund's month-end balance between
  sleeves using the blend's start-of-month weights row at `B` times each
  sleeve's recorded holding weight. Check the claim that this equals the
  month-end split when the sleeves earn the same return on the fund, and
  look for cases where it is materially wrong (different `trade_execution`
  bases, a rebalance at `B`, a composite re-entry reset, a sleeve whose own
  holdings drift within the month).
- D2 held holdings. The spec says a sleeve's holdings during `B` are its
  decision at label `P` = `B` minus one period, read by label from
  `decision_data.final_assets`. Check this against how the sleeve actually
  held (Allocation's shift, `next_close` execution, the first live month,
  frames that end at different months) and against the #357 by-label rule.
- D3 schedule. Check that building `rebal_dates` from the extended index
  leaves every existing weight row identical, that `index[-1] + offset` is
  the right next label for every supported `trading_frequency`, and that a
  new defaulted field on `AllocationSeries` breaks nothing that constructs,
  copies, compares or dumps that dataclass (Simulation, Excel dump, tests).
- D5 blocks. Check the list is complete and ordered sensibly: can
  `BlendSignals` exist in a state the table does not cover (membership
  tickers, a zero-weight sleeve, a sleeve one month behind, a pinned run, an
  open run on a month-end before prices arrive)?
- D5 moves. Check the unchanged-sleeve rule and the pool-and-re-split rule
  give shares that sum to 1 for every fund, including the pseudo-fund
  `FUND_NOT_INVESTED` and a fund held only in one of the two months.
- D8 and D10. The page now does arithmetic on typed figures. Check the
  exception is narrow and exactly stated, that nothing model-dependent is
  left to the page, and that the D8 rules (rounding, the cash target, the
  problem lines, `invest` of 0) are complete and unambiguous enough to
  implement with no JavaScript test runner.
- D6 text. Check each sentence can be composed from the contract fields
  alone, with no arithmetic in `web.py`.
- Complexity budget: `compute` is at 9 and `_build_blend_signals` at 10; the
  spec routes the new work through a wrapper and new helpers.
- Clipboard: `navigator.clipboard` on a page opened from a file, and the
  fallback.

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

## Spec-review request #2 (Claude, 2026-12-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/370-feat-blend-allocation-calculator/spec.md (on branch feat/blend-allocation-calculator, draft v2).
Scrutinize especially:
- This request replaces request #1, which was written before two additions
  (the Expected % column and the list of steps) and was not reviewed. Review
  the spec as it now stands.
- D3 closing weights. `closing_weights[t]` is meant to be the drift result
  `_portfolio_weight_rows` already computes and a rebalance overwrites. Check
  it can be returned without changing any weight row, what it holds on NaN
  returns, on a composite gap and on the row after a gap, and that the last
  row (the month just finished on a month-end run) is present.
- D3 schedule. Check that building `rebal_dates` from the extended index
  leaves every existing weight row identical, that `index[-1] + offset` is
  the right next label for every supported `trading_frequency`, and that two
  new defaulted fields on `AllocationSeries` break nothing that constructs,
  copies, compares or dumps that dataclass (Simulation, Excel dump, tests).
- D5 expected weights and ownership. Both come from the closing weights row
  at `B` times each sleeve's recorded holding weight. Check that this is the
  blend's fund mix at the close of `B`, and judge the stated limit: a sleeve
  holding several funds is counted at its recorded weights, with no drift
  inside the month.
- D2 held holdings. The spec says a sleeve's holdings during `B` are its
  decision at label `P` = `B` minus one period, read by label from
  `decision_data.final_assets`. Check this against how the sleeve actually
  held (Allocation's shift, `next_close` execution, the first live month,
  frames that end at different months) and against the #357 by-label rule.
- D5 blocks. Check the list is complete and ordered sensibly: can
  `BlendSignals` exist in a state the table does not cover (membership
  tickers, a zero-weight sleeve, a sleeve one month behind, a pinned run, an
  open run on a month-end before prices arrive)?
- D5 moves. Check the unchanged-sleeve rule and the pool-and-re-split rule
  give shares that sum to 1 for every fund, including the pseudo-fund
  `FUND_NOT_INVESTED` and a fund held only in one of the two months.
- D8 and D10. The page does arithmetic on typed figures and words the steps
  from them. Check the exception is narrow and exactly stated, that nothing
  model-dependent is left to the page, and that the D8 rules (rounding, the
  cash target, the problem lines, `invest` of 0, the steps and the idle row)
  are complete and unambiguous enough to implement with no JavaScript test
  runner.
- D6 text. Check each sentence can be composed from the contract fields
  alone, with no arithmetic in `web.py`.
- Complexity budget: `compute` is at 9 and `_build_blend_signals` at 10; the
  spec routes the new work through a wrapper and new helpers.
- Clipboard: `navigator.clipboard` on a page opened from a file, and the
  fallback.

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
