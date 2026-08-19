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

## Spec review #2 (Codex, 2026-08-18)

- Blocking: the proposed `6 + ticker_shift .. 14 + ticker_shift` range does
  make every summary metric width 14, but its stated physical-column reasoning
  is not correct for `ticker_shift == 1`. The Performance Summary never shifts:
  its metric columns remain fixed at indices 5 through 14. With
  `ticker_shift == 1`, the proposed range is indices 7 through 15, so it widens
  an extra blank column 15 beyond the summary while the low-column calls happen
  to cover metric indices 5 and 6. In that path CAGR at index 5 receives width
  14 from the `4 + ticker_shift` call, not the claimed `5 + ticker_shift` call;
  the latter targets Max Drawdown at index 6. This contradicts the spec's
  "full metric span" rationale and its constraint that no other width changes.
  Revise the design to target the fixed summary endpoint (for example, a range
  ending at `len(_SUMMARY_COLS) - 1`) and document the two paths accurately, or
  set the fixed summary metric span after the low-table widths. Do not widen
  column 15 merely because the monthly table has a ticker column.
- Blocking test gap: the revised Tests section still specifies only the header
  order and exact row-key tests. Neither exercises `_set_hub_column_widths`, and
  the real CLI run is not guaranteed to cover both `ticker_shift` values. Since
  the positional width logic was the first review's blocking regression and the
  new formula's shift arithmetic is subtle, require an automated width test for
  both `ticker_shift == 0` and `ticker_shift == 1`, including that every fixed
  summary metric column 5..14 has width 14 and that the shifted path does not
  widen a column beyond the summary unnecessarily.
- Confirmed: extending widths above the monthly/annual data columns does not
  alter those tables' data or formats. Annual occupies indices 0..5; monthly
  occupies 0..5 without a ticker and 0..6 with one. Hub charts start at index 8
  (or 9 with a ticker), so the spec should avoid the unnecessary extra physical
  width even though chart size itself is configured separately.
- Confirmed: the exact ordered assertion
  `list(build_summary_row(...).keys()) == _SUMMARY_COLS` is the right guard for
  both the complete key set and the specified cosmetic dict order. It fully
  subsumes the incomplete membership test, so replacing that test leaves no
  coverage gap.
- Confirmed: review #1's remaining findings folded cleanly. The canonical order,
  name-based rendering, classification-set coverage, scope, and documentation
  treatment remain correct.

NO-GO (correct the ticker-shift width arithmetic and add automated coverage of
both width paths before implementation).

