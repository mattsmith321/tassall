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

## Spec review #2 (Codex, 2026-09-07)

- Review #1's duplicate-slot blocker is resolved. The exact
  `(ticker, Fraction(slot_count, total_filled))` comparison key mirrors
  Allocation's existing `k / n_filled` contract: rank-only reordering and
  `("SPY", "SPY")` to `("SPY",)` remain one episode, while a genuine
  per-ticker weight change breaks it. Keeping the exact Fraction only in local
  segmentation state and storing float weights on the public contract is both
  deterministic and implementable. First-appearance ordering independently
  preserves a stable display order, and the specified duplicate-slot tests pin
  the important equivalences and aggregation.

- Review #1's `_HoldingEpisode` ambiguity is resolved. The locked three-tuple
  `(possession, holdings, dates)` leaves the date index at element 2, so the
  existing terminal coverage check remains valid while
  `_build_model_trades` only needs to unpack `holdings` into the parallel
  public tuples. Sparse leading/trailing slots, including
  `[None, "BOND", None]`, canonicalize correctly; zero filled slots remain a
  gap.

- Review #1's Next-cell clipping blocker is resolved by using worksheet rows
  instead of wrapped text. For a non-awaiting multi-selection with `n`
  holdings, the heading occupies `row + 1`, holdings occupy `row + 2` through
  `row + 1 + n`, and context begins at `row + 2 + n`, so the arithmetic is
  correct. During implementation, keep that dynamic path confined to the
  non-awaiting multi-asset branch: single-asset, empty-selection, and awaiting
  branches must retain the existing one-cell line and fixed `row + 3` context
  start. The tests' "unchanged" assertions should include those context
  coordinates, especially when an awaiting signal still carries multiple
  selected assets. This is an implementation caution, not a spec blocker.

- The width-14 trade-log Asset column remains sufficient for the checked-in
  TAA catalog, and only that cell needs the wrapped format and explicit height.
  The multi-asset formatter consumes contract-provided weights, so
  Presentation performs string formatting but no allocation computation.

- Review #1's test-scope blocker is resolved: `tests/test_contracts.py` is now
  named in both Tests and Files, with assertions for both parallel tuple
  contracts. The remaining production and test consumers found in the first
  review are covered by the analytics and presentation files already listed.
  The stale `MetricsResult.trades_report` comment is also explicitly in scope.

- No stale set-key or wrapped in-cell Next design remains. The references to
  in-cell newlines, wrap, and row height now apply to the trade-log Asset cell,
  while the Next selection is consistently described as separate worksheet
  rows. D6 also explicitly supersedes the August v1-gate and holding-key
  paragraphs without editing history. When updating the partial-data wording
  in `presentation.md`, retain the non-TAA exclusion: among TAA models the
  remaining out-of-gate case is weekly, while ASSET and PORTFOLIO still do not
  receive this report.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-07)

Repo access assumed. The spec at issues/299-mod-trades-multi-asset/spec.md
is the source of truth.
Sequencing: D1 contracts -> D3 analytics (segmentation via the exact
Fraction canonical key, kept local; _HoldingEpisode three-tuple with dates
at index 2) -> D2 gate -> D4 excel -> tests -> docs. Emphasis from review
#2's cautions: the dynamic multi-row Next block is confined to the
NON-AWAITING multi-asset branch - single-asset, empty-selection, and
awaiting branches (including awaiting with multiple selected assets) keep
the existing one-cell line and fixed row+3 context start, pinned by
coordinate assertions; only the trade-log asset cell gets the wrapped
format + explicit row height; presentation.md keeps the non-TAA exclusion
stated when narrowing the out-of-gate wording to weekly. N=1 acceptance is
cell-value parity vs main on a shared cache, Trades tab included.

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
- Work on the existing branch mod/trades-multi-asset (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-09-07)

Implemented the approved multi-asset Model Trades design on
`mod/trades-multi-asset`:

- Replaced the single `ModelTrade.asset` and
  `CurrentModelSignal.selected_asset` fields with parallel asset/weight tuples,
  including updated contract documentation and the monthly-TAA gate comment.
