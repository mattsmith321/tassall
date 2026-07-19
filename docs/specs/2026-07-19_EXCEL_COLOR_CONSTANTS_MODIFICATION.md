# 2026-07-19 — Excel Colour Constants Consolidation (MODIFICATION)

## Context

`excel.py` defines a `_CLR_*` palette block (introduced with the Excel
redesign) but several colours added later were hardcoded at their use
sites instead of being promoted into it: heading navy/blue, month-header
border, winner gold/orange, alt-row grey, the `exception_date` pair
(which even re-hardcoded `#9C0006` despite `_CLR_RED_TEXT` existing), and
both colour-scale palettes. Review also found `_apply_3color_scale`
(`#FF6666`/`#66CC66`) is **dead code** — its last call site was removed in
the 2026-04 hub-layout redesign; only docstrings still referenced it.

## Decisions

**D1 — Excel built-in style vocabulary.** Where a colour matches one of
Excel's built-in cell styles, the constant is named for that style and
uses that style's colours:

| Excel style | Fill | Font | Constants |
|---|---|---|---|
| Good | `#C6EFCE` | `#006100` | `_CLR_GOOD_BG` / `_CLR_GOOD_TEXT` |
| Bad | `#FFC7CE` | `#9C0006` | `_CLR_BAD_BG` / `_CLR_BAD_TEXT` |
| Neutral | `#FFEB9C` | `#9C6500` | `_CLR_NEUTRAL_BG` / `_CLR_NEUTRAL_TEXT` |

`_CLR_GREEN_TEXT` → `_CLR_GOOD_TEXT` and `_CLR_RED_TEXT` → `_CLR_BAD_TEXT`
are pure renames (same values — they were already Excel's Good/Bad fonts).

**D2 — Winner highlight restyled to Excel Good.** `cf_winner` changes
from gold fill `#FFEB9C` + orange border `#FF8C00` + bold to Excel Good
(`#C6EFCE` fill, `#006100` font), keeping bold. The border is dropped —
Excel's Good style has none, and an orange border clashes with the green
fill. This is a deliberate visual change (Matt's direction).

**D3 — `warn_bg` becomes true Excel Neutral.** Renamed semantics
(`_CLR_NEUTRAL_BG`) and gains the Neutral font `#9C6500` (previously
default black on yellow). Visual change, in the "use Excel generic
colours where we can" spirit.

**D4 — Dead `_apply_3color_scale` deleted.** The `#FF6666`/`#66CC66`
palette leaves the codebase. `_apply_batch_3color_scale` keeps its name
(callers/tests unchanged) and its palette, now as `_CLR_SCALE_BAD`
(`#F8696B`) / `_CLR_SCALE_GOOD` (`#63BE7B`) / `_CLR_SCALE_MID`
(`#FFFFFF`) — the "deliberately distinct from the per-run scale" framing
in docstrings/docs is retired since there is no second scale.

**D5 — Every hex literal lives in the palette block.** Remaining
promotions: `_CLR_HEADING_TEXT` `#17375E`, `_CLR_HEADING_BD` `#4472C4`,
`_CLR_MONTH_HDR_BD` `#AAAAAA`, `_CLR_ALT_ROW_BG` `#F2F2F2`. Same-value/
different-meaning constants are not merged (`_CLR_SECTION_TEXT` vs
`_CLR_SCALE_MID`, both white).

## Scope

**In scope:** `excel.py` palette block + `_make_styles` +
`_apply_batch_3color_scale`; delete `_apply_3color_scale`; docstring and
`docs/layers/presentation.md` updates; DECISIONS.md addendum for the
naming convention + winner restyle; test docstring cleanup.

**Out of scope:** test assertions stay literal hex (they pin the rendered
contract); old spec docs untouched; offensive/defensive/section/header
palette values unchanged; no renaming of `_apply_batch_3color_scale`.

## Test Coverage

- Existing round-trip tests already assert `#F8696B`/`#63BE7B`,
  `FFFFC7CE`/`FF9C0006` literals — unchanged, they now guard the
  constants.
- New: styles round-trip asserting `cf_winner` = Good fill/font (via a
  written workbook's CF dxf), `warn_bg` = Neutral fill+font.
- Removed: none (no test exercised `_apply_3color_scale`).

## Acceptance

Full suite green; regenerate a real workbook and confirm winner cells
render Good-green and shortfall dates stay Bad-red. Rendered output
otherwise byte-comparable in intent (only winner + neutral-font cells
change appearance).
