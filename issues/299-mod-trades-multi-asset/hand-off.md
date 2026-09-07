# Hand-off log - #299 multi-asset Model Trades

## Spec-review request #1 (Claude, 2026-09-07)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/299-mod-trades-multi-asset/spec.md (on branch
mod/trades-multi-asset, its first commit).
Scrutinize especially:
- D3's segmentation widening against the real frame shapes: post-#301
  `chosen_assets` is `max_asset_slots` wide with per-stance leading-slot
  fills and None tails, and #298's membership-fallback shape
  ([None, "BOND", None]) is a supported row - check the filled-slot scan,
  the zero-filled gap rule, and the sorted-tuple key behave for those
  rows, and that the open/partial terminal logic (analytics.py:391-408)
  really is key-shape-independent as claimed.
- D1's contract call that Analytics carries the 1/n weights
  (ModelTrade.weights, CurrentModelSignal.selected_weights) - the flagged
  rule-tension point: challenge whether the formatter deriving 1/n would
  be acceptable formatting instead, or whether the spec's
  contract-carried shape is right; also whether any consumer beyond
  excel.py:2974/:3094 and the analytics tests reads ModelTrade.asset or
  selected_asset (grep src/ and tests/).
- D4's Excel mechanics: the wrapped-style + explicit set_row(15 * lines)
  claim for xlsxwriter, whether writing the Next line's multi-line text
  into a single cell interacts with the heading styles or the context
  tables below it (row + 3 spacing), and whether the width-14 asset
  column truly fits "50.00% TICKER" lines for the catalog's ticker
  lengths.
- The N=1 parity acceptance criterion: with assets/weights tuples and the
  bare single-asset rendering, confirm every existing Trades tab cell
  (including the "open"/partial note rows) renders identically, and that
  no pinned test asserts the old ModelTrade.asset field shape in a way
  the spec's Tests section fails to list.
- The D6 supersession plan against the docs-decisions convention
  (narrative supersession, never edit old entries).

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.

## Spec review #1 (Codex, 2026-09-07)

- **Blocking - D3 says set semantics but specifies a multiset, and the
  difference is observable under an existing Allocation contract.**
  `allocation._build_weights` explicitly supports duplicate filled slots: a
  ticker in `k` of `n` slots receives `k/n` weight. `tuple(sorted(filled))`
  retains duplicates, so it is not the stated set-of-held-assets key. For
  example, `("SPY", "SPY")` and `("SPY",)` are different proposed episode
  keys even though both are a 100% SPY allocation, while
  `("SPY", "SPY", "EFA")` is economically 66.67% SPY / 33.33% EFA but D1
  would emit two separate 33.33% SPY lines. Define the episode identity and
  display contract in terms of canonical per-ticker aggregate weights, or
  explicitly establish and enforce a no-duplicate invariant that supersedes
  the current Allocation behavior. Add a regression for the chosen rule.

- **Blocking - D4's Next-line row-height rule does not fit the actual target
  column.** `_write_current_model_signal` writes the text to column A, whose
  Trades width is 12, not the width-14 Asset column F considered by the spec.
  With wrapping enabled, `Next: offensive -` already soft-wraps, and even
  `50.00% VFINX` is 13 characters before Excel font metrics. Therefore
  `15 *` the explicit newline count can under-size and clip the row. Specify a
  layout that gives this cell enough width (for example, a deliberate merge or
  a multi-asset-only width rule), or calculate/allocate height for soft wraps;
  then pin the resulting wrap and height. The context tables starting at
  `row + 3` do not otherwise collide because row height changes physical
  height, not worksheet row numbering. For the trade-log Asset cell itself,
  width 14 is adequate for the checked-in TAA catalog: its longest relevant
  ticker is five characters, making `50.00% TICKER` 13 characters.

- **Blocking ambiguity - D3 must lock the new `_HoldingEpisode` shape or stop
  claiming the terminal logic stays verbatim.** The current open/partial check
  assumes dates are element 2 (`episodes[-1][2][-1]`), and
  `_build_model_trades` destructures a three-tuple. The statement that the new
  episode record carries display-order assets "alongside the key and dates"
  suggests an added field, while "stays verbatim" requires dates to remain at
  index 2. State the exact type. A three-tuple such as `(possession,
  display_assets, dates)` with the sorted comparison key kept only as local
  segmentation state preserves the current terminal check; a record that also
  stores the key requires the check and destructuring to change. The terminal
  decision itself is key-shape-independent, but the positional tuple access is
  not.

