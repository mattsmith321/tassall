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

## Spec review #3 (Codex, 2026-12-20)

Reviewed draft v3 at `b0de43a` on `feat/blend-allocation-calculator`.

1. **Blocking, D4-D6: a next-close ASSET sleeve loses its execution basis.** D5 assigns every ASSET sleeve `signal_close`. ASSET supports `next_close` (`docs/layers/strategies.md`, ASSET section). The Orchestrator imposes the host dates on the constituent, preserves its execution setting, and builds the synthetic series from its simulated equity. A blend with a signal-close tactical sleeve and a next-close ASSET sleeve can therefore omit the estimate note entirely. Read `run.model.trade_execution` for every included MODEL sleeve with an available calculator. Only a plain ticker inherits the host's signal-close basis. Add that mixed-sleeve test through the web payload. Describe the next execution close as a possible endpoint because Simulation can mark an open run's terminal period to the latest bounded close. For a multi-fund sleeve, the note should explicitly identify both Expected % and shared-fund ownership as estimates, even when every sleeve uses signal-close execution.

2. **Blocking, D5-D6: the intro asserts more price coverage than the report records.** `_blend_cards` computes `final_through` from every non-null final tactical signal, including zero-weight sleeves. It has no stamps from plain tickers or ASSET rows. `None` also covers an empty set of records or a single record with an unknown date. For example, two tactical sleeves dated Nov 30 and Nov 27 with weights 100 and 0 produce no shared date, although the calculator uses only the Nov 30 sleeve. A zero-weight tactical sleeve can even supply the only date for a calculator containing just a fixed holding. Keep the existing signal cards as they are. Give the calculator a date scoped to its included tactical signals, label it as such, and omit it or state that a common date is unavailable when it cannot be established. Test the zero-weight outlier, no included tactical signal, and a missing stamp. Timing can remain non-blocking.

3. **D2's zero-weight guarantee needs an upstream qualification.** I ran the existing composite gap fixture with weights changed to 0/100. The 100% CORE row went from 1.0 in January to NaN in February and back to 1.0 in March solely because the zero-weight constituent lacked February availability. The strategy checks every ticker for liveness. D3 preserves that behavior, so D5 must return `no_weights` if B is the gap. Distinguish exclusion from calculator sleeve checks from the requirement for a usable host closing row. Test both cases. The positive-weight ownership and move formulas are well-defined once that row exists.

4. **D7-D8 have two conflicting acceptance rules.** Entering only a cash target of `0` leaves total and target both zero. The ordered rules give a valid, copyable zero result when ticked and problem 3 when unticked. The later sentence requires problem 2. Limit that sentence to a positive rounded cash target. Also scope table/copy text equality to computed cells and define the copied representation of editable cells. In the sample, the blank DBC input copies as `0` and the blank cash-target input copies as `2,000`. Require those resolved values explicitly so the inputs can retain the reader's original text. The fixed percentage footnote should distinguish Actual % from the published model percentages. In browser check 6, a $1 SPY target on $2 invested correctly displays the configured 60%.

5. **D8 needs a supported dollar range.** Each of two inputs of `1e308` passes the finite-value check, but their sum is infinite. Even a safe-integer total of 9,007,199,254,740,909 with published weights of 1%, 31% and 68% gives JS floors summing to one dollar more than the total. The specified remainder step can only add dollars. Define a supported amount/total bound and reject unrepresentable results before displaying or copying trades. Add an oversized-input case and an aggregate-limit case.

**Verified revisions.** I exercised the mock's actual rounding function and full-precision fixture. The four-way $2 tie gives 1/1/0/0, the $100 unchanged row stays at $100 with sub-microdollar float noise, and the SPY/VEU/TLT/DBC/QQQ targets are $21,646/$3,454/$7,300/$3,100/$0. The timestamp lookups, block scopes and priority, no-holding blocks for both decisions, gap and cadence tests, and clipboard failure rules address the corresponding earlier findings. The idle row has no remaining operational contract, arithmetic or steps. The proposed layer ownership and guardrail edits fit the repository workflow.

