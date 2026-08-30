# Hand-off log - #279 signal-transparency Excel tabs

## Spec-review request #1 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/279-feat-excel-signal-tabs/spec.md (on branch feat/excel-signal-tabs, its first commit).
Scrutinize especially:
- The winner-CF migration arithmetic (spec D5): the claim that today's
  Possession-tab offset (`monthly_hdr_row - _POSSESSION_DATA_ROW`) lands
  date-for-date on the same-date hold row, and that the new
  `own_monthly_hdr_row - model_monthly_hdr_row` offset preserves exactly
  those semantics, including when the Model tab's Performance Summary is
  taller than a spoke's (coverage-gap rows). An off-by-one here silently
  mis-highlights every hub/asset tab.
- The generalized label-column shift (spec D4): every consumer of today's
  `ticker_shift` (header list, data-row writer, sign-CF column indices,
  `_set_hub_column_widths`, chart `dcol` refs) - is any consumer missed, and
  does the #210 shared-column width constraint survive a shift of 2?
- The chart placement change (spec D6): the fixed `_CHART_INSERT_COL = 9`
  claim that today's real workbooks always render charts at column J
  (`_CHART_START_COL = 8` + universal shift 1) - i.e. no placement change on
  real output.
- `RESULT_WORKSHEET_NAMES` blast radius (spec D1): all consumers of the
  tuple and of the retired `_SHEET_POSSESSION` unpack name; the Model Store
  #280 collision-gate test expectations; anything else in src/ or tests/
  hard-coding the "Possession" sheet name or `tbl_possession` table name.
- The D3 pick-frame assumptions: `decision_data.universe_assets` keys and
  `next_asset_1..N` column presence across strategies (XDM, BAA, and the
  buy-and-hold stubs), and whether the not-available fallback path is
  reachable exactly as specced for ASSET/PORTFOLIO workbooks.
- The claim that `_possession_asset_signal_col_letter` has no production
  call sites (spec D7) and that deleting it plus its tests loses nothing.
- The Constraints workaround for the contracts.py hard rule (NamedTuple or
  explicit parameters instead of a dataclass for the Model-tab layout
  record): confirm it does not violate the letter or spirit of the rule.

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

## Spec review #1 (Codex, 2026-08-30)

Findings:

1. **BLOCKER - D4's possession-column presence rule does not distinguish TAA
   from buy-and-hold.** The spec says to include the Model `Possession` column
   when `result.allocations.possession` has any non-NaN value, while also saying
   ASSET/PORTFOLIO workbooks have no possession concept and remain unchanged.
   Both buy-and-hold allocation builders deliberately populate that series with
   `"offensive"` on every row (`buy_and_hold.py:144,239`). Implementing the
   stated rule therefore adds the column to both non-TAA strategies, returns a
   possession letter in the Model layout, and contradicts D4/D5's non-TAA
   gating claims. The spec needs an explicit TAA-capability gate in addition to
   the data-presence check, plus regression tests built from the actual ASSET
   and PORTFOLIO stub shapes rather than an artificially empty possession
   series.

2. **BLOCKER - D5/D6 rely on a false production assumption about
   `source_tickers`.** `MarketData._build_price_matrix()` explicitly returns
   `source_tickers=None` when no backfill was detected
   (`market_data.py:515,573-589`); this is normal real Market Data behavior, not
   a stub-only edge, and is pinned by
   `test_source_tickers_none_when_no_backfill`. Consequently the specified
   Model `Ticker` column is absent in valid real TAA runs without a backfill,
   and migrating asset winner CF to that column removes working asset
   highlights from those workbooks. The related statement that current real
   charts universally sit at J is also false: no-backfill runs currently have
   shift 0 and charts at I. Fix the design by defining a hold-era Model asset
   anchor that is available independently of splice provenance (for example,
   a TAA-gated canonical held-ticker column), or explicitly obtain owner
   acceptance for the real production highlight loss and I-to-J chart move.
   Tests must cover production-shaped TAA results both with and without
   backfill provenance; calling the latter a fixture-only case is insufficient.

3. **BLOCKER - the shift-2 width requirements are internally unresolved.** At
   shift 2, shifting the current monthly widths one column further assigns the
   `Compound Return` column F a width of 16 (`excel.py:2257` arithmetic), but
   the fixed Performance Summary width write assigns every column F:O a width
   of 14 (`excel.py:2262`). A worksheet column cannot satisfy both. D4 notes
   the shared-column constraint and explicitly preserves B/C, but does not say
   which rule wins at F. Specify the intended final physical widths (whether F
   stays 14 for Summary uniformity or becomes 16 for the monthly table) and pin
   them in the shift-2 width test.

