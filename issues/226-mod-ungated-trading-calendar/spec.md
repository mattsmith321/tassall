# Always-build the clean trading calendar; excel-dump presents the calendar view (#226)

**Type:** mod - ungate `trading_calendar` construction and filter the debug-dump
Market Data tabs to it; `PriceData.prices` itself is untouched
**Files:** `src/tassall/market_data/market_data.py`, `src/tassall/orchestrator.py`,
`src/tassall/contracts.py` (docstring only),
`tests/market_data/test_market_data.py`, `tests/test_orchestrator.py`,
`docs/layers/market_data.md`, `docs/USAGE.md`,
`docs/reference/pv-daily-lookback.md`
**Branch:** mod/ungated-trading-calendar  (this PR closes #226)
**Status:** GO v2 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`PriceData.prices` is an outer-join across all fetched sources, so sources that do
not follow the NYSE trading calendar (the monthly `CPIAUCSL` deflator; the
risk-free ticker's FRED business-calendar backfill chain) inject non-trading rows
into the daily index, forward-filled with plausible asset prices. All shipped
computation paths are correct today (monthly models resample past the injected
rows; daily-unit LBP counts on the #223 `trading_calendar`; Analytics reads
inflation correctly), but two debug/analysis surfaces are silently dangerous, with
three confirmed victims during the #225 PV-parity work (record:
`docs/reference/pv-daily-lookback.md`):

1. `trading_calendar` is only the clean calendar when the model has a daily-unit
   LBP (`_has_daily_lbp` gate). Any ad-hoc daily computation against a
   monthly-gated model silently gets `trading_calendar == full contaminated
   index` and miscounts windows.
2. The `--excel-dump` `prices` tab presents the raw frame. Data extracted from it
   (e.g. custom-series uploads to PortfolioVisualizer) carries 210-427
   forward-filled non-trading rows per ticker.

This change removes both traps: the clean calendar is built for every model, and
the dump's Market Data tabs present the calendar view with the dropped rows on
their own tab. Runtime behavior changes for no model.

## Scope

In scope:
- Ungate `_build_trading_calendar` (every model gets the clean calendar when one
  is determinable; graceful full-index fallback otherwise for non-daily models).
- Retain the `_has_daily_lbp` component of `_pricedata_key` (it remains
  behavior-determining; see Design 2) and document why.
- Filter the four Market Data dump tabs (`prices`, `returns`, `availability`,
  `source_tickers`) to `trading_calendar`; add a `prices_off_calendar` tab holding
  the dropped rows; omit it when empty.
- Tests and doc updates for the above.

Out of scope (explicitly deferred - see Deferred):
- Any change to the `PriceData` contract or the `prices`/`returns`/`availability`
  frames themselves.
- Execution surfaces (`execution_prices`, `native_observations`,
  `terminal_observations`).
- Indicator/Signal/Decision/Allocation/Simulation/Analytics behavior.

## Design

### 1. Ungate `_build_trading_calendar` (market_data.py)

Current behavior (`_build_trading_calendar`, ~line 593): if
`not _has_daily_lbp(model)`, return the full `prices_index` immediately;
otherwise build the clean calendar (union of ranked definers' native dates,
excluding reference tickers and off-calendar chains, intersected with the prices
index; benchmark fallback; else raise `TradingCalendarError`).

New behavior: remove the early return. Every model attempts the clean-calendar
construction. The terminal branch becomes conditional:

- Definer union non-empty -> return it (unchanged).
- Else benchmark fallback if safe and non-empty (unchanged).
- Else: if `_has_daily_lbp(model)`, raise `TradingCalendarError` (unchanged
  message and semantics - a daily-LBP model without a clean calendar is still an
  error); otherwise return the full index (this preserves today's effective
  behavior for e.g. all-off-calendar monthly-source models, which currently get
  the full index from the early return and never consult the calendar).

Notes:
- `_has_daily_lbp` stays; it is now used only for the raise-vs-fallback choice.
- No change to `_calendar_from_tickers`, `_is_safe_calendar_ticker`, or
  `_chain_is_off_calendar`.
- The contract docstring in `contracts.py` for `trading_calendar` currently says
  "Models without an effective daily-unit LBP receive the full price index." That
  sentence changes to state the calendar is always the clean canonical calendar
  when determinable, with full-index fallback only when no safe calendar definer
  exists (non-daily models only). This is a docstring-only touch; `contracts.py`
  gains no fields.

### 2. Cache key (market_data.py) - RETAIN the `_has_daily_lbp` component

`_pricedata_key` (~line 86) includes `_has_daily_lbp(model)`, and it MUST stay
(review #1 blocker). Rationale: the key contains no LBP-config component, so the
boolean can be the only member distinguishing a daily-LBP model from an
otherwise-identical monthly one (the equal-warmup regression at
`tests/market_data/test_market_data.py:1823` constructs exactly this pair). Even
after Design 1, the boolean still controls observable builder behavior: with no
safe calendar definer, the monthly model returns the full-index fallback while
the daily model must raise `TradingCalendarError`. `MarketData.fetch()` returns
a cache hit BEFORE calling `_build_trading_calendar`, so if the boolean were
removed and the monthly model ran first, its fallback PriceData would be cached
and the daily model would silently reuse it instead of raising.

Change here is documentation only: a short comment on the key component stating
it preserves the raise-vs-fallback distinction through the cache. No code
change to `_pricedata_key` or `PriceDataKey`.

### 3. Dump tabs (orchestrator.py, `_collect_debug_sheets`)

Current (~line 1576): `prices`, `returns`, `availability` (as int),
`source_tickers` (when present) are written as the raw frames.

New:
- All four are filtered with `.reindex(prices.trading_calendar)` semantics -
  implement as `.loc[...]` row selection on the calendar (the calendar is a
  subset of the index by construction, so this is pure row filtering, no new
  rows, no refill).
- Amendment (post-implementation code review): the `returns` sheet is
  RECOMPUTED as `pct_change` of the calendar-filtered prices rather than
  row-filtered from `PriceData.returns`. Row-filtering values computed on the
  full index misstates per-day moves for columns whose chain trades
  off-calendar (the retained row would hold a return measured against a
  dropped row); recomputing makes the tab the exact derivative of the `prices`
  tab beside it, matching the Indicator layer's own calendar-based
  computation. Values coincide for on-calendar columns.
- New tab `prices_off_calendar`: the rows of `prices.prices` whose dates are NOT
  in `trading_calendar` (all columns, same column order). This tab is exactly
  the diff between the raw frame and the `prices` tab: it shows the reference
  series' genuine native values and the forward-filled asset copies that were
  removed. Omit the tab when the frame is empty (i.e. calendar == full index),
  matching the existing conditional `source_tickers` pattern.
- No in-sheet annotations or header notes: the dump convention is one raw
  DataFrame per sheet, machine-readable. The tab name is the signal; the docs
  carry the explanation.
- Tabs from other layers are untouched.

### 4. Behavior-change acknowledgment

For models without a daily-unit LBP, `PriceData.trading_calendar` changes value
(full index -> clean calendar). Audit of consumers: the Indicator daily branch
(`lbp.py`, `unit == "D"`) is the only computational consumer and is unreachable
for such models; the dump is the only other consumer after this change. No other
layer reads `trading_calendar` (verify with a repo-wide search during
implementation; if a new consumer appears, stop and flag).

`docs/DECISIONS.md` gets one addendum at close (see Docs) recording both the
ungating and the deliberate deferral of the whole-frame reindex. It narratively
supersedes the #223 entry's gating rationale; the #223 entry is not edited.

## Implementation

Single tier; suggested order: (1) ungate + fallback in `_build_trading_calendar`,
(2) cache-key component comment, (3) dump-tab filtering + new tab, (4) tests,
(5) docs.

## Tests

Adjust existing (tests/market_data/test_market_data.py):
- The direct `_build_trading_calendar` tests at ~1787-1803 pass empty
  `native_indices`; under the new terminal fallback a non-daily model still
  receives the full index there, so those tests keep their full-index
  expectations and only their gate-oriented names/comments change. Do NOT
  invert them to expect a clean calendar; clean-calendar assertions belong to
  the new clean-definer case below.
- The equal-warmup cache regression at ~1823-1851 constructs a daily and a
  monthly model whose only differing key member is the `_has_daily_lbp`
  boolean. Its two cache assertions (key inequality, `first is not second`)
  STAY, because the boolean stays in the key (Design 2). Only the calendar
  expectations change: previously the monthly model's calendar CONTAINED the
  injected date (e.g. 2020-02-01) while the daily model's excluded it; now
  both exclude it and the two calendars are equal.
- The `TradingCalendarError` test (~1784) stays green (daily-LBP model, no safe
  definer, still raises).

New cases:
- Non-daily model, no safe calendar definer (all definers off-calendar, unsafe
  benchmark): `_build_trading_calendar` returns the full index and does NOT
  raise.
- Order-parametrized cache regression (review #1): daily and monthly models
  identical except LBP units, with all-unsafe definers/benchmark, fetched in
  both orders (monthly-first and daily-first). In both orders the monthly model
  succeeds with the full-index fallback and the daily model raises
  `TradingCalendarError`. This is the regression guarding the cache-hit path
  that returns before calendar construction.
- Non-daily model with clean definers: `trading_calendar` contains no weekend
  days and is a strict subset of the prices index when injections exist.
- Dump (tests/test_orchestrator.py, `_collect_debug_sheets`): with a PriceData
  whose index contains off-calendar rows, the `prices`/`returns`/`availability`
  (/`source_tickers` when present) sheets contain exactly the calendar rows;
  `prices_off_calendar` contains exactly the complement rows with identical
  columns; when calendar == index the tab is absent.

Acceptance criteria:
- Full suite green.
- A real CLI run (`tassall TDM --excel-dump`): the dump's `prices` tab contains
  no weekend-dated rows; `prices_off_calendar` is present and contains the
  injected rows; a daily-LBP model run produces byte-identical backtest numbers
  vs main (runtime unchanged).
- CI gate set clean (ruff format/check, mypy, pytest, xenon max-absolute B /
  CC <= 10, pip-audit). Note `_build_trading_calendar` and
  `_collect_debug_sheets` must stay within the xenon complexity budget - the
  added conditionals are small but check before committing.

## Constraints

- `contracts.py` gains no dataclasses or fields (docstring wording only).
- Layer boundaries unchanged: the calendar remains Market Data-owned; the dump
  filtering is presentation of existing surfaces, no computation.
- Registry keys, CLI flags, and INI fields unchanged.
- Runtime results for every model must be identical to main (this is a
  debug/analysis-surface change only).

## Docs

- `docs/layers/market_data.md`: trading-calendar section - remove the gating
  description, document always-build + fallback semantics and the raise
  condition remaining daily-only.
- `docs/USAGE.md`: BOTH `--excel-dump` descriptions (around lines ~136 and ~531)
  - the Market Data tabs present the trading-calendar view;
  `prices_off_calendar` holds the dropped rows; data extracted for external
  tools should come from the `prices` tab (now safe). Keep the two locations
  consistent.
- `docs/DECISIONS.md` (at close, via /close-issue): addendum recording (a) the
  ungating and dump filtering with the #225/#226 rationale, and (b) the
  considered-and-deferred whole-frame reindex of `prices` (why: shipped paths
  correct, M-sized contract change, main beneficiary hypothetical; revisit only
  on a real runtime need).
- `docs/reference/pv-daily-lookback.md`: revise ALL current-behavior claims that
  #226 makes false, keeping historical statements explicitly framed as pre-#226
  (review #1). Specifically: the standing-rules section (~lines 49-55) says the
  dump `prices` tab is unsafe and the calendar is daily-gated - update both
  statements (the tab is safe as of #226; the calendar is always clean when
  determinable); section 5 (~lines 109-124) says a monthly-gated model receives
  the contaminated full index and shows an example whose expected output
  (nonzero weekend count) reverses after #226 - reframe the section as the
  pre-#226 trap, note the example's output changes post-#226, and keep it as
  history; the key-files section (~lines 190-193) again calls the dump `prices`
  tab raw/contaminated - update to the filtered view plus
  `prices_off_calendar`. Do not rewrite the investigation narrative itself;
  only fix statements presented as current behavior.

## Files

- `src/tassall/market_data/market_data.py` - `_build_trading_calendar`;
  `_pricedata_key` gains a comment only (component retained, Design 2)
- `src/tassall/contracts.py` - `PriceData.trading_calendar` docstring wording only
- `src/tassall/orchestrator.py` - `_collect_debug_sheets`
- `tests/market_data/test_market_data.py`, `tests/test_orchestrator.py`
- `docs/layers/market_data.md`, `docs/USAGE.md`,
  `docs/reference/pv-daily-lookback.md`

## Deferred

- Whole-frame reindex of `PriceData.prices` to the trading calendar, with the
  inflation series moved to a separate native-spine surface. Considered during
  /review-issue and deliberately deferred (recorded in #226 and the DECISIONS
  addendum). Do not implement any part of it here.
- Any in-sheet annotation/formatting in the debug dump.