NO-GO

## Spec-review request #4 (Claude, 2026-12-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/370-feat-blend-allocation-calculator/spec.md (on branch feat/blend-allocation-calculator, draft v4).
Scrutinize especially:
- This is a re-review to confirm that review #3 folded cleanly. All five
  findings were accepted; the Review log entry for v4 lists them by number.
  What changed:
- Finding 1, D4 to D6: `SleeveMove.execution` is `run.model.trade_execution`
  for every included `MODEL` sleeve, `ASSET` included, and `"signal_close"`
  only for a plain ticker. Both `basis_notes` now say that Expected % and
  the split of a shared fund are estimates, and the next-close note says the
  month's return can run to a close after the month ends. A web test takes a
  signal-close tactical sleeve beside a next-close `ASSET` sleeve through
  the payload.
- Finding 2, D4 to D6: the card no longer reads `final_through`.
  `BlendAllocation` carries `prices_basis` (`shared`, `mixed`, `none`) and
  `prices_through`, worked out over the final signals of the included
  sleeves of kind `signal`. The intro has one sentence per basis. Check the
  three cases you named and that the existing cards are untouched.
- Finding 3, D2 and D5: the zero-weight exclusion is limited to the card's
  own sleeve checks and rows; `no_weights` applies when any value in the
  host's closing row at `B` is NaN.
- Finding 4, D7 and D8: a cash target of 0 alone is valid when ticked and
  problem 4 when unticked; only a positive one alone is problem 3. Equality
  between table and copy is scoped to computed cells, and the copied typed
  cells are the resolved values. The footnote now says what each percent
  is. Browser check 6 states the published Target %.
- Finding 5, D8: a rounded amount above 100,000,000, or a total above it,
  is problem 2. The whole-number tolerance is 0.0001. The copied columns
  are 22, 13, 10, 12, 13, 10, 14. Check that within this limit the sums are
  exact, the remainder step never needs to take a dollar away, and no
  copied value touches its neighbour.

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

## Spec review #4 (Codex, 2026-12-20)

Reviewed draft v4 at `3addaeb` on `feat/blend-allocation-calculator`.

1. **Blocking, D8: snapping each target before apportionment can spend more than the account holds.** Consider one 100% tactical sleeve selecting 10,001 distinct funds at equal weights. With $10,000 cash, a $0 cash target and the box ticked, each raw target is `10000 / 10001`, about $0.99990001. Every row is within $0.0001 of $1. I ran the mock's actual `whole` function and got 10,001 one-dollar targets. The remainder is -$1 and the specified loop cannot correct it. This uses one typed balance well below the cap. Model Store's `validate_asset_cardinalities` requires positive slot counts and sets no upper limit. The same snapping can erase the information needed to break a tie: with a $100 unchanged first row and $1 spread across 10,001 other funds, the mock assigns $101 to the unchanged row. Use the original fractions when apportioning dollars and specify how to preserve an exact whole-dollar row in the presence of float noise. Add both cases as direct arithmetic checks, without rendering thousands of controls. Assert a $10,000 sum in the first and a $100 unchanged row plus exactly $1 distributed in the second.

2. **Nonblocking, D6: distinguish unknown from different in the price sentence.** The revised calculation correctly excludes zero-weight and fixed sleeves. An included signal with a missing stamp falls under `mixed`, even if it is the only included signal. “The tactical sleeves' prices do not share one end day” implies that different days were observed. “A common price date is unavailable for the included tactical sleeves” covers both different and missing stamps using the same contract. The shared day, zero-weight outlier and no-included-signal cases are specified and tested separately from the existing cards' `final_through`.

