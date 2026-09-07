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
