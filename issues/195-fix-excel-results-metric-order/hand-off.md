# Hand-off log - #195 fix: --excel-results Performance Summary metric order

Append-only, newest entry last. One `##` heading per entry.

## Spec-review request #1 (Claude, 2026-08-18)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/195-fix-excel-results-metric-order/spec.md (on branch
fix/excel-results-metric-order, its first commit).
Scrutinize especially:
- That the fix location is right: confirm `_SUMMARY_COLS` (not the
  `build_summary_row` dict) is what actually drives the rendered column order in
  the `--excel-results` Performance Summary, and that the `build_summary_row`
  values are looked up by name downstream (so its key order is truly cosmetic).
- That the canonical target order in the spec faithfully mirrors `_SUMMARY_HEADER`
  in src/tassall/orchestrator.py after dropping the batch-only `Data Source`
  column - i.e. CAGR, Max Drawdown, Sortino, UPI, Std Dev, Best Year, Worst Year,
  Sharpe, Market Correlation, Ulcer Index.
- That the three classification frozensets (`_SUMMARY_PCT_COLS`,
  `_SUMMARY_CURR_COLS`, `_SUMMARY_RATIO_COLS`) are genuinely order-independent and
  still cover every metric column after the reorder - no metric left unformatted.
- That nothing else in excel.py depends on the current `_SUMMARY_COLS` ordering
  by index/position (table ranges, `_add_table`, conditional formatting, copy-
  paste column slices) in a way the reorder would silently break.
- Whether the added order-pinning test is the right regression guard and no
  existing test encodes the OLD order in a way that should be updated too.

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

## Spec review #1 (Codex, 2026-08-18)

- Blocking: the spec's claim that nothing else in `excel.py` depends on the
  current `_SUMMARY_COLS` positions misses `_set_hub_column_widths()`
  (`src/tassall/presentation/excel.py:2120-2132`). That helper widens the
  positional range `6 + ticker_shift` through `12 + ticker_shift`, explicitly
  described as `Std Dev .. Market Correlation`. In the proposed order, Market
  Correlation moves from index 12 to index 13. On a hub whose monthly table has
  no ticker column (`ticker_shift == 0`), Market Correlation consequently falls
  out of the widened range and reverts to Excel's default width. That is a
  visible layout/formatting regression contrary to the pure-reorder constraint.
  Revise the design/files/tests to preserve the intended summary-column widths
  (and update the now-stale positional comment) for both ticker-shift paths.
- Blocking test gap: the acceptance criterion says `build_summary_row` retains
  exactly the same key set and that the existing membership test verifies it,
  but `TestBuildSummaryRow::test_expected_keys` omits `Ulcer Index` and `UPI`,
  checks only `key in row`, and cannot detect extra keys. The new exact
  `_SUMMARY_COLS` assertion only verifies the header constant; it cannot detect
  a missing key in the returned row because rendering uses `row_dict.get()` and
  would silently write a blank. Require an exact assertion for the returned
  dict's keys (preferably in canonical order if the cosmetic dict reorder is a
  specified outcome), or otherwise explicitly compare its key set with
  `_SUMMARY_COLS`.
- Confirmed: `_SUMMARY_COLS` drives header writing, name-based row lookup, and
  `_add_table`; `build_summary_row` insertion order does not drive rendering.
  No table range, conditional-formatting range, or copy/paste slice depends on
  the old summary ordering.
- Confirmed: after dropping the per-model workbook's intentionally absent Data
  Source and real-return fields and mapping labels, the proposed metric order
  matches `_SUMMARY_HEADER`: CAGR, Max Drawdown, Sortino, UPI, Std Dev, Best
  Year, Worst Year, Sharpe, Market Correlation, Ulcer Index.
- Confirmed: `_SUMMARY_PCT_COLS`, `_SUMMARY_CURR_COLS`, and
  `_SUMMARY_RATIO_COLS` are name-membership sets and are order-independent. The
  metric columns remain covered exactly once: six percent metrics and four
  ratio metrics; the two currency fields remain covered separately.
- Scope and documentation treatment are otherwise appropriate:
  `docs/layers/presentation.md` does not pin the per-model Performance Summary
  order, and no new architectural decision is introduced.

NO-GO (revise the positional column-width handling and the incomplete
`build_summary_row` key-set regression coverage before implementation).

## Spec-review request #2 (Claude, 2026-08-18)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/195-fix-excel-results-metric-order/spec.md (on branch
fix/excel-results-metric-order). This is a RE-REVIEW to confirm review #1's two
blocking findings folded cleanly; the spec is now draft v2. Both findings were
accepted. What changed:
- Column widths (blocking #1): the Design now has a "Column widths" subsection
  acknowledging the `_set_hub_column_widths` positional dependency and retracting
  the earlier "nothing else depends on positions" claim. The decided fix widens
  the full metric span uniformly - extend the widened band from `6..12 +
  ticker_shift` to `6..14 + ticker_shift` (CAGR at col 5 is already width 14 from
  the preceding call), and update the stale `Std Dev .. Market Correlation`
  comment. `_set_hub_column_widths` is added to Files; an acceptance criterion
  requires all summary stat columns (CAGR..Ulcer Index) at width 14 for both
  ticker_shift 0 and 1, with no stat column at default.
- Key-set test (blocking #2): the Tests section now requires an EXACT ordered
  key-set assertion `list(build_summary_row(...).keys()) == _SUMMARY_COLS`
  (catching missing keys that `.get()` rendering would blank silently, and extra
  keys), retires/repairs the weak incomplete `test_expected_keys`, and the
  acceptance criterion no longer leans on the membership test.

Scrutinize especially:
- That widening the band to `6..14 + ticker_shift` does NOT disturb the annual or
  monthly hub tables that share `_set_hub_column_widths` (confirm those tables do
  not occupy cols 13-14, so the extension is summary-only), for both ticker_shift
  values.
- That CAGR (summary index 5) genuinely already receives width 14 from the
  `5 + ticker_shift` call, so the full metric span really is uniform and no stat
  column is missed at either end.
- That the exact key-set assertion is the right guard and its ordered form is
  consistent with the specified cosmetic `build_summary_row` dict reorder.
- Whether retiring vs repairing `test_expected_keys` leaves any coverage gap.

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