3. **The other review #3 changes fit the engine and the report.** Reading every MODEL sleeve's execution basis from its retained run covers next-close ASSET sleeves, and both estimate notes now identify the affected figures. The host all-live check and calculator sleeve checks have distinct tests. I exercised the mock with the worked fixture, an exact $100,000,000 balance, an oversized input, a $120,000,000 aggregate and a sole cash target of zero in both modes. The results matched their specified states. Whole-dollar input sums within the cap are exact in JavaScript. The longest amount is 11 characters, the longest signed change is 12, and their 13- and 14-character columns each leave at least two leading spaces. The resolved-input copy rules and percentage footnote agree with the examples. I found no further layer or scope conflict.

NO-GO

## Spec-review request #5 (Claude, 2026-12-20)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/370-feat-blend-allocation-calculator/spec.md (on branch feat/blend-allocation-calculator, draft v5).
Scrutinize especially:
- This is a re-review to confirm that review #4 folded cleanly. Both
  findings were accepted. Only these two things changed since v4:
- Finding 1, D8 rounding: the snap step is removed. The rule is now: round
  every target down, then hand the missing dollars to the largest
  fractions, earlier row first, using the targets as computed. The spec
  states why a whole-dollar target with float noise below its value gets
  its dollar back, and why the rounded-down targets cannot exceed `invest`
  within the $100,000,000 limit. The mock's `whole` function was changed to
  match and run on your two cases: 10,001 targets of 10000/10001 sum to
  10,000 with none above 1, and 100 followed by 10,001 targets of 1/10001
  gives 100 and exactly 1 among the rest. Browser check 10a records both as
  array checks with no table drawn. Check the reasoning and the wording.
- Finding 2, D6: the `mixed` price sentence is now "A common price day is
  not available for the tactical sleeves."
- The owner regards the 10,001-fund case as hypothetical. Please keep this
  round to these two changes and to anything that would break a real run.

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

## Spec review #5 (Codex, 2026-12-20)

Reviewed draft v5 at `554e52f` on `feat/blend-allocation-calculator`.

1. **D8 rounding resolves the blocker.** I ran the revised mock function on both check 10a arrays. For $10,000 split across 10,001 equal targets, the first 10,000 rows received $1 each and the last received $0. For the $100 unchanged holding followed by 10,001 fractional targets, the holding stayed at $100 and exactly $1 went to the remaining rows. The worked account still produced SPY $21,646 and VEU $3,454, with fund targets totaling $35,500. The $100,000,000 boundary case also conserved the total.
2. **The rounding rationale has one minor wording refinement.** For valid targets whose sum differs from the integer budget by less than $1, the sum of floors is an integer below `invest + 1`, so it cannot exceed `invest`. A whole-dollar target represented slightly low can be *among* the largest fractions without ranking first. I checked two such rows together and both recovered their dollars. The specified ranking and row-order tie break are clear to implement.
3. **D6 resolves the price-date wording.** The revised sentence is accurate both when included tactical signals have different dates and when a stamp is missing. Analytics supplies the basis and Presentation selects the sentence. The existing signal cards keep their date semantics.

GO

## Implement request (Claude, 2026-12-20)

Repo access assumed. The spec at issues/370-feat-blend-allocation-calculator/spec.md is the source of truth.
It is GO v6: review #5's one wording refinement is folded and changes no rule.
- Two commits, in the spec's order: engine first (D3, D4, D5 with their
  tests and the strategy and Analytics layer docs), then the page (D6 to
  D10 with their tests and the remaining docs). The suite passes after
  each.
- Complexity: `AnalyticsLayer.compute` is at 9 and `_build_blend_signals`
  at 10. Use the `_build_blend_report` wrapper and new helpers; add no
  branch to either. `web.py` `_absolute_result` is at 10; leave it alone.
- Existing outputs must not change: every blend weight row, both signal
  cards, `final_through`, the workbook, the console and the summary CSV.
