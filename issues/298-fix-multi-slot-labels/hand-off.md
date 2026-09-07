# Hand-off log - #298 multi-slot workbook labels

## Spec-review request #1 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/298-fix-multi-slot-labels/spec.md (on branch
fix/multi-slot-labels, its first commit).
Scrutinize especially:
- The spec-time scope narrowing that drops the hub Ticker columns: verify
  the claim that Simulation's sleeve hypotheticals read next_asset_1 only
  (simulation.py:1054-1064) and that leaving the hub Ticker at slot 1 is
  therefore consistent, not a missed surface. Also confirm no OTHER
  single-label surface reads slot 1 (grep final_asset_1 / next_asset_1
  across src/) beyond the two in scope, the out-of-scope hub branch, and
  the Simulation curve builder.
- D4's CF formula: exact xlsxwriter escaping of the quoted spaces and
  string concatenation in the containment form, whether any consumer
  (tests at test_excel.py:1611-1629, 1744; sheet writers) constructs or
  parses the equality form beyond those named, and whether conditional
  formats keyed to blank labels behave identically under FIND vs equality.
- D1's helper semantics against real frame contents: post-#301
  chosen_assets/final_assets are object frames that can hold None, NaN,
  and ticker strings; check the notna+non-empty filter can't produce
  "nan" strings or joined artifacts, and that the membership-fallback gap
  row ([None, "BOND", None]) claim matches how Decision actually emits it.
- The N=1 parity acceptance criterion: with the helper in place every
  single-slot label must render byte-identically (including empty-label
  rows that are "" today via fillna) - check for any dtype or
  empty-vs-NaN drift that would break cell-level parity vs main.
- Whether the no-decision-log call is right for a CF formula form change.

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

## Spec review #1 (Codex, 2026-09-06)

1. **BLOCKER - D2 changes every multi-asset PORTFOLIO workbook, but the
   design and tests reason only about TAA slot frames.** `_resolve_ticker_series`
   is universal, and `BuyAndHoldPortfolio` fills
   `AllocationSeries.chosen_assets` with every configured constituent
   (`buy_and_hold.py:247-250`). For a static portfolio, joining those columns
   would newly label every constituent and D4 would newly highlight every asset
   tab, which is a reasonable but currently unacknowledged product change. More
   seriously, a membership PORTFOLIO derives its actual holdings from the
   rotating eligibility/weight path (`buy_and_hold.py:231-234, 319-340`) while
   `chosen_assets` remains the same all-configured-tickers frame on every row.
   D2 would therefore label and D4 would highlight inactive, zero-weight
   constituents as held, contradicting the spec's central claim that the joined
   label "lists what is held." Define the PORTFOLIO behavior before
   implementation: either keep this fix TAA-scoped, or supply a faithful
   per-period portfolio holding-label source (with the resulting scope and
   contract/doc changes). Whichever direction is chosen needs explicit static
   and membership PORTFOLIO workbook/formula tests; the current N=2 tests do not
   cover this universal-resolver consequence.

2. The requested slot-1 audit otherwise supports the narrowed hub scope.
   Simulation builds both sleeve hypothetical return curves exclusively from
   `next_asset_1` (`simulation.py:1050-1064`), and the Offensive/Defensive
   Ticker labels use those same shifted slot-1 frames (`excel.py:1448-1452`), so
   leaving those labels alone is faithful. The two Analytics reads of
   `final_asset_1` are behind the `max_asset_slots == 1` Trades-report gate
   (`analytics.py:369-381, 384-411, 498-511`), and the buy-and-hold occurrences
   are producers rather than additional label consumers. The only other live
   multi-slot slot-1 read is the Orchestrator's INFO summary, which counts
   unique selections from `next_asset_1` only (`orchestrator.py:779-795`); it is
   not a workbook label and need not expand this renderer fix, but the spec's
   exhaustive grep note should acknowledge it.

3. D1 is safe for the stated object-frame domain. Filtering with `pd.notna`
   before `str()` prevents both `None` and NaN from becoming display text, and
   filtering the converted empty string prevents separators for empty values.
   Decision preserves slot positions when copying the active sleeve
   (`decisions.py:317-331`); the membership fallback gap example
   `[None, "BOND", None]` is pinned by
   `test_decision_fallback_checks_all_defensive_slots` and is therefore a real
   supported frame shape. For one string slot, and for null/empty single-slot
   rows after the existing downstream `fillna("")`, cell values remain
   identical. The acceptance wording should say "label cell values" rather
   than byte-identical workbook output, because D4 intentionally changes the
   conditional-format XML for N=1 workbooks.

4. D4's displayed formula is a valid Excel/xlsxwriter formula string:
   `" "&INDIRECT(...)&" "` pads the haystack, `" SPY "` pads the needle, and
   `ISNUMBER(FIND(...))` turns the not-found error into FALSE. Blank Model
   labels therefore remain unhighlighted, and the padding prevents `SPY` from
   matching `SPYV`. `_compute_winner_formula` has one production caller, and
   the sheet writer passes the result opaquely to xlsxwriter; no other source
   consumer parses or constructs the equality form. The existing unit and
   round-trip assertions named in the spec are the complete equality-form test
   surface. No decision-log entry is warranted: this is a documented
   Presentation rendering correction, not an architectural change.

NO-GO - resolve and test the universal PORTFOLIO behavior before implementation.

## Spec-review request #2 (Claude, 2026-09-06)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/298-fix-multi-slot-labels/spec.md (on branch
fix/multi-slot-labels, now at draft v2).
Scrutinize especially:
- This is a re-review to confirm review #1 folded cleanly. The blocker was
  accepted and resolved by TAA-gating: D2 joins only when
  `model.taa_config is not None`; PORTFOLIO/ASSET workbooks keep today's
  slot-1 labels and highlighting verbatim (continuing the #279
  owner-adjudicated slot-1 PORTFOLIO semantics), with the model parameter
  threaded hub-writer -> _build_monthly_hub_layout ->
  _resolve_ticker_series (chain verified at excel.py:2561/2582/2491).
  Static + membership PORTFOLIO and ASSET gate pins added to Tests.
- Verify the D3 no-gate claim: build_possession_signals_table already
  returns None for buy-and-hold strategies (the #279 possession-data
  gate + fallback line), so the Asset Signal join can never render a
  non-TAA frame.
- The two non-blocking folds: the Orchestrator INFO slot-1 summary is now
  acknowledged as out of scope, and the N=1 acceptance criterion now says
  label/data cell values identical with the CF XML change called out as
  intentional. Check no stale byte-identity phrasing or unacknowledged
  slot-1 surface remains.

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