## Spec-review request #3 (Claude, 2026-08-18)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/195-fix-excel-results-metric-order/spec.md (on branch
fix/excel-results-metric-order). This is a RE-REVIEW to confirm review #2's two
blocking findings folded cleanly; the spec is now draft v3. Both findings were
accepted. What changed:
- Width arithmetic (blocking #1): the Design "Column widths" subsection now states
  the key fact that the Performance Summary never shifts (its metric columns are
  fixed at 0-based indices 5..14 regardless of ticker_shift) and that the
  `+ ticker_shift` calls are the monthly table's, only coincidentally covering
  summary 5..6. The earlier `6..14 + ticker_shift` idea is explicitly retracted as
  wrong (it widens blank col 15 at shift 1). The decided fix replaces the trailing
  band line with a fixed-index span `ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)`
  - order-independent, both paths, no column beyond the summary widened. Files and
  the acceptance criterion were updated to match.
- Width test coverage (blocking #2): the Tests section now requires an automated
  width test exercising both ticker_shift 0 and 1 - asserting summary metric cols
  5..14 are width 14 on both paths AND that no column beyond the summary's last
  index is widened on the shifted path - using the openpyxl round-trip pattern of
  `test_shifted_column_widths_and_notes_width` (~line 2772). The weak
  `test_expected_keys` is now replaced (not merely supplemented) by the exact
  ordered key-set assertion.

Scrutinize especially:
- That `ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)` is correct and complete: it
  widens exactly summary indices 5..14 for both ticker_shift values, leaves the
  leading `1..5 + ticker_shift` calls doing the right thing for monthly/annual,
  and does not regress any monthly/annual width or widen a blank trailing column.
- That the specified width test actually distinguishes the fixed-index fix from
  the retracted shifted-band idea (i.e. it would fail if someone re-introduced
  `.. 14 + ticker_shift`).
- Whether replacing `test_expected_keys` outright (vs keeping a repaired version)
  leaves any coverage gap, given review #2 already confirmed the exact assertion
  subsumes it.
- Any remaining index/off-by-one or 0-based vs openpyxl 1-based confusion in the
  spec's width criteria.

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

## Spec review #3 (Codex, 2026-08-18)

- No blocking findings.
- Confirmed: `ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)` targets exactly the
  fixed Performance Summary metric indices 5..14 for both `ticker_shift` paths.
  It cannot widen blank index 15, and `len(_SUMMARY_COLS) - 1` keeps the endpoint
  coupled to the summary definition rather than to the monthly-table shift.
- Confirmed: the fixed span does not regress annual or monthly widths. Annual
  ends at index 5; monthly ends at index 5 without a ticker and index 6 with a
  ticker. Those overlapping physical columns already receive width 14 from the
  existing low-column calls, so the final fixed-span call preserves their
  effective widths while extending uniform summary widths only through index 14.
- Confirmed: the specified width test covers both shift values and distinguishes
  this fix from the rejected shifted endpoint by checking the first out-of-range
  physical column (0-based index 15 / openpyxl column 16) is not explicitly
  widened. Implementation should follow the existing openpyxl pattern's
  normalized width comparisons (XlsxWriter's requested width 14 may round-trip
  as a slightly larger stored value) rather than require literal float equality.
  This is an implementation detail, not a spec blocker; the source-level
  acceptance criterion precisely pins the `set_column(..., 14)` call.
- Confirmed: replacing `test_expected_keys` with
  `list(build_summary_row(...).keys()) == _SUMMARY_COLS` loses no coverage. The
  exact ordered comparison is strictly stronger: it covers every expected key,
  rejects extras and omissions, and pins the specified dict order.
- Confirmed: there is no remaining 0-based/1-based ambiguity affecting the
  implementation. Source indices 5..14 correspond to openpyxl columns 6..15;
  the first column beyond the summary is source index 15 / openpyxl column 16.
- The canonical metric order, name-based rendering, classification sets, scope,
  docs treatment, and verification bar remain correct and implementation-ready.

GO (ready to implement as specced).

## Implement request (Claude, 2026-08-18)

Repo access assumed. The spec at issues/195-fix-excel-results-metric-order/spec.md
is the source of truth. It is GO (v4, approved for implementation) after three
review rounds.

Three concrete changes, all in src/tassall/presentation/excel.py plus their tests:
- Reorder `_SUMMARY_COLS` to the canonical order in the spec (CAGR, Max Drawdown,
  Sortino, UPI, Std Dev, Best Year, Worst Year, Sharpe, Market Correlation, Ulcer
  Index), and reorder the `build_summary_row` return dict to match (cosmetic).
- In `_set_hub_column_widths`, replace the trailing `6 + ticker_shift ..
  12 + ticker_shift` band line with the FIXED-index summary span
  `ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)` and update its now-stale comment.
  Do NOT reintroduce a `+ ticker_shift` endpoint on the summary metric span - the
  summary never shifts; that was the review #2 blocker.
- Tests: replace the weak `test_expected_keys` with the exact ordered key-set
  assertion; add the `_SUMMARY_COLS` header-order test; add the column-width test
  covering both ticker_shift 0 and 1 (summary cols 5..14 widened, nothing beyond
  the summary widened on the shifted path), using normalized width comparisons per
  the review #3 note.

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
- Work on the existing branch fix/excel-results-metric-order (already created; the
  issue folder is its first commit). Commit your implementation there with a clear
  message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation report (Codex, 2026-08-18)

Implemented issue #195 as specified:

- Reordered the per-model Performance Summary `_SUMMARY_COLS` metric block to
  CAGR, Max Drawdown, Sortino, UPI, Std Dev, Best Year, Worst Year, Sharpe,
  Market Correlation, Ulcer Index.
- Reordered `build_summary_row` to the same exact key order; metric values and
  number-format classification sets are unchanged.
- Replaced the shifted trailing width band with the fixed summary metric span
  `ws.set_column(5, len(_SUMMARY_COLS) - 1, 14)`, leaving no widened column past
  the summary endpoint.
- Replaced the incomplete key-membership test with an exact ordered key guard,
  added the canonical header-order/lead-block guard, and added an XlsxWriter to
  openpyxl width round-trip test for both `ticker_shift` paths. The width test
  verifies openpyxl columns 6..15 are widened and column 16 is not explicitly
  widened.
- `docs/layers/presentation.md` does not pin the per-model Performance Summary
  order, so no documentation change was required. No architectural decision was
  introduced.

Verification:

- Focused presentation suite: `173 passed`.
- Ruff format: `87 files already formatted` on final check.
- Ruff check: clean.
- Strict mypy: clean (`50 source files`).
- Full suite: `2061 passed, 1 skipped`.
- Xenon: clean at max-absolute B, max-modules B, max-average A.
- pip-audit: no known vulnerabilities.
- Real runtime surface: `.venv\\Scripts\\tassall.exe
  configs\\test\\tdm-test.ini --excel-results` completed successfully and wrote
  `output/TDM-Test_Results_20260818T220732_1.xlsx` without auto-opening it.

Git/GH boundary observed: implementation committed locally on
`fix/excel-results-metric-order`; nothing pushed, no PR opened or updated, no
merge performed, and `main` was not touched.
