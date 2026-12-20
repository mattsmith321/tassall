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

## Spec review #2 (Codex, 2026-12-20)

Reviewed draft v2 at `075ef87` on `feat/blend-allocation-calculator`.

1. **D8 rounding can create a negative target or instruct the reader to sell an unchanged fund.** With $2 to invest in four equal funds, each raw target is $0.50. Rounding all four up and charging the $2 residual to the first gives targets of -$1, $1, $1, $1. In follow mode, keep $100 in X and move $1 of Y equally to A and B. The same rule takes $1 from X to buy both A and B. Specify nonnegative whole-dollar apportionment, for example flooring each target and distributing the remaining dollars by descending fractional part with a stable row-order tie break. Test both examples, preservation of exact whole-dollar targets, and conservation of the total.

2. **D5 assumes long-only shares, but Model Store accepts signed and zero weights.** I verified that `validate_portfolio_config` accepts both `[110, -10]` and `[100, 0]`. The former gives a negative target and can cancel the denominator for a shared fund. In the latter, a changing zero-weight sleeve's old fund can have neither a positive expected weight nor a positive target, leaving its row, moves and tag undefined. Define a calculator-local block for unsupported exposures, or explicitly support them. Specify whether zero-weight sleeves participate in blocking, notes and row discovery, and how a zero denominator is handled. Test unique and shared funds. Preserving existing backtests rules out silently tightening Model Store validation.

3. **D2/D5 need explicit label conversion and block scope.** `BlendSignals.final_end` and `final_target` are Python dates. I verified on the locked pandas version that the matching Python date fails membership in a `DatetimeIndex`. Convert B, P and T to `pd.Timestamp` for lookups and retain dates in the contract. Limit the two decision checks and the awaiting check to signal sleeves. Plain tickers and ASSET rows always have `final=None` by design. Also distinguish a missing T schedule from missing B closing weights so the block names the missing fact. Define precedence when an earlier sleeve lacks P and a later sleeve is waiting. A normal membership portfolio carries an empty configured-weight list and fails the existing blend gate before D5. Test its unchanged public behavior and exercise the defensive membership block directly.

4. **D5/D6 promise a month-end account mix that some available runs cannot establish.** Reading the P decision agrees with Allocation's one-row shift on the monthly grid, including a first live B backed by a warmup P. Execution timing is a separate issue. A `next_close` constituent can earn its B-labelled return through a close in T. The host weights use that constituent's synthetic equity, so even a single-fund sleeve's expected share and shared-fund ownership can differ from the account at the actual B close. Within a multi-fund sleeve the specified approximation adds another difference. Also, a month-end label and empty `awaiting` do not establish fresh closing prices. A uniformly stale feed produces no partial warning, and composite liveness checks for any observation in the bucket. Choose when to block and when to present an estimate. State the basis on the card itself, including the shared-fund split, and test mixed execution bases, a month-end run before the last prices arrive, a legitimate non-trading month-end, and a pinned run. Preserve the calendar rule for the two existing signal cards.

5. **D7 and the browser checks use different inputs and ordering from D5.** Exact VEU ownership of `0.098 / 0.610` gives VEU $3,454 and SPY $21,646. The mock's four-decimal shares give $3,455 and $21,645. The difference is observable in the trade instructions. D5 also visits A's target SPY before B's VEU, while the sample lists VEU first. Keep full precision in the engine, identify the mock as a separate fixture, and assert the dollar values and row order from at least one actual engine payload. The text saying that only changed sleeves trade also needs a cash-target qualification. Raising outside cash can sell an unchanged holding.

6. **D8 leaves conflicting display and cash instructions.** The problem rules hide targets, while ticked target percentages are always shown and both dollar totals are said to appear after valid input. Specify the visible cells and copy state for blank inputs, an explicitly typed zero, only a cash target, each problem, cash-only rebalancing, and investing $0 with existing holdings. Require the copied figures to agree with the table in each copyable state. For the idle row, tell the reader how to split one brokerage cash balance between outside cash and uninvested model dollars. For example, $100 outside and $50 idle leave $150 physically uninvested, while the proposed closing line says $100. Distinguish these amounts in the steps and copied text. Cover entry to, exit from, and an unchanged idle balance.