- Widened episode segmentation to every chosen-asset slot. A shared Analytics
  canonicalizer aggregates duplicate slots, uses exact `Fraction` weights for
  comparison, retains first-appearance order for display, treats sparse rows as
  valid, and breaks continuity on NaN possession or zero filled slots.
- Removed the asset-cardinality Trades gate while preserving the monthly TAA,
  indicator-data, nested-metrics, weekly, and activity-metric boundaries.
- Added PV-style multi-line trade-log cells with wrapped formatting and explicit
  row heights. Multi-asset non-awaiting Next selections use separate worksheet
  rows; single, empty, and awaiting selections retain the prior one-line layout
  and fixed context position.
- Updated analytics, presentation, and contract regressions for rank reshuffles,
  allocation swaps, cardinality changes, duplicate-slot aggregation,
  weight-preserving duplicate reshaping, sparse/gap rows, multi-selection score
  marking, the widened gate, N=1 rendering, N=2 rendering, and awaiting layout.
- Updated the Analytics and Presentation layer docs and appended the September
  decision/index entry, narratively superseding the earlier single-asset gate
  and key statements without editing them.

Verification:

- `python -m ruff format .` - clean after formatting (6 files reformatted).
- `python -m ruff check .` - passed.
- `python -m mypy src/` - passed, 47 source files.
- `python -m xenon --max-absolute B --max-modules B --max-average A src/` -
  passed.
- Focused pytest - 510 passed.
- `python -m pytest tests/` - 2498 passed, 1 skipped.
- `python -m pip_audit -r requirements.txt --desc` - no known vulnerabilities.
- Real N=1 CLI run:
  `tassall TDM --set end_date=2026-08-31 --excel-results`. Compared against a
  detached `main` run using the same cache and inputs: sheet sets matched and
  all workbook cell values matched (0 differences). The temporary detached
  worktree was removed afterward.
- Real N=2 CLI run: `tassall TDM --set num_assets=2 --excel-results`. The Trades
  sheet was present (`tbl_trades` `A4:I18`), with seven multi-asset trade cells
  rendered as wrapped 50/50 lines at height 30 and the terminal offensive Next
  selection rendered as its heading plus two item rows.

No push, PR, merge, or `main` branch change was made. Runtime workbooks remain
under the gitignored `output/` directory.

## Verification record (Claude, 2026-09-07)

Independent verification at /review-implementation, all clean:
- Full suite 2498 green (1 skip) at implementation and again after the
  code-review fixes; ruff format/check, mypy src/, xenon (max-absolute
  B), pip-audit all green at both states.
- Real CLI runs (end_date pinned 2026-08-31): N=1 and
  --set num_assets=2. N=2 workbook: Trades sheet present with 7
  multi-asset cells itemized ("50.00% VEU\n50.00% SPY") at explicit
  height 30, single-asset cells bare ("BND"), Next block = heading + two
  item rows; two same-composition offensive episodes correctly split by
  an intervening defensive month.
- N=1 parity: main-source run (PYTHONPATH to a main worktree's src,
  shared cache) compared cell-by-cell -> zero cell-value diffs on every
  sheet, Trades tab included.
- Source faithful to spec GO v3 on every seam: _canonicalize_holdings
  keeps the exact Fraction key as local segmentation state with
  first-appearance display order; _HoldingEpisode dates stay at index 2
  (terminal open/partial logic verbatim); gate drops only the
  max_asset_slots clause; awaiting branch precedes the multi-row Next
  path. Docs incl. the decision-log entry landed, explicitly superseding
  both the 2026-08 v1-gate paragraphs and the #301 entry's gate
  sentence.

Matt-run /code-review 2026-09-07: zero correctness bugs, two
low-severity findings, both applied as cad269a: (1) the multi-asset
Next block regains the one-blank-row separator before context tables
(row+3+n; pinned test coordinates updated), (2) cross-reference
comments tie _canonicalize_holdings' k/n rule to Allocation's
_build_weights at both sites. Suite re-run green after both.

Remaining owner acceptance: real-Excel check of the N>1 Trades tab
(wrapped cells, row heights, Next-block spacing).
