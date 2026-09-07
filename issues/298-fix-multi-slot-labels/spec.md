# Render every held asset slot in the results workbook (#298)

**Type:** fix - results-workbook surfaces show only asset slot 1 at
`max_asset_slots > 1`; join all filled slots into the existing single-label
columns
**Files:** `src/tassall/presentation/excel.py`,
`tests/presentation/test_excel.py`, `docs/layers/presentation.md`
**Branch:** fix/multi-slot-labels  (this PR closes #298)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

At `num_assets > 1` the results workbook renders only asset slot 1 wherever
a held-asset label appears, so a 50/50 two-asset month reads as 100% of one
asset (observed on MJS-Fab-Five-Best at N=2; the `_Debug.xlsx` dump is
correct, so this is renderer-only). Two surfaces lie today:

- Model tab monthly Ticker column: `_resolve_ticker_series` returns
  `chosen_assets["final_asset_1"]` only (excel.py:1440).
- Possession Signals tab Asset Signal column: reads
  `final_assets["final_asset_1"]` only (excel.py:1346).

The fix: join all filled slots of the row into the existing single column
with a single space (`SPY EFA`), the INI ticker-field format (owner
decision). N=1 output is unchanged. The asset-tab winner conditional
format, which does exact equality against the Model tab Ticker cell
(excel.py:2416), becomes a delimiter-safe containment test so multi-asset
months still highlight each held asset's tab.

Format-by-role is deliberate: the #279 role signal tabs keep their
per-slot `Asset Signal 1..N` columns (the working); these surfaces show
the conclusion as one label. Post-#301, frames are per-sleeve width with
`final_assets`/`chosen_assets` at `Model.max_asset_slots` columns; the fix
matters mainly for offensive months at N>1 and any
`num_defensive_assets > 1` model.

## Scope

In scope:
- The joined-label helper and its two consumers: the Model tab monthly
  Ticker series and the Possession Signals Asset Signal column.
- The asset-tab winner CF formula in `_compute_winner_formula`.
- Tests and the presentation layer doc.

Out of scope (owner decisions on #298):
- The Offensive/Defensive hub Ticker columns (excel.py:1452). These were
  dropped from scope at spec time: Simulation builds the sleeve
  hypothetical curves from `next_asset_1` only (simulation.py:1054-1064),
  so the slot-1 label is the honest description of the slot-1 curve those
  tabs chart. Joining the label there would claim holdings the curve does
  not have. Whether the sleeve hypothetical should become top-N
  equal-weight at N>1 is a separate engine question with metric
  consequences - noted, deliberately not filed (nothing in use depends on
  it).
- The Trades sheet at `max_asset_slots > 1` - the deliberate v1 gate,
  tracked in #299 (which also carries the PV multi-line-cell format idea).
- The debug dump (already correct) and any engine semantics (#301 landed).
- The Orchestrator's INFO run summary, which counts unique selections from
  `next_asset_1` only (orchestrator.py:779-795) - a log line, not a
  workbook label; acknowledged from the slot-1 audit, not expanded here.

## Design

### D1. Joined-label helper

One module-level helper in excel.py, used by both surfaces:

```python
def _join_slot_labels(slots: pd.DataFrame) -> pd.Series:
    """Space-join each row's filled asset slots into one display label."""
```

- Input: an object-dtype date-by-slot frame (`chosen_assets` or
  `final_assets`).
- Per row, in slot order: keep values that are non-null (`pd.notna`) and
  non-empty after `str()`, join with a single space. Rows with no filled
  slot produce `""` (matching today's `fillna("")` rendering downstream).
- Slot positions are not preserved in the label: a membership-fallback row
  like `[None, "BOND", None]` renders as `BOND`. The label lists what is
  held; positional gaps are meaningless to the reader (the role tabs and
  debug dump carry per-slot truth).
- With exactly one filled slot the label is that slot's value verbatim, so
  every N=1 workbook renders identically to today.

### D2. Model tab Ticker series (excel.py:1436-1440) - TAA-gated

`_resolve_ticker_series`'s `COL_KEY_MODEL` branch joins ONLY for TAA
models: when `model.taa_config is not None`, return
`_join_slot_labels(chosen)`; otherwise return `chosen["final_asset_1"]`
verbatim as today. Threading (verified): `_resolve_ticker_series` gains a
`model: Model` parameter; its single production caller
`_build_monthly_hub_layout` (excel.py:2491) gains one too and is called
from the hub sheet writer (excel.py:2582), which already has `model` in
scope (used at :2561).

Why the gate (review #1 blocker): `_resolve_ticker_series` is universal,
and `BuyAndHoldPortfolio` fills `chosen_assets` with every configured
constituent on every row (buy_and_hold.py:247-250) - it is a constituent
roster, not a per-period holding record. Joining it would label every
constituent as held, and on a membership PORTFOLIO (whose actual holdings
rotate in the eligibility/weights path, buy_and_hold.py:231-234, 319-340,
while `chosen_assets` stays static) it would show inactive zero-weight
tickers as holdings - contradicting "the label lists what is held".
Slot-1 PORTFOLIO labels are also the deliberately-preserved house
semantics (declined /code-review finding on #279, owner-adjudicated).
Non-TAA workbooks (PORTFOLIO, ASSET) therefore keep today's Ticker labels
and asset-tab highlighting exactly; for their single-ticker labels the D4
containment formula behaves identically to equality.

The existing `"final_asset_1" not in chosen.columns` guard stays as the
empty-frame guard (a frame with no slot columns yields None as today).
The Offensive/Defensive branch (:1448-1452) is untouched (out of scope).

### D3. Possession Signals Asset Signal (excel.py:1345-1349)

The `asset_signal` expression joins the full `dec_assets` frame
(`_join_slot_labels(dec_assets).reindex(full_index)`) instead of reading
`final_asset_1`, keeping the same `final_asset_1 in columns` presence
guard and the empty-Series fallback. Update the builder docstring
(excel.py:1296-1297) which currently names `final_asset_1`. No TAA gate
is needed here: the builder already returns None for buy-and-hold
strategies (its possession-indicator data gate; those workbooks get the
#279 fallback line), so this surface only ever renders TAA frames.

### D4. Asset-tab winner CF (excel.py:2391-2416)

In `_compute_winner_formula`, only the asset-tab branch changes. From:

```
=INDIRECT("Model!$C"&(ROW()-3))="SPY"
```

to the delimiter-safe containment form (longhand, single line):

```
=ISNUMBER(FIND(" SPY "," "&INDIRECT("Model!$C"&(ROW()-3))&" "))
```

- Space padding on both the needle and the haystack prevents substring
  traps (SPY inside SPYV).
- `FIND` is case-sensitive; `FIND`/`ISNUMBER` are ancient primitives - no
  `_xlfn.` prefix needed.
- Used unconditionally (no gating on cardinality): with a single-asset
  label `" SPY "` contains `" SPY "`, so N=1 highlighting is identical.
- Empty label rows: `FIND(" SPY ", "  ")` fails -> FALSE, same as today's
  failed equality.
- The `COL_KEY_OFFENSIVE`/`COL_KEY_DEFENSIVE` branches keep their
  possession-column equality formulas verbatim.
- The maintainer's real-Excel verification pass is the final formula
  acceptance (house convention: xlsxwriter formula behavior is verified in
  real Excel, not only via openpyxl round-trip).

### D5. No layout change

No columns are inserted or moved; chart anchors, `_ModelTabLayout`
capture, CF row/col offset math, and table ranges all stay put. That is
the point of the joined-label approach.

## Tests

All in `tests/presentation/test_excel.py` unless noted:

- Helper unit tests: full row (`"SPY EFA"` order preserved), single slot
  (verbatim, no separator), gap row (`[None, "BOND", None]` -> `"BOND"`),
  all-empty row (`""`), NaN-vs-None mixed.
- `TestResolveTickerSeries`: Model branch at `max_asset_slots == 2` with
  both slots filled returns joined labels; single-filled rows unchanged;
  empty-frame guard still yields None. Offensive/Defensive branch pinned
  to slot-1 (out-of-scope regression pin).
- Possession Signals builder: Asset Signal cell shows the joined label at
  N=2; N=1 output unchanged (existing tests keep passing untouched where
  they assert single-slot values).
- `TestModelWinnerFormulas` (excel.py formula strings are pinned at
  test_excel.py:1611-1629): asset-tab expectations updated to the new
  `ISNUMBER(FIND(...))` form for both layouts (ticker col C shift-2 and
  col B shift-1); offensive/defensive equality expectations unchanged; the
  written-sheet assertions (~:1744) updated to match.
- Sheet-level: a written workbook at N=2 shows the joined Ticker cell on
  the Model tab and the joined Asset Signal on Possession Signals
  (openpyxl round-trip).
- PORTFOLIO gate pins (review #1): a static PORTFOLIO model's Model tab
  Ticker labels are unchanged (slot-1 constituent, no join) and its
  asset-tab winner formulas highlight exactly as today under the new
  containment form; a membership PORTFOLIO model likewise keeps slot-1
  labels (never labels inactive constituents as held). An ASSET-strategy
  control pins the non-TAA gate for the remaining strategy family.

Acceptance criteria:

- Full suite green; all local CI gates.
- A real `tassall TDM --excel-results` run (N=1 shelf model): every label
  and data CELL VALUE identical to a main run on the same cache. The
  workbook is NOT byte-identical: the asset-tab winner conditional-format
  XML changes by design (new containment form, identical highlighting
  behavior - maintainer verifies in real Excel).
- A real N=2 run (e.g. `tassall TDM --set num_assets=2 --excel-results`):
  Model tab Ticker and Possession Signals Asset Signal cells show
  space-joined labels in multi-asset months.

## Constraints

- xenon complexity gate: max-absolute B, CC <= 10.
- Presentation computes nothing new: the helper only formats values the
  Allocation/Decision layers already produced.
- No em-dashes; `snake_case`.

## Docs

- `docs/layers/presentation.md`: the Model tab Ticker and Possession
  Signals Asset Signal descriptions (joined space-separated labels at
  `max_asset_slots > 1`, TAA models only - PORTFOLIO/ASSET keep slot-1
  labels), the asset-tab winner CF formula form, and the recorded
  out-of-scope note that hub Ticker columns stay slot-1 to match the
  slot-1 sleeve hypothetical curves.
- No decision-log entry: renderer fix, no architectural change (Codex:
  challenge if the CF formula form deserves one).

## Files

- `src/tassall/presentation/excel.py` - helper, two surface reads, CF
  formula, builder docstring
- `tests/presentation/test_excel.py` - as listed
- `docs/layers/presentation.md`

## Deferred

- Hub Ticker columns and the top-N sleeve-hypothetical question (noted
  above, deliberately unfiled).
- Trades surface at `max_asset_slots > 1` -> #299 (with the PV
  multi-line-cell candidate format).