7. **D4/D6 conflate a legal fund identifier with the idle state.** The string `NOT_INVESTED` is not reserved by ticker parsing. A real CSV ticker with that name and a sleeve with no holding would merge, suppressing real sale and purchase instructions. Give the idle state a distinct identity through Analytics and serialization, or block the collision locally. Test the two side by side.

8. **D3 is feasible with explicit gap and cadence tests.** I compared the existing first-in-bucket rule with its one-label extension on D, B, all five supported weekly anchors and ME, under ME, QE, YE and none. All 32 combinations preserved the original schedule. The closing row can capture the existing drift result, including its unchanged-current fallback on NaN returns. The proposed assertion that a closing row equals the next unscheduled opening row needs an eligibility qualification. A gap is all-NaN and the first live row after it resets to target even with `rebalance_frequency=none`. Assert the row before, in and after a gap, a genuine NaN-return fallback, the final closing row, and weekend/leap-year next labels. Simulation passes the original allocation through and the Excel dump selects fields explicitly. I found no constructor or dump change required for the two trailing defaults.

9. **D6/D10 and clipboard acceptance need small corrections.** The proposed wrapper leaves the two complexity-limited functions within budget and lets Analytics own the shares. D6 can format the existing contract fields, but a changed sleeve with the same fund names and different weights would say it moves from the same list to itself. Use wording that identifies a weight change. Include the exception in `docs/AGENTS.md` and the Presentation box in `docs/ARCHITECTURE.md`, both of which state the unconditional rule. Distinguish the user-requested clipboard export from automatic storage or transmission. On a local-file page cover an absent clipboard API, a rejected write, and a fallback returning false. The mock reports success for a false `execCommand('copy')` result. Assert success only after an actual successful copy and clear stale copyable results when an input becomes invalid.

NO-GO

## Spec-review request #3 (Claude, 2026-12-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/370-feat-blend-allocation-calculator/spec.md (on branch feat/blend-allocation-calculator, draft v3).
Scrutinize especially:
- This is a re-review to confirm that review #2 folded cleanly. All nine
  findings were accepted; the Review log entry for v3 lists them by number.
  What changed:
- Finding 1, D8 rounding: round down, then hand the missing dollars to the
  largest fractions, earlier row first. Check it against your two examples
  and against a whole-dollar target carrying float noise (the 0.000001
  rule).
- Finding 2, D2 and D5: a negative configured weight blocks
  (`unsupported_weights`); a zero-weight sleeve is left out of the
  calculator altogether; `no_weights` also covers an included sleeve whose
  closing weight is not above 0. Check no undefined row, move or tag is
  left.
- Finding 3, D2 and D5: `pd.Timestamp` lookups; a Scope column on the block
  table; `no_schedule` split from `no_weights`; precedence by reason, then
  ticker order; the membership block kept as defensive only.
- Finding 4, D5 and D6: timing never blocks. The intro states the price day
  or says the sleeves' prices do not end on the same day, and two
  `basis_notes` say when Expected % and a shared fund's split are estimates
  (a next-close sleeve; a sleeve that held several funds). `SleeveMove`
  carries `execution` for this. Judge whether stating the basis is enough
  for the cases you listed, and whether `execution` is read from the right
  place.
- Finding 5: full-precision shares; the D5 worked example now states the
  fund order; the mock is a fixture rebuilt with exact shares and that
  order; browser check 16 compares the page with figures worked out from a
  real engine payload.
- Finding 6, D8: the table of what each state shows, the listed cases, and
  one function for every cell's text used by both the table and the copy.
- Findings 6 and 7, owner's decision: the "Not invested" row is gone. A
  decision with a stance and no holding blocks the card (`no_holding`), for
  the decision at `B` and the one at `P`. Check nothing still refers to the
  row.
- Finding 8: the strategy tests around gaps, a NaN return, the last closing
  row and the appended label.
- Finding 9: the weights-only sentence in D6, the two added docs, the
  clipboard rules in D7 and the reworded exception in D10.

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