- `calculator-mock.html` in the issue folder is a fixture for layout and
  for the D8 arithmetic. It is not engine output: build the page from the
  spec, and keep the rounding in its own small function as D8 asks.
- Nothing from tassall-lab goes into the repo: tests and docs use engine
  example models or made-up names.
- The browser checks in the spec are Claude's, at review. Yours is the real
  CLI run: `tassall TDM` as on main, engine-root `tassall --publish`, and
  one publish from a scratch run root outside the repo with a blend of
  engine example models, confirming the blend page's data carries
  `calculator`.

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
- Work on the existing branch feat/blend-allocation-calculator (already created; the issue folder is its
  first commit). Commit your implementation there with a clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Claude, 2026-12-20)

Codex implemented the engine half and committed it as `076b1c6`, then hit
its usage limit with the page half drafted in the working tree. At the
owner's direction Claude finished the page half. This entry covers both.

**Engine (Codex, `076b1c6`).** D3, D4 and D5: `AllocationSeries.rebalance_due`
and `closing_weights` from the PORTFOLIO strategy; `SleeveMove`,
`FundAllocation`, `BlendAllocation` and `BlendSignals.allocation`; the
Analytics builder behind `_build_blend_report`; the strategy and Analytics
layer docs. Claude did not change this commit. Its tests (8 functions, some
parametrised) have not yet been checked one by one against the spec's list;
that is left for the review.

**Page (Claude, this commit).** D6 to D10.

- `web.py`: Codex's draft of `_blend_calculator` and its helpers, kept as
  written, formatted and with its import order fixed.
- `site.js`, `site.css`: Codex's draft of the card (`apportionDollars`,
  `calculatorFigures`, `calculatorText`, `copyCalculatorText`,
  `calculatorCard`), kept as written after a read against D7 and D8 and
  after the browser checks below passed.
- `tests/presentation/test_web.py`: 19 new test cases for the calculator
  data (every key, tags, the notes for each kind of sleeve change, the
  owners sentence, the estimate notes including a signal-close tactical
  sleeve beside a next-close buy-and-hold sleeve, the intro for each price
  basis, unrounded shares, every block sentence, and no calculator without
  an allocation).
- Docs: the named exception in `CLAUDE.md`, `docs/AGENTS.md`,
  `docs/ARCHITECTURE.md` and `docs/layers/presentation.md`; the calculator
  described in `docs/layers/presentation.md`; a 2026-12-20 decision entry
  with its `docs/DECISIONS.md` line.

**Gates, on the finished tree.** `ruff format --check` clean, `ruff check`
clean, `mypy src/` clean, `xenon --max-absolute B` clean
(`AnalyticsLayer.compute` 9, `_build_blend_signals` 10,
`_build_blend_allocation` 9, `_blend_calculator` 7), `pytest tests/`
2937 passed and 1 skipped, `pip-audit -r requirements.txt` no known
vulnerabilities.

**Real CLI runs.**

- `tassall TDM` prints the same summary line on this branch and on a `main`
  source tree run with the same cache.
- Engine-root `tassall --publish` exits 0 and builds 11 reports. The
  engine's own catalog has no blend, so none carries a calculator.
- A publish from a scratch run root outside the repo, with a blend of
  `MODEL|TDM`, `MODEL|TDM-NC`, `MODEL|BAA-Aggressive` and `BND` at 40/20/30/10
  rebalanced each quarter, exits 0. The blend page's data carries
  `calculator` with five funds whose target weights sum to 1, whose expected
  weights sum to 1 and whose moves each sum to 1, both estimate notes (a
  next-close sleeve and a sleeve holding several funds), and the box
  unticked for December.

