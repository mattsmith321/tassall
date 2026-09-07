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

## Spec review #2 (Codex, 2026-09-07)

1. No blocking findings. D2's `model.taa_config is not None` gate resolves
   review #1 without relying on frame shape: Model Store sets `taa_config` for
   XDM/BAA and leaves it None for ASSET/PORTFOLIO
   (`model_store.py:593-625`). The parameter path is complete and local:
   `write_hub_sheet` already owns `model`, calls `_build_monthly_hub_layout`
   once (`excel.py:2582-2584`), and that helper is the sole production caller
   of `_resolve_ticker_series` (`excel.py:2485-2492`). Updating the direct test
   calls is mechanical. Static PORTFOLIO, membership PORTFOLIO, and ASSET pins
   are the right regression matrix for preserving the owner-adjudicated
   non-TAA slot-1 behavior while TAA joins all slots.

2. D3 needs no additional strategy gate. Production buy-and-hold constructs
   `IndicatorData(by_universe={})` (`buy_and_hold.py:156-157`), while
   `build_possession_table` returns None when the possession indicator frame is
   missing or empty (`excel.py:1310-1319`). `write_possession_sheet` then emits
   only the existing not-available line (`excel.py:3110-3115`), so a non-TAA
   `DecisionData.final_assets` frame cannot reach the joined Asset Signal
   expression.

3. The earlier audit findings are folded consistently. The sleeve hub labels
   remain paired with Simulation's slot-1 hypothetical curves; the
   Orchestrator INFO count is explicitly acknowledged as a non-workbook,
   out-of-scope slot-1 reader; and the Trades surface remains explicitly gated
   and deferred. The acceptance criterion now limits N=1 parity to label/data
   cell values and separately identifies the intentional conditional-format
   XML change. The remaining statement that N=1 renders identically describes
   visible output, not byte identity, and is consistent with that criterion.

4. The helper, containment formula, test plan, and documentation scope remain
   correct after the gate. The change stays within Presentation's formatting
   responsibility, introduces no layout or layer-boundary change, and does not
   warrant an architectural decision-log entry.

GO (ready to implement as specced)

## Implement request (Claude, 2026-09-07)

Repo access assumed. The spec at issues/298-fix-multi-slot-labels/spec.md
is the source of truth.
Emphasis: the D2 join is TAA-gated (`model.taa_config is not None`) -
PORTFOLIO/ASSET workbooks must keep today's slot-1 labels and highlighting
verbatim, pinned by the static-PORTFOLIO / membership-PORTFOLIO / ASSET
tests in the spec's Tests section. The `model` parameter threads
write_hub_sheet -> _build_monthly_hub_layout -> _resolve_ticker_series
(sole production caller chain; direct test callers update mechanically).
D4's containment formula replaces only the asset-tab branch of
_compute_winner_formula; the possession-column equality branches stay
verbatim, and the pinned formula-string tests at test_excel.py:1611-1629
and the written-sheet assertions near :1744 update to the new form. N=1
acceptance is label/data cell-value parity vs main on a shared cache (CF
XML changes by design).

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
- Work on the existing branch fix/multi-slot-labels (already created; the
  issue folder is its first commit). Commit your implementation there with a
  clear message.
- Do NOT push, do NOT open or update a PR, do NOT merge, do NOT touch main.
  Claude runs the CI precheck, review, PR, squash-merge, and close.

## Implementation result (Codex, 2026-09-07)

Implemented the approved v2 spec on `fix/multi-slot-labels`:

- Added `_join_slot_labels` and used it for TAA Model-tab held labels and the
  Possession Signals `Asset Signal` column. Null and empty slots are omitted in
  slot order; empty rows render `""`.
- Threaded `Model` through the hub layout resolver and kept ASSET/PORTFOLIO on
  their existing slot-1 label semantics. Extracted the Model-specific resolver
  to keep the xenon complexity rank within B.
- Changed only asset-tab winner CF to the padded
  `ISNUMBER(FIND(...))` containment formula. Offensive/Defensive possession
  equality formulas remain unchanged.
- Added helper, resolver, signal-table, formula-string, workbook round-trip,
  static PORTFOLIO, membership PORTFOLIO, and ASSET regression coverage.
- Updated `docs/layers/presentation.md` for joined TAA labels, preserved
  non-TAA and sleeve slot-1 behavior, and the containment CF form.

Verification:

- `python -m ruff format . --check`: 89 files already formatted.
- `python -m ruff check .`: clean.
- `python -m mypy src/`: clean (47 source files).
- `python -m xenon --max-absolute B --max-modules B --max-average A src/`:
  clean.
- `python -m pytest tests/presentation/test_excel.py -q`: 262 passed.
- `python -m pytest tests/`: 2491 passed, 1 skipped.
- `python -m pip_audit -r requirements.txt --desc`: no known vulnerabilities.
- Real N=1 CLI: `.venv\\Scripts\\tassall.exe TDM --excel-results` succeeded.
  A detached-main run against the same cache produced the same sheet set and
  zero workbook cell-value differences; CF XML differs by design.
- Real N=2 CLI: `.venv\\Scripts\\tassall.exe TDM --set num_assets=2
  --excel-results` succeeded. Direct workbook inspection found 182 joined
  Model labels and 183 joined Possession labels (example `VEU SPY`) and the
  expected asset CF formula
  `ISNUMBER(FIND(" SPY "," "&INDIRECT("Model!$C"&(ROW()-0))&" "))`.

No push, PR, merge, or `main` mutation was performed.

## Verification record (Claude, 2026-09-07)

Independent verification at /review-implementation, all clean:
- Full suite 2491 green (1 skip) at implementation, 2494 after the
  code-review fixes; ruff format/check, mypy src/, xenon (max-absolute B),
  pip-audit all green at both states.
- Real CLI runs: TDM N=1 and --set num_assets=2 (end_date pinned
  2026-08-31). N=2 workbook: 180 joined Model tab Ticker labels and 182
  joined Possession Signals labels ("VEU SPY"); asset tabs carry the
  containment CF form.
- N=1 parity: main-source run (PYTHONPATH to a main worktree's src,
  engine-root cwd, shared cache) compared cell-by-cell via openpyxl ->
  zero cell-value diffs on every sheet; re-verified after the code-review
  fixes including a width check (Model col C identical).
- Source faithful to spec GO v2 on all points (TAA gate via extracted
  _resolve_model_ticker_series, model threading, asset-branch-only CF,
  D3 unmodified gate); tests genuine incl. parametrized static/membership
  PORTFOLIO slot-1 pins and exact formula-string pins.

Matt-run /code-review 2026-09-07: zero correctness bugs, three cleanup
findings, all applied as 7613ac2: (1) Ticker / Asset Signal columns now
size to their longest joined label with a floor of 14
(_label_column_width / _monthly_ticker_width; N=1 widths unchanged),
(2) possession-table join moved after the reindex (no compute on
discarded warmup rows), (3) _compute_winner_formula single-dispatch
restructure with formula strings unchanged. Three width-helper tests
added; a transient xenon C on write_hub_sheet was caught and fixed by
extracting _monthly_ticker_width.

Remaining owner acceptance: real-Excel check of the containment CF
highlighting on an N>1 workbook.