4. **BLOCKER - the documentation/file scope conflicts with the repository's
   authoritative contract documentation.** The spec restricts
   `contracts.py` changes to the worksheet tuple, but that file still documents
   `IndicatorData`, `DecisionData`, and `BacktestResult.indicator_data` as
   feeding the old `Possession` tab (`contracts.py:553,627,774`). The change
   also makes Presentation consume `DecisionData.universe_assets`, while the
   authoritative Decision layer doc still describes only the old
   `final_possession`/`final_assets` consumer (`docs/layers/decisions.md:27-28`).
   `simulation.py:135` and `docs/layers/simulation.md:208` also retain the old
   tab name. `CLAUDE.md` and `docs/AGENTS.md` identify contract docstrings and
   layer docs as authoritative and require them to stay synchronized. Expand
   the allowed file/doc list to update these factual references; this does not
   alter a contract field or layer behavior.

5. **AMBIGUITY - the buy-and-hold behavior of `Possession Signals` is not
   defined consistently.** D2 says `build_possession_table` is unchanged apart
   from dropping hold columns, which means an ASSET/PORTFOLIO result with its
   non-None `IndicatorData(by_universe={})` still produces a table containing
   decision-stub signal values. D3 says a missing/empty universe frame produces
   the not-available fallback and then refers to all three signal tabs, while
   its explicit fallback tests mention only the two role tabs. State whether
   `Possession Signals` is a table or the not-available message for
   buy-and-hold, and add the corresponding assertion.

6. **Verified sound:** the D5 offset algebra has no off-by-one. For own/model
   0-based header rows H/M, the first spoke data cell is Excel row H+2 and
   subtracting H-M resolves to Model row M+2; capturing both headers also
   handles Model-only coverage-gap rows. All current `ticker_shift` consumers
   named by the request were found; the unresolved physical-width collision is
   the exception above. The new worksheet tuple has only the expected
   Presentation, Model Store, and test consumers. XDM/BAA DecisionData carries
   both role keys and unshifted `next_asset_1..N` frames; buy-and-hold carries
   `{}`, so D3's role-tab fallback is reachable. The deleted column-letter
   helper has test call sites only. A local `NamedTuple` is not a dataclass and
   respects the contracts rule.

NO-GO - resolve blockers 1-4 and clarify item 5 before implementation.

## Spec-review request #2 (Claude, 2026-08-30)

Repo access assumed. You are REVIEWING a spec, not implementing it. Do not
modify any file, including the spec, except appending your entry to this
hand-off.md.

Spec under review: issues/279-feat-excel-signal-tabs/spec.md (on branch feat/excel-signal-tabs, now at draft v2).
Scrutinize especially:
This is a re-review to confirm review #1 folded cleanly. All five items were
accepted (item 2's fix owner-approved); what changed in draft v2:
- Item 1: D4 presence rule is now TAA capability (non-None `indicator_data`
  with non-empty `by_universe`) AND data presence; non-TAA regression tests
  must use the actual ASSET/PORTFOLIO stub shapes (possession filled with
  "offensive", `by_universe={}`).
- Item 2: D4 decouples the Model Ticker column from splice provenance - for
  `COL_KEY_MODEL` only, the series comes from `allocations.chosen_assets`
  under the same TAA gate, independent of `source_tickers`; spoke branches
  keep the `source_tickers` gate. D5's stale "stub-only edge" note replaced
  (asset CF survives no-backfill runs); D6 corrected to state the real
  I -> J chart move for no-backfill workbooks (owner-accepted). Tests cover
  production-shaped TAA results with and without backfill.
- Item 3: summary uniformity wins at the width collision; exact shift-2
  widths pinned (A=20, B=14, C=14, D=14, E=18, F+=14) with a test.
- Item 4: Scope/Files/Docs expanded for the stale consumer references
  (contracts.py docstrings, docs/layers/decisions.md,
  docs/layers/simulation.md, simulation.py comment, USAGE.md check).
- Item 5: one fallback rule for all three signal tabs (missing/empty
  universe frame -> not-available line); buy-and-hold `Possession Signals`
  stub table replaced by the fallback line (owner-accepted behavior
  change), with an explicit test assertion.
Verify the folds are internally consistent (D2/D3/D4/D5/D6 no longer
contradict each other on gating), and that no new gap was introduced.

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
