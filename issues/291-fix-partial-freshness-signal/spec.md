# Partial last-row detection and signal marking (#291)

**Type:** fix - flag a partial terminal data row instead of declaring a signal from it
**Files:** `src/tassall/contracts.py`, `src/tassall/market_data/market_data.py`, `src/tassall/orchestrator.py`, `src/tassall/analytics/analytics.py`, `src/tassall/presentation/excel.py`, tests per layer, `docs/layers/market-data.md`, `docs/layers/analytics.md`, `docs/layers/presentation.md`
**Branch:** fix/partial-freshness-signal  (this PR closes #291)
**Status:** GO v4 (approved for implementation; review #3 GO, docstring nit folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

When a model mixes tickers with same-day data (ETFs) and tickers whose data
arrives later (mutual fund NAVs), a run during the gap window produces a
terminal signal computed from a partial field: the LBP correctly scores stale
tickers as NaN, the Signal layer picks among whatever scored, and the winner
is declared with full confidence. Observed live: MJS-Sixth-Sense-Best on
2026-08-31 at 5:30pm CT declared GLD (rank-sum 2.8 among the 2 fresh ETFs)
while 4 of 6 offensive tickers were awaiting NAVs - funds that regularly
score below 2.8.

The existing trailing-gap machinery misses this because `_after_window_end`
(market_data.py) compares at trading-period granularity: for a monthly model,
a fund ending 08-28 against a horizon of 08-31 is the same month, so no
trailing gap fires. This change closes that intra-period blind spot:

1. Market Data detects a *partial last row* - some ranked-universe tickers
   available on the last canonical trading day, others not - and records it
   as a new `gap_type="partial"` `CoverageGap` on `PriceData.coverage_gaps`.
2. The Orchestrator logs one prominent CLI warning naming the awaited tickers.
3. Analytics marks `CurrentModelSignal` with the awaited tickers.
4. Presentation renders the partial state instead of declaring a pick, and
   highlights the awaited tickers' terminal cells on the signal tabs.

The backtest itself is untouched: all historical periods are correct, and the
Signal, Decision, Simulation, and Allocation layers do not change. The
computational backtest is unchanged; only the forward-looking terminal
presentation and the new warning differ.

## Scope

In scope:
- `partial` gap detection in the Market Data layer (plain and composite fetch
  paths).
- `CoverageGap` docstring extension and a new `CurrentModelSignal.awaiting`
  field (both in `contracts.py` - hard rule, all dataclasses live there).
- CLI warning via the Orchestrator's existing `_log_coverage_gaps` channel.
- Trades tab "Next:" line partial rendering (Bad red).
- Terminal-row highlight for awaited tickers on the Possession Signals,
  Offensive Signals, and Defensive Signals tabs (Neutral yellow `warn_bg`).

Out of scope:
- Any change to Signal / Decision / Simulation / Allocation computation.
- Auto-retry or polling for late NAVs.
- Configurable strictness modes.
- Structural-lag carve-outs (see Deferred).
- Truncating the run to the last complete period (rejected in #291 review:
  discards information the user already has).

## Design

### Detection (Market Data layer)

New module-level helper in `src/tassall/market_data/market_data.py`:

```
def _detect_partial_last_row(
    availability: pd.DataFrame,
    trading_calendar: pd.DatetimeIndex,
    configs: list[TickerConfig],
    model: Model,
    exclude: AbstractSet[str] = frozenset(),
) -> list[CoverageGap]
```

(`AbstractSet` from `collections.abc` - a mutable `set[str]` annotation with
a `frozenset` default fails the strict mypy gate.)

Semantics, in order:

1. **Anchor row**: the latest `trading_calendar` entry present in
   `availability.index`. `trading_calendar` is the Market-Data-owned canonical
   trading day set (#223); anchoring there (never the raw outer-join index)
   keeps off-calendar rows (FRED holiday rows etc.) from being the comparison
   row. If the intersection is empty, return `[]`.
2. **Candidates**: `_checked_role_tickers(model)` intersected with
   `availability.columns`, minus `exclude` (used by the composite path to skip
   synthetic MODEL columns, whose sparse availability is structural, not
   missing data). This is the ranked union (traded list + three universe
   lists); benchmark, risk-free, and inflation reference are excluded by
   `_checked_role_tickers` already.
3. **Config-intended absence**: drop candidates whose `valid_to` is before the
   anchor date or whose `valid_from` is after it - their `availability=False`
   on the anchor row is configuration, not missing data. (`configs` is the
   same `all_configs` list the availability mask was built from.) Duplicate
   ticker configs are resolved with the IDENTICAL last-entry-wins
   `config_by_ticker` mapping `_build_availability_mask` uses - this is
   normative, not incidental; a focused test pins it.
4. **Bounded slice**: all availability reads below use the
   simulation-and-anchor-bounded slice `availability.loc[model.start_date :
   anchor]`. The passed frame includes warmup rows and may include outer-join
   rows after the anchor; neither may influence data bounds or
   classification (a post-anchor off-calendar row must not distort
   `data_end`, and warmup rows must not pull `data_start` before
   `model.start_date` - the `CoverageGap` contract bounds dates to the
   simulation window).
5. **Split test**: partition the candidates by their availability value on
   the anchor row. A config-active candidate with NO `True` row anywhere in
   the bounded slice belongs to the stale partition (it is certainly not
   fresh; the price-based `_check_coverage` does not reliably own this case
   because it reads raw `prices`, not `availability` - a `valid_from` inside
   the anchor period can leave raw rows visible to the trailing check while
   the availability surface is empty). If either partition is empty (all
   fresh, or all stale - e.g. a pre-open run where nothing has today's row),
   return `[]`. The split is what distinguishes a partial field from a
   uniformly-lagged one.
6. **Trailing dedupe**: among the stale partition, skip any ticker that
   already carries a `trailing` gap in this fetch's `coverage_gaps` (its data
   ended in an earlier period, or it has no valid price rows in-window; the
   existing, stronger warning owns it).
7. **Emit**: for each remaining stale ticker, one
   `CoverageGap(ticker=t, gap_type="partial", data_start=<first True
   availability date in the bounded slice>, data_end=<last True availability
   date in the bounded slice>, window_start=model.start_date,
   window_end=<anchor date>)`. Emitted bounds live WHOLLY inside the bounded
   slice - never read the full passed frame for them (a warmup-only or
   post-anchor row would put `data_start` before `window_start` or
   `data_end` after `window_end`, violating the `CoverageGap` contract and
   step 4). A no-`True`-row ticker (step 5) therefore uses the explicit
   in-bounds fallback `data_start = data_end = model.start_date`; the
   full-frame no-valid-rows convention `_check_coverage` applies to trailing
   gaps is deliberately NOT borrowed here.

Call sites (both, mirroring how trailing gaps are emitted today):

- **Plain path** `fetch()`: after `_check_coverage` (currently line ~291),
  gated on the same `_emit_coverage` flag (the composite inner fetch passes
  `_emit_coverage=False` so the composite level owns emission):
  `coverage_gaps += _detect_partial_last_row(availability, trading_calendar,
  all_configs, model)`.
- **Composite path** `fetch_composite()` assembly: after
  `_emit_trailing_gaps` (currently line ~403), with
  `exclude=set(synthetic MODEL column names)` (the keys of `clamped_live`)
  and the composite `availability` / `real.trading_calendar`. Real ranked
  columns still get detection (a model run through the composite path because
  of a MODEL benchmark, per #258, must not lose it); synthetic constituents
  are covered by their own constituent runs - on a cache MISS via
  `_run_loaded_model`'s `_log_coverage_gaps` call, and on a cache HIT via
  the Orchestrator replay below.

The step-6 dedupe implies the helper runs after trailing gaps exist; pass the
current gap list (or the set of trailing-gapped tickers) as an argument -
implementer's choice of signature detail, behavior as specced.

Ordering: partial records are appended in `_checked_role_tickers` first-
occurrence order among themselves. The combined `coverage_gaps` list is NOT
guaranteed to follow configured order across gap types (`_check_coverage`
iterates tickers sorted); consumers must not assume a global ordering.

### Contracts (`src/tassall/contracts.py`)

- `CoverageGap` docstring gains the fourth `gap_type` value:
  `"partial"` - ticker missing on the last canonical trading row while ranked
  peers have it (intra-period freshness gap; #291). Field reuse: `data_end` =
  the ticker's last available date within `[window_start, window_end]`,
  `window_end` = the anchor date; the docstring must also state the
  zero-`True` fallback exception (`data_start = data_end = window_start` when
  the ticker has no available row in that slice) so the documented field
  semantics stay exact. The `gap_type` string stays a plain `str` as today -
  no enum.
- `CurrentModelSignal` gains one field:
  `awaiting: list[str] = field(default_factory=list)` - ranked tickers with a
  `partial` gap at the terminal row; empty list = complete field. Docstring
  states that a non-empty list means the terminal stance/selection was
  computed from a partial field and Presentation must not present
  `selected_asset` as the pick. `selected_asset` itself is left as computed
  (the partial-field winner) so the score context stays truthful.

### Orchestrator CLI warning (`src/tassall/orchestrator.py`)

Two changes:

1. **Cache-hit replay**: `_constituent_result`'s cache-hit path (currently
   lines ~680-682) calls
   `self._log_coverage_gaps(cached[1].price_data, f"{label} / {reference}")`
   before returning, so a second parent (or a repeated run spec) sharing a
   cached constituent still surfaces that constituent's trailing AND partial
   warnings under the requesting parent's label - matching the cache-miss
   path, where `_run_loaded_model` logs under the same
   `"{label} / {reference}"` label. Without this, cached constituents lose
   their warnings entirely for every parent after the first.

2. **Partial aggregation**: `_log_coverage_gaps` keeps its per-gap trailing
   loop unchanged, then aggregates partial gaps into ONE warning per model
   (they share `window_end`):

```
[<label>] PARTIAL DATA (last row <window_end>): awaiting <t1, t2, ...> -
current signal computed from a partial field
```

Ticker order = first-occurrence order from the gap list (which follows
`_checked_role_tickers` order). No warning when there are no partial gaps.

### Analytics (`src/tassall/analytics/analytics.py`)

`_build_current_model_signal` reads
`result.price_data.coverage_gaps`, collects
`[g.ticker for g in gaps if g.gap_type == "partial"]` in order, and passes it
as `awaiting`. No other analytics change; context tables are built exactly as
today (awaited tickers have NaN terminal scores and are already absent from
the tables).

### Presentation (`src/tassall/presentation/excel.py`)

All rendering reads precomputed state; zero computation beyond filtering the
gap list, which matches the existing precedent (the Start-Date highlight
already styles off `coverage_gaps`, see `_start_date_style` region ~line
1848).

- **New style**: `s["bad_bold"] = _fmt(bold=True, bg_color=_CLR_BAD_BG,
  font_color=_CLR_BAD_TEXT)` - Excel's built-in Bad red, distinct from the
  pale selected gold (`_CLR_SELECTED_BG`) and from Neutral yellow `warn_bg`,
  per the palette-block conventions (colors only from the palette block;
  same-value constants never merged).
- **Trades tab** (`_write_current_model_signal`): when `signal.awaiting` is
  non-empty, the Next line becomes
  `Next: <stance> - PARTIAL DATA (awaiting: <t1, t2, ...>)` written with
  `bad_bold`, and the selected asset is not named on that line. When empty,
  the line renders exactly as today (`styles["bold"]`). The score context
  tables below are unchanged in both cases - the fresh tickers' scores and
  the partial-field leader remain visible as context, without being declared
  the pick.
- **Signal tabs**: `write_possession_signals_sheet` and
  `write_role_signals_sheet` derive the awaited set from
  `result.price_data.coverage_gaps` (`gap_type == "partial"`) - they already
  receive `result`, no signature change. On the LAST data row only, each
  awaited ticker's score cell (the per-ticker LBP score columns; awaited
  tickers' cells are blank there today) is written with `warn_bg` so the
  blank is visibly explained. Possession Signal / Asset Signal columns and
  all other rows are untouched. Tabs whose universe contains no awaited
  ticker are untouched. The `warn_bg` fill must not disturb the existing
  conditional formats (the CF ranges stay as they are; only the cell format
  of the blank terminal cells changes).
- **No other Excel surface changes** - no Read Me text change, no Model tab
  change (agreed "minimal" in #291 review).

TAA-only note: ASSET/PORTFOLIO models have no trades report, so no Next-line
marking; the presenter still creates the three signal worksheets for them,
but as "data not available" placeholder sheets with no score cells to mark.
The practical result is detection + CLI warning only, which is correct -
their ranked `model.tickers` still get the partial check.

## Implementation

Single tier, one commit stream on `fix/partial-freshness-signal`. Suggested
order (each step keeps the suite green):

1. `contracts.py` - docstring + `awaiting` field.
2. `market_data.py` - `_detect_partial_last_row` + both call sites + tests.
3. `orchestrator.py` - warning aggregation + cache-hit replay + tests.
4. `analytics.py` - `awaiting` population + tests.
5. `excel.py` - style, Next line, signal-tab terminal highlight + tests.
6. Layer docs (see Docs).

## Tests

Per `docs/AGENTS.md` -> Testing Conventions; new cases live beside their
layers (`tests/market_data/`, `tests/test_orchestrator.py`,
`tests/analytics/`, `tests/presentation/`).

Market Data (`_detect_partial_last_row` unit tests + fetch-path integration):
1. Split field (some ranked tickers False on anchor row, others True) emits
   one `partial` gap per stale ticker with correct `data_end` / `window_end`.
2. All-fresh last row emits nothing.
3. All-stale last row emits nothing (uniform lag is not a split).
4. A ticker retired via `valid_to` before the anchor date is not flagged
   (config-intended absence).
5. A ticker with a `valid_from` after the anchor date is not flagged.
6. A non-ranked column (benchmark/risk-free) is never flagged even when
   stale.
7. A ticker already carrying a `trailing` gap is not double-flagged.
8. Anchor row is the last `trading_calendar` row, not the last outer-join
   row (an off-calendar trailing row must not become the comparison row),
   AND a post-anchor outer-join row can distort neither `data_end` nor the
   no-data classification; warmup rows cannot pull `data_start` before
   `model.start_date` (the bounded-slice rule, step 4).
9. Composite path: synthetic MODEL columns are excluded; a stale real ranked
   ticker still fires.
10. Inner composite real fetch (`_emit_coverage=False`) emits no partial
    gaps of its own.
11. No-availability escape regression (review #1 blocker): a monthly-model
    ticker with raw price rows in the anchor month but a `valid_from` on or
    before the anchor that leaves it zero `True` availability rows in the
    bounded slice is flagged as `partial` (stale partition) with the
    in-bounds fallback bounds `data_start = data_end = model.start_date` -
    it must not silently escape both gap types, and its emitted bounds must
    stay inside `[model.start_date, anchor]` even when its only availability
    rows are warmup-only or post-anchor. Weekly analogue included.
12. Duplicate ticker configs (same ticker under different sources): the
    helper's `valid_from`/`valid_to` re-derivation follows the same
    last-entry-wins mapping as `_build_availability_mask` (pin with a
    two-config fixture whose entries disagree).

Orchestrator:
13. One aggregated `PARTIAL DATA` warning naming all awaited tickers in
    order; no warning when no partial gaps.
14. Cache-hit replay: two parents sharing a constituent (same file, section,
    window, catalog scope) both get the constituent's coverage warnings,
    each under its own `"{label} / {reference}"` label; the second is served
    from the cache.

Analytics:
15. `CurrentModelSignal.awaiting` lists the partial-gap tickers in order;
    empty when there are none; `selected_asset` still carries the
    partial-field winner.

Presentation:
16. Trades tab: with `awaiting` non-empty, the Next line reads
    `Next: <stance> - PARTIAL DATA (awaiting: ...)`, uses the Bad-palette
    style, and does not contain the selected asset; with `awaiting` empty
    the line's text and style are unchanged from today's.
17. Signal tabs: covers all three tables (Possession, Offensive, Defensive)
    and both LBP modes - PERF (sign CF present) and RANK (no sign CF).
    Awaited tickers' last-row score cells carry `warn_bg`; other cells/rows
    unchanged; table refs and conditional-format ranges are unchanged; no
    cell changes at all when there are no partial gaps.

Acceptance criteria:
- Full suite green (`python -m pytest tests/`).
- A real CLI run reproducing the observed shape (mixed ETF + mutual fund
  model run during the NAV gap, or a fixture equivalent) shows the warning,
  the partial Next line, and the terminal highlights.
- Complete-last-row regression is asserted SEMANTICALLY, not byte-wise
  (registering a new workbook format and XLSX package metadata make byte
  comparison unusable): the computational backtest (frames, metrics, trades)
  is unchanged, and Excel output preserves values, formulas, cell formats,
  table refs, and conditional-format ranges. Existing tests stay untouched
  except where they assert the new field's default.

## Constraints

- `shift(1)`, warmup truncation, resampling ownership, and every other
  layer-boundary hard rule in CLAUDE.md are untouched.
- All dataclass changes in `contracts.py` only.
- Presentation performs no computation beyond reading precomputed fields and
  filtering the gap list (existing precedent).
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 - keep
  `_detect_partial_last_row` decomposed if needed.
- No em-dashes in any prose, log format, or comment - plain hyphens.
- Colors only via the palette-block constants; do not merge same-value
  constants.

## Docs

On close (same session as the code change):
- `docs/layers/market-data.md` - partial gap type, detection semantics, both
  emission sites.
- `docs/layers/analytics.md` - `CurrentModelSignal.awaiting`.
- `docs/layers/presentation.md` - partial Next-line rendering + signal-tab
  terminal highlight.
- Decision-log entry in `docs/decisions/2026-08.md` (or the current shard at
  close time) + its `docs/DECISIONS.md` index line: partial-last-row
  detection, the split rule, and the rejected alternatives (truncation;
  Signal-layer withholding). Supersedes nothing; narrative may reference the
  trailing-gap entry lineage (#216).

## Files

- `src/tassall/contracts.py`
- `src/tassall/market_data/market_data.py`
- `src/tassall/orchestrator.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/excel.py`
- `tests/market_data/*` (new/extended module for partial detection)
- `tests/test_orchestrator.py`
- `tests/analytics/*`
- `tests/presentation/*`
- `docs/layers/market-data.md`, `docs/layers/analytics.md`,
  `docs/layers/presentation.md`, `docs/decisions/2026-08.md`,
  `docs/DECISIONS.md`

## Deferred

- Structural-lag carve-out for a lagged ticker inside a ranked universe: no
  engine or lab config has one today (FRED appears only as BIL's pre-2007
  backfill tail, the inflation reference, and `off_calendar_sources`). If one
  ever joins a ranked universe, the partial warning firing on it is
  informative, and a carve-out can be designed against a real case.
- Configurable strictness (e.g. fail-fast on partial): flagged-but-kept runs
  are the desired behavior.
- Read Me tab text about the partial marking.
- Auto-retry / NAV polling.