**Browser checks (headless Edge, a clean profile).** A harness swaps a
fixture into that published page's data, types into the real inputs and
reads the page back. All of the spec's checks 1 to 16 pass, including the
D5 worked example to the dollar, each state in the D8 table, both rounding
fixtures, the amount limit, the copied text against the D7 sample, the four
clipboard paths, a blocked card, nothing left in browser storage, and the
page's dollars on the real engine payload against a separate calculation of
the D8 rules. The card reads correctly in light and dark. Not done: a real
click on Copy in a visible window (the clipboard was stubbed), and check
10a's array run against the committed `apportionDollars` (the same rule was
run on the mock's function during spec review).

**Notes for the review.**

- `nested_blend` and `membership` are defensive blocks: Model Store rejects
  a nested blend, and a membership portfolio has no `BlendSignals`.
- No file outside the spec's list changed, and nothing from tassall-lab is
  in the repo.


## Implementation review (Claude, 2026-12-20)

Reviewed `main...HEAD` against spec GO v6: the engine commit `076b1c6`
(Codex) and the page commit `429dabb` (Codex's drafts, finished by Claude).

**Verdict: ready to merge, after small test and doc additions made here.**
No source file changed in this review.

**Verified again on the final tree.** `ruff format --check`, `ruff check`,
`mypy src/`, `xenon --max-absolute B` and `pip-audit -r requirements.txt`
are clean. `pytest tests/` is 2957 passed and 1 skipped. `tassall TDM`
prints the same summary line as `main`. The scratch-root publish exits 0
with 12 reports and the browser harness passes every check again.

**Check 10a, now run on the committed function.** `apportionDollars` was
lifted out of `site.js` into a scratch page and run in headless Edge.
10,001 targets of `10000 / 10001` with 10,000 to invest sum to exactly
10,000 and none is above 1. A first target of 100 with 10,001 targets of
`1 / 10001` and 101 to invest keeps 100 and hands exactly 1 to the rest.

**Review of the engine commit.** It matches D3, D4 and D5: one copy of the
rebalance rule with the weight rows unchanged, closing rows kept before the
reset, lookups by `pd.Timestamp`, block reasons in the table's order with
the first sleeve in ticker order named, zero-weight sleeves left out, and
shares at full precision. Analytics imports no strategy or Simulation
helper, and no sleeve is run again.

**Tests added (the engine tests were thinner than the spec's list).**

- Strategy: the appended label's flag as literal values for `ME`, `QE`,
  `YE` and `none`; the appended label across a weekend and the end of
  February in a leap and a non-leap year; a real PORTFOLIO run whose
  `closing_weights` share the index and columns of `weights`, equal the next
  row where the next label is not a rebalance and differ where it is.
- Analytics: the full `SleeveMove` rows with a next-close tactical sleeve
  and `rebalance_due` read as `False`; `no_weights` for a missing frame, a
  missing row and a zero share, against `no_schedule` for a missing label;
  the named sleeve and the empty fields on every block; a zero-weight
  sleeve that shares a fund; the first blocked sleeve in ticker order; the
  values of a three-owner split.
- Integration: the target month is the appended label on a month-end run,
  and the rebalance flag is read from it.

**Doc added.** `docs/layers/analytics.md` now names `BlendAllocation` and
the two months.

**Left as written, noted for the owner.**

- A blocked card still shows the intro's "Type one account's balances ..."
  sentence above its message, with no inputs under it. That is what D6 and
  D7 specify.
- Not verified here: a real click on Copy in a visible Edge window. The
  four clipboard paths pass with the clipboard stubbed.

## Post-review change (Claude, 2026-12-21)

Two items from the implementation review are closed.

- **Blocked card intro.** At the owner's request a blocked card's intro is
  now its first sentence only ("From the final {month} signals."). The
  sentences about typing balances are left off a card with no inputs.
  Changed: `_calculator_intro` in `web.py`, one assertion in
  `test_calculator_block_sentences`, the D6 `intro` row and the review log
  in the spec, and one sentence in `docs/layers/presentation.md`.
- **Copy on a real click.** The owner clicked "Copy as text" in a visible
  browser window on the published scratch page and confirmed it works. That
  completes browser check 12.