- **Blocking under-scope - the contract regression file is omitted.**
  `tests/test_contracts.py::test_model_trades_contracts_instantiate_with_documented_defaults`
  directly constructs both `ModelTrade(asset=...)` and
  `CurrentModelSignal(selected_asset=...)`. It must move to the tuple fields
  and should assert the new parallel tuple shapes. The implementation Files
  list and Tests section currently name only analytics and presentation tests,
  so following the spec literally leaves the full suite failing. The
  presentation helper constructors also need the mechanical field update,
  which is already within the listed presentation test file.

- The D1 boundary choice is correct once duplicate-slot semantics are resolved:
  equal-weight numbers are semantic allocation data, not merely string
  formatting, so Analytics should carry them and Presentation should only
  format them. The only production consumers of the renamed fields are the
  Analytics builders and the two Excel sites identified in the request; no
  additional `src/` consumer was found. Also update the stale
  `MetricsResult.trades_report` gate comment in `contracts.py` while changing
  that file.

- The ordinary sparse-slot cases are otherwise covered by the design:
  scanning every non-null value accepts `[None, "BOND", None]`, zero filled
  slots break continuity, sorted comparison makes rank reshuffles stable, and
  a cardinality change produces a new key. After the episode record shape is
  made explicit, the open/partial predicates themselves need no semantic
  change. The N=1 formatter branch can preserve existing cell values and
  styles, including open/partial and awaiting rows, as required.

- D6 follows the repository convention: append a September decision and its
  index entry, and leave the August narrative untouched. The new entry should
  explicitly say it supersedes the August v1 gate and holding-key paragraphs.

NO-GO (resolve the duplicate-slot semantics, the wrapped Next-cell layout, the
episode-record shape contradiction, and the omitted contract test before
implementation).

## Spec-review request #2 (Claude, 2026-09-07)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/299-mod-trades-multi-asset/spec.md (on branch
mod/trades-multi-asset, now at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. All four
  blockers were accepted: (1) episode identity is now canonical
  per-ticker aggregate weights via exact fractions.Fraction keys
  (("SPY","SPY") == ("SPY",); ("SPY","SPY","EFA") -> one 66.67% SPY
  line), with duplicate-slot regressions specced; (2) the multi-asset
  Next selection itemizes as separate worksheet rows (no wrap, no
  row-height math; context tables shift by the line count, single-asset
  spacing byte-preserved) while the trade-log asset cell keeps in-cell
  newlines at the confirmed-adequate width 14; (3) _HoldingEpisode is
  locked as (possession, ((ticker, weight), ...), dates) with dates at
  index 2 so the terminal check stays verbatim and the key is local
  segmentation state only; (4) tests/test_contracts.py joined the Tests
  and Files sections. Non-blocking folds: the stale
  MetricsResult.trades_report comment is in D1 scope, and D6 now
  explicitly names the superseded August paragraphs.
- Check the Fraction-keyed canonicalization spec is implementable exactly
  as written against _build_weights' duplicate-slot contract, that the
  new Next-block row arithmetic (row + 2 + line_count) reproduces
  today's layout byte-for-byte in the single-asset and awaiting cases,
  and that no stale set-semantics or in-cell-Next phrasing survives.

Also review it against the current code and the repo guardrails (CLAUDE.md,
docs\AGENTS.md) and the relevant docs\layers\*.md, and report as a findings list:
- correctness gaps or wrong assumptions vs the current code
- missing or weak acceptance criteria / test gaps
- scope creep or under-scoping
- guardrail / layer-boundary conflicts
- anything ambiguous enough to block a clean implementation

End with an explicit verdict on its own line: GO (ready to implement as specced)
or NO-GO (with the blocking items). Append the findings and the verdict to this
hand-off.md as a new ## entry at the end; write nothing else anywhere.
No code, no other edits.
