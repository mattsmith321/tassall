# Worst drawdowns, rolling returns and up/down markets in the published reports (#347)

**Type:** feat - Analytics computes three report figures and the static site
shows them
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`, tests, docs (see Docs)
**Prerequisite:** #346 (merged, PR #348, main `caeddab`)
**Branch:** feat/report-drawdowns-rolling  (this PR closes #347)
**Status:** GO v3 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The published HTML reports (`tassall --publish`, #346) lack three sections that
PortfolioVisualizer shows and that the owner's prototype had:

- a table of the worst drawdown episodes, for the model and for its benchmark;
- rolling returns: a summary table and two charts, for the model and its
  benchmark;
- an up-and-down-market table: how the model did when its benchmark rose and
  when it fell.

The prototype worked these out in the browser. Presentation does zero
computation, so #346 shipped without them. This change makes Analytics compute
all three, carries them on `MetricsResult`, and switches the matching sections
on in the report page.

Nothing else changes. Every existing metric, workbook, console output and
summary record is identical.

## Scope

In scope:

- Three new contracts and three new `MetricsResult` fields (D1).
- The three calculations in Analytics, for the model and its benchmark (D2-D5).
- The report page: payload additions in `web.py`, and the Drawdowns, Rolling
  Returns and Active Returns tabs in `site.js` (D6, D7).
- Tests and docs.

Out of scope (see Deferred): the Excel workbook; rolling returns for weekly and
daily models; a running total of active return; changing how the engine
measures drawdowns; changing the existing `max_drawdown_start`,
`max_drawdown_end` or `max_drawdown_duration` fields; any other report section.

## Design

All decisions below are owner-approved (issue #347, reviewed 2026-12-14).

### D1. Contracts

All in `src/tassall/contracts.py`, placed before `MetricsResult`.

```python
@dataclass(frozen=True)
class DrawdownEpisode:
    """One fall from a high to its recovery (or to the end of the run)."""

    rank: int                      # 1 = deepest
    start: date                    # first period below the previous high
    trough: date                   # period of the deepest fall
    recovery: date | None          # first period back at the high; None if not recovered
    depth: float                   # drawdown at the trough, negative
    length: int                    # periods, start through trough
    recovery_periods: int | None   # periods after the trough through recovery; None if not recovered
    underwater: int                # periods, start through recovery, or through the last period


@dataclass(frozen=True, eq=False)
class RollingReturnWindow:
    """Annualized rolling returns for one window length."""

    years: int
    average: float
    high: float
    low: float
    series: pd.Series              # period date -> annualized return, one value per full window


@dataclass(frozen=True)
class UpDownMarketRow:
    """Model against benchmark over one group of shared periods."""

    market: str                    # "up", "down" or "all"
    periods: int
    periods_ahead: int
    share_ahead: float | None      # periods_ahead / periods; None when periods is 0
    average_active_return: float | None   # mean active return; None when periods is 0
```

`RollingReturnWindow` is `eq=False` because it holds a `pd.Series`, whose
generated equality would raise.

`MetricsResult` gains three defaulted fields, placed **last**, after
`benchmark_metrics`, so no existing construction changes and
`benchmark_metrics` keeps its positional slot:

```python
    # Report figures (#347). Filled on the top-level model result and on its
    # benchmark result only; None on universe and asset results.
    drawdown_episodes: tuple[DrawdownEpisode, ...] | None = None
    rolling_returns: tuple[RollingReturnWindow, ...] | None = None
    up_down_markets: tuple[UpDownMarketRow, ...] | None = None
```

What each field holds:

| Field | Model result | Benchmark result | Universe / asset results |
|-------|--------------|------------------|--------------------------|
| `drawdown_episodes` | up to 10 episodes; `()` when there are none | same | `None` |
| `rolling_returns` | monthly model: one entry per window that fits, `()` when none fits; any other frequency: `None` | same rule, from the benchmark's own periods | `None` |
| `up_down_markets` | three rows (up, down, all) | `None` | `None` |

On every successful top-level run the model result has three rows and a
non-None `active_period_returns`: both come from the same shared frame (D5),
and `compute()` cannot finish when that frame is empty (see D5).

`MetricsResult` is never sent between processes (batch workers return only
`RunSummaryRecord`), so the new fields add nothing to worker results.

### D2. Where Analytics computes them

In `src/tassall/analytics/analytics.py`, as module-level private functions in
the file's existing style ("Internal helpers - module-level functions for
testability"):

- `_compute_drawdown_episodes(portfolio_value) -> tuple[DrawdownEpisode, ...]`
- `_compute_rolling_returns(period_returns) -> tuple[RollingReturnWindow, ...]`
- `_compute_up_down_markets(common) -> tuple[UpDownMarketRow, ...] | None`

`AnalyticsLayer.compute()` is at cyclomatic complexity 9 today (the limit is
10). It gains **one** unconditional call, placed straight after
`metrics.benchmark_metrics = bm_metrics`, to a new helper (suggested
`_attach_report_figures`) that takes what `compute()` already has in scope and
sets the fields:

| Field | Input series |
|-------|--------------|
| `metrics.drawdown_episodes` | `result.portfolio_value` |
| `bm_metrics.drawdown_episodes` | `bm_portfolio_value` (the benchmark balance over its valid return periods) |
| `metrics.rolling_returns` | `result.period_returns`, only when `model.trading_frequency == "ME"` |
| `bm_metrics.rolling_returns` | `bm_valid_returns`, only when `model.trading_frequency == "ME"` |
| `metrics.up_down_markets` | `_align_benchmark_frame(result.period_returns, bm_period_returns, rf_returns)` |

`_compute_metrics` is **not** changed. It is also called for every universe and
every asset, and those results must keep all three fields `None` so a large
universe does not multiply the work.

The figures are computed on every run, with no switch. A prototype of all
three measured about 1 millisecond per monthly run and about 4 milliseconds per
daily run (31 years, model and benchmark together), against runs that take
hundreds of milliseconds.

No new dependency. The functions use pandas and numpy as the rest of the file
does.

### D3. Drawdown episodes

**The drawdown series is the engine's existing one:**
`_compute_drawdown_series(portfolio_value)`, that is
`(value - running high) / running high`, where the running high is the highest
period-end balance so far. The starting balance is **not** counted as a high.
This is a deliberate owner decision: the table must agree with the Max Drawdown
figure and the drawdown chart on the same page, and how the engine measures
drawdowns is not changed here. A loss in the very first period is therefore not
an episode (that lower balance is the first high).

Definitions:

- **Episode:** a maximal run of consecutive periods whose drawdown is below
  zero. A dip inside a larger fall that has not recovered is part of that
  larger episode.
- **Start:** the first period of the run.
- **Trough:** the period in the run with the lowest drawdown. On an exact tie,
  the earliest.
- **Depth:** the drawdown at the trough (negative).
- **Recovery:** the first period after the run, which is the first period back
  at or above the previous high (drawdown of zero). `None` when the run reaches
  the last period of the series.
- **Length:** the number of periods from start through trough, both counted.
- **Recovery periods:** the number of periods after the trough through the
  recovery period, the recovery period counted. `None` when not recovered.
- **Underwater:** start through recovery, both counted, which equals
  `length + recovery_periods`. When not recovered: start through the last
  period of the series, both counted.

Worked check against a known case, monthly `SPY` from 1998: start November
2007, trough February 2009, recovery March 2012. Length 16, recovery periods
37, underwater 53. These match the engine's current Max Drawdown rows for that
series (start 2007-11-30, end 2009-02-28, duration 53). They are expected to
read "1 year 4 months", "3 years 1 month" and "4 years 5 months" in
PortfolioVisualizer's table for the same series; the acceptance comparison
confirms that.

**Order and count:** deepest first; on an exact tie in depth, the earlier start
first. Keep the first ten. `rank` is the 1-based position in that order. A
series with fewer than ten episodes returns what it has; a series with none
returns `()`.

**Agreement with the existing fields.** For a non-empty episode list, the top
episode's `depth` equals `max_drawdown` and its `trough` equals
`max_drawdown_end`, always: deepest-first ordering with the earliest start and
the earliest trough on ties picks the same minimum and the same first date as
the existing helpers.

`start` equals `max_drawdown_start` and `underwater` equals
`max_drawdown_duration` in every ordinary case. This was checked on all 21
model and benchmark series of the engine example catalog: all agree. They can
differ in two separate cases, which this issue does **not** change. Both need
a balance that exactly equals an earlier high.

- **Start, when the peak value occurred earlier.**
  `_compute_max_drawdown_start` takes the period after the *first* occurrence
  of the peak value before the trough. If that value was also reached earlier
  (a flat period at the high, or a smaller dip that recovered exactly to it),
  the existing field points at that earlier period, while the episode starts
  at the first period of its own run. Fixtures (period-end balances):
  - `[100, 100, 80, 120]`: existing start is period 2 (the flat period);
    the episode starts at period 3.
  - `[100, 90, 100, 80, 120]`: existing start is period 2 (inside the earlier
    dip) and existing duration is 4; the top episode starts at period 4, with
    length 1, recovery periods 1 and underwater 2.
- **Duration, when the recovery lands exactly on the old high.**
  `_compute_max_drawdown_duration` ends at the first balance strictly *above*
  the old high, while an episode ends at the first balance at or above it.
  This is independent of the start case and happens with a unique high.
  Fixture: `[100, 80, 100, 101]`: existing duration is 3; the episode starts
  and bottoms at period 2, recovers at period 3, with length 1, recovery
  periods 1 and underwater 2. (When the exact recovery is the last
  observation, as in `[100, 80, 100]`, both give 2.)

The three existing fields and their helpers stay exactly as they are (see
Deferred). The fixtures above are pinned in the tests, with the existing
helpers' values and the episode values both asserted.

Frequency: works for every trading frequency. All lengths are counts of the
model's own periods.

### D4. Rolling returns

**Monthly models only:** computed when `model.trading_frequency == "ME"`, for
the model and its benchmark. For every other frequency the field stays `None`.
`"ME"` is the same test the report page and the trade log use for a monthly
model. `"MS"` is **not** eligible, even though Analytics annualizes it at 12
periods a year.

**Windows:** 1, 3, 5, 7, 10 and 15 years, a module constant. A window of `Y`
years is `n = 12 * Y` periods.

**Series.** Given the period returns `r[0..N-1]` in order, the rolling value at
period `t` (for `t >= n - 1`) is

```
growth = (1 + r[t-n+1]) * ... * (1 + r[t])
value  = growth ** (1 / Y) - 1
```

This is the same as the balance at `t` over the balance `n` periods earlier,
where the balance before the first period is the starting balance. So the
first full window ends at period `n` (1-based) and its base is the starting
balance. The series is indexed by the period dates of the input and has
`N - n + 1` values. Periods before the first full window are not in the series.

- A window is included only when `N >= n`. A run of exactly `n` periods has
  one value.
- `average`, `high` and `low` are the mean, maximum and minimum of that series.
- The benchmark is windowed over its own valid return periods
  (`bm_valid_returns`), from its own first period.
- A final period that covers only part of a month counts as one period, as it
  does in the engine's CAGR. This is a deliberate owner decision; it keeps the
  rolling figures consistent with the period table and with CAGR.

The implementation may work from the balance series or from the returns; the
results must agree to floating-point tolerance with the formula above.

### D5. Up and down markets

Input: the shared-observation frame
`_align_benchmark_frame(result.period_returns, bm_period_returns, rf_returns)`
(columns `portfolio`, `benchmark`, `risk_free`; rows where all three are
present). This is the frame `active_period_returns` is built from, so
`portfolio - benchmark` equals `metrics.active_period_returns` row for row.

- **Empty frame:** the helper returns `None`, the same case in which
  `_compute_active_series(False, ...)` returns `(None, None)`. No successful
  top-level run reaches it today: with no valid benchmark return,
  `compute()` raises `IndexError` at `bm_portfolio_value.iloc[0]` before any
  metrics result exists. That existing behaviour is not changed here, so the
  empty case is tested on the helpers, not through `compute()`.
- **Up period:** `benchmark >= 0`. **Down period:** `benchmark < 0`.
- **Ahead:** `portfolio - benchmark > 0`. A tie is not ahead.
- Three rows, in this order: `"up"`, `"down"`, `"all"`.
  - `periods`: rows in the group.
  - `periods_ahead`: rows in the group that are ahead.
  - `share_ahead`: `periods_ahead / periods`, or `None` when `periods` is 0.
  - `average_active_return`: the mean of `portfolio - benchmark` over the
    group, or `None` when `periods` is 0.

Works for every trading frequency. An `ASSET` model that is its own benchmark
gets rows of zeros ahead; the page does not show them, because such a model is
not "compared" (D6).

PortfolioVisualizer's extra split of the average into periods ahead and periods
behind is deliberately left out.

### D6. Report payload (`web.py`)

`_report_results` is at cyclomatic complexity 10, the limit. It gains **no**
branch: the new payload parts are built by new helper functions and added to
the `data` dict as plain entries.

New keys under `results`:

```
drawdowns: {
  model: [ {rank, start, trough, recovery, depth, length, recovery_periods, underwater}, ... ],
  bench: [ ... ] or null
}
rolling: {
  windows: [ {years, model: {average, high, low}, bench: {average, high, low} or null}, ... ],
  charts:  [ {years, model: [[date, value], ...], bench: [[date, value], ...] or null}, ... ]
} or null
updown: [ {market, periods, periods_ahead, share_ahead, average_active_return}, ... ] or null
```

Rules:

- "Compared" keeps its #346 meaning (`_compared(model, metrics)`). When not
  compared, `drawdowns.bench` is `null`, every `bench` inside `rolling` is
  `null`, and `updown` is `null`.
- `drawdowns.model` is the model's episodes in rank order. It is an empty list
  when there are none **and when the field is `None`** (a `MetricsResult`
  built without the new fields, as existing test fixtures do). The same holds
  for `drawdowns.bench` on a compared model. Field values are copied from the
  contract unchanged.
- `rolling` is `null` when the model's `rolling_returns` is `None` or empty.
  Otherwise `windows` has one row per **model** window, in ascending years. A
  row's `bench` is the benchmark window with the same `years`, or `null` when
  the benchmark has none (or the model is not compared). A window only the
  benchmark has is not shown.
- `rolling.charts` has an entry for 3 years and for 5 years, each only when the
  model has that window. Each series is a list of `[date, value]` pairs with
  the values taken from the contract series unchanged.
- **One date key.** The chart's date axis is the period rows' `d` values,
  which `_periods` makes with `pd.Timestamp(label).date()` and which reach the
  page as date-only strings (`"1998-01-31"`). A timestamp passed straight to
  `_normalize` becomes `"1998-01-31T00:00:00"` and would match nothing. Every
  rolling pair's date is therefore converted with the same
  `pd.Timestamp(label).date()` before it enters the payload, so a pair's date
  string equals the `d` string of its period row exactly.
- `updown` is the three rows unchanged.
- Everything passes through the existing `_normalize`, so dates become ISO
  strings and missing values become `null`.

`web.py` computes nothing here. It copies contract values and matches a model
window to a benchmark window by its `years` value. Matching by `years` and
matching a point to a period by date are arrangement, not calculation.

### D7. Report page (`site.js`)

The display rule of #346 still holds: the page arranges, formats, colours and
scales, and nothing else. Averages, highs, lows, ranks, counts and shares all
come from the payload. Two things are explicitly formatting and allowed:

- **Wording a period count.** For a monthly model a count of periods is worded
  as years and months ("16" reads "1 year 4 months", "12" reads "1 year", "5"
  reads "5 months"), using the whole-number quotient and remainder by 12. For a
  weekly model it reads "N weeks", for a daily model "N days", otherwise
  "N periods". Singular forms for a count of one.
- **Placing a rolling series on the chart's date axis.** A chart point is
  matched to a period by its date, never by position. A period with no value
  is a gap.

**A lone point must be visible.** The existing line helper draws a point that
has no neighbour (a series with one value, or a value between two gaps) as a
move-only path, which shows nothing until the pointer is over it. A rolling
series with exactly one full window is such a case. The helper is changed so
an isolated point is drawn as a visible dot in the series colour. "Plottable"
means what the helper already means by it: a finite number, and above zero on
a logarithmic axis. The same test is used for the point and for its two
neighbours, so a continuous line draws exactly as it does today and an
isolated value appears at the coordinates it already has. This applies to
every line chart that uses the helper.

**Drawdowns tab** (exists today with the chart only): after the chart, a card
"Worst drawdowns for <model title>", then a card "Worst drawdowns for
<benchmark>" when `drawdowns.bench` is not null. A table with no episodes is
omitted. Columns:

| Column | Value |
|--------|-------|
| Rank | `rank` |
| Start | `start` |
| Low point | `trough` |
| Length | `length`, worded |
| Recovered by | `recovery`, or "not yet" when null |
| Recovery time | `recovery_periods`, worded; blank when null |
| Underwater | `underwater`, worded |
| Drawdown | `depth` as a percentage, two decimals |

Dates in these tables: a monthly model shows month and year ("Nov 2007"); any
other frequency shows the full date.

**Rolling Returns tab** (new), placed after Drawdowns and before Model Trades.
It appears only when `rolling` is not null. Content, in order:

1. A card "Rolling returns summary" with the sub-line "Annualized return over
   every stretch of the given length." and a table: Roll period ("1 year",
   "3 years"), then average, high and low for the model, then average, high and
   low for the benchmark when the model is compared. A benchmark cell is blank
   when that row's `bench` is null. Percentages, two decimals.
2. For each entry of `rolling.charts`: a line chart "Annualized rolling
   return - N years" with the model series and, when present, the benchmark
   series, on the report's period dates.

The tab's URL fragment is `#rolling`. The tab order becomes: Summary, Active
Returns, Metrics, Annual Returns, period returns, Drawdowns, Rolling Returns,
Model Trades, Settings.

**Active Returns tab** (exists today): between the annual active return chart
and the year table, a card "Up and down markets" when `updown` is not null,
with the sub-line "How the model did in <unit>s when <benchmark> rose and when
it fell." Rows labelled "<benchmark> up", "<benchmark> down" and "All".
Columns: the period unit as a heading ("Months", "Weeks", "Days", "Periods")
showing `periods`; "Model ahead" showing `periods_ahead`; "Share ahead" showing
`share_ahead` as a whole percentage; "Average active return" showing
`average_active_return` as a percentage, two decimals. A null cell is blank.

There is no running total of active return anywhere. The prototype's notes that
said a figure was "worked out in this page" are not carried over.

Layout, classes and chart helpers follow what `site.js` already has. The
prototype's versions of these sections are in
`issues/346-feat-publish-html-site/prototype/site.js` and are a layout
reference only; its calculations (`episodes`, `roll`, `stat`, the up/down
loop, the cumulative sum) are not ported.

Every string and number still reaches the page as text (`textContent`), as in
#346. No network reference is added.

## Implementation

One commit per tier, suite green after each:

1. **Contracts and Analytics.** The three contracts, the three fields, the
   three functions, the single call from `compute()`, and their tests.
2. **Report page.** The payload additions in `web.py`, the `site.js` changes,
   and their tests.
3. **Docs.**

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. Analytics tests go in
`tests/analytics/test_analytics.py`; page tests in
`tests/presentation/test_web.py`. Page tests read the embedded JSON back out of
the written HTML; they do not execute JavaScript.

Drawdown episodes (small hand-made balance series with every expected value
written out):

- A series with three separate recovered episodes: starts, troughs, recoveries,
  depths and the three lengths of each; ranks in depth order.
- A dip inside a larger unrecovered fall is one episode, not two.
- An episode still below its high at the end: `recovery` and
  `recovery_periods` are `None`, and `underwater` counts through the last
  period.
- An episode whose trough is the last period.
- An exact tie in depth between two episodes: the earlier start ranks first.
  An exact tie for the lowest value inside one episode: the earlier period is
  the trough.
- A series that only rises returns `()`.
- More than ten episodes: exactly ten are kept, the deepest ten.
- A first-period loss followed by gains is not an episode (the starting balance
  is not a high).
- A balance that returns exactly to its previous high ends the episode at that
  period.
- For a fixture run through `AnalyticsLayer.compute()`: the top episode's depth
  equals `max_drawdown` and its trough equals `max_drawdown_end`; with a
  fixture in which no balance exactly equals an earlier high, its start equals
  `max_drawdown_start` and its underwater count equals
  `max_drawdown_duration`.
- The four D3 fixtures (`[100, 100, 80, 120]`, `[100, 90, 100, 80, 120]`,
  `[100, 80, 100, 101]`, `[100, 80, 100]`): the existing helpers' start and
  duration and the episode's start, length, recovery periods and underwater
  are each asserted with the values D3 states, so both the unchanged helper
  behaviour and the two exceptions are pinned.
- A weekly fixture produces episodes with lengths in weeks (period counts).

Rolling returns:

- A constant monthly return `r` over 40 periods: the 1-year and 3-year windows
  exist, the 5-year window does not, and every value equals
  `(1 + r) ** 12 - 1`; average, high and low all equal it.
- A hand-made 14-period series whose returns give three **distinct** 12-period
  products (so a swapped high and low would fail): the
  1-year series has three values, each checked against the product of its
  twelve growth factors; the first value equals the balance at period 12 over
  the starting balance, minus one; and `average`, `high` and `low` equal the
  mean, maximum and minimum of those three values.
- A long fixture (at least 180 periods): all six windows are present, in
  ascending years, including 15 years, and the 15-year series has
  `N - 180 + 1` values.
- A run of exactly 12 periods has a 1-year window with one value. A run of 11
  periods has no windows and returns `()`.
- A 3-year value equals the cube root of the 36-period growth, minus one.
- The series index is the period dates from period `n` onward.
- Through `compute()`: a monthly (`ME`) fixture fills `rolling_returns` on the
  model and on the benchmark result; a weekly fixture, a daily fixture and an
  `MS` fixture leave both `None`.
- A benchmark with missing leading periods is windowed over its own valid
  periods and can have fewer windows than the model.

Up and down markets:

- A hand-made frame with a known split, including a period where the benchmark
  return is exactly zero (counted as up) and a period where the active return
  is exactly zero (not ahead): every count, share and average for the three
  rows.
- No down periods: the down row has `periods == 0` and `None` for the share
  and the average; the other rows are unaffected.
- The "all" row's `periods` equals `len(active_period_returns)` and its average
  equals `active_period_returns.mean()` for a fixture run through `compute()`.
- Through `compute()`, a fixture whose benchmark has exactly one valid return
  (every other benchmark return and balance missing): the run succeeds, the
  "all" row has `periods == 1`, and its counts and average equal that single
  shared observation.
- Empty-frame parity, on the helpers and not through `compute()`: the same
  disjoint (or all-missing benchmark) inputs give an empty
  `_align_benchmark_frame`, `None` from `_compute_up_down_markets`, and
  `(None, None)` from `_compute_active_series(False, ...)`.

Scope of the fields:

- After `compute()`, every entry of `universe_metrics` and `asset_metrics` has
  all three fields `None`. The benchmark result has `up_down_markets` `None`.
- Every existing Analytics test passes unmodified, including
  `TestPVVerification`.

Report page:

- The payload's `drawdowns.model` equals the contract episodes field for field,
  with dates as ISO strings; `drawdowns.bench` is present when compared and
  `null` when not.
- An unrecovered episode has `null` for `recovery` and `recovery_periods` in
  the payload.
- `rolling.windows` equals the contract windows; a benchmark that lacks a
  window the model has gives `bench: null` on that row; a model that is not
  compared has `bench: null` on every row and in every chart.
- `rolling.charts` holds the 3-year and 5-year entries only when the model has
  those windows, and each pair list equals the contract series.
- Date keys, read back from the written page: every date string in the model
  and benchmark chart pairs is exactly equal to the `d` string of a period row
  (no time part). With a benchmark that starts later than the model, the
  benchmark's first pair carries its own first-window date, and no pair exists
  for the earlier period dates.
- A report rendered from a `MetricsResult` whose three new fields are unset
  (the existing fixtures) has `drawdowns.model == []`, `rolling: null` and
  `updown: null`, and renders. For a compared model in the same state,
  `drawdowns.bench == []` (an empty list, not `null`).
- A weekly model's payload has `rolling: null` and non-null `drawdowns`.
- `updown` equals the contract rows when compared and is `null` when not.
- An `ASSET` model that is its own benchmark has `updown: null` and
  `drawdowns.bench: null`.
- The page still has exactly one data script element and parses with a strict
  JSON parser.
- Every existing test in `tests/presentation/test_web.py` and
  `tests/presentation/test_cli_publish.py` passes unmodified, and every Excel
  test passes unmodified (the workbook is not touched).

Acceptance:

- From the engine root, `tassall --publish` exits 0 with a report for each of
  the resolved example models (11 at the time of writing). The Drawdowns tab of
  a compared model shows two tables, a monthly model has a Rolling Returns tab,
  the weekly model `TDM-W` has the drawdown tables and no Rolling Returns tab,
  and the Active Returns tab shows the up-and-down table.
- An ordinary command (for example `tassall TDM`) prints the same summary row
  as before the change.
- **Timing, reported in the implementation entry:** the measured time of the
  new calculations for one monthly and one daily fixture run (a simple timing
  of the new helper is enough).
- **PortfolioVisualizer comparison, by the owner and Claude at
  `/review-implementation`, not by the implementer:** `VFINX` against `SPY`,
  monthly, from January 1998 through the last full month, published from a
  scratch run root. The owner supplies PortfolioVisualizer's drawdowns, rolling
  returns and up-versus-down tables for the same run; they are compared with
  the report. The first month of that run is a gain, so the starting-balance
  rule of D3 does not affect it. If a figure differs, the definition to keep is
  decided then. Nothing from PortfolioVisualizer is committed beyond a note in
  the hand-off of what matched.
- **A lone rolling point, checked by Claude at `/review-implementation`:** a
  scratch publish of a monthly model over exactly 36 periods, rendered in a
  headless browser; the 3-year chart shows a visible dot for its single value.
- **The date join in the page, checked by Claude at `/review-implementation`:**
  for a report whose benchmark starts later than the model, the rendered
  rolling chart places the benchmark's first point at its own date and leaves
  the earlier model dates as gaps. The payload tests cannot catch a chart that
  joins by position.
- **The owner's browser look** at the three sections, in light and dark mode.

## Constraints

- **xenon:** `--max-absolute B --max-modules B --max-average A` on `src/`
  (cyclomatic complexity <= 10 per function). `AnalyticsLayer.compute` is at 9
  and `_report_results` in `web.py` is at 10 today, so both gain plain calls
  only; all new logic lives in new functions.
- **mypy strict** on everything in `src/`.
- **All dataclasses in `contracts.py`.**
- **Presentation does zero computation.** `web.py` and `site.js` add no sum,
  mean, maximum, minimum, rank, count of periods or compounding. The two
  formatting allowances are the ones named in D7.
- **`_compute_metrics` is not changed,** and the three fields stay `None` on
  universe and asset results.
- **No change to existing figures.** `_compute_drawdown_series`, the three
  `_compute_max_drawdown_*` helpers and every existing `MetricsResult` field
  keep their current behaviour. `excel.py` is not modified.
- **No new dependency.** `requirements.txt` is unchanged.
- **Plain hyphens** in all prose, console and log text; no em-dashes.
- **`output/` stays gitignored.** Test output goes to `tmp_path`.

## Docs

- `docs/layers/analytics.md`: the Output section (the three fields and which
  results carry them), the compute pipeline (the new step), and a "Key Formula
  Decisions" entry for each of the three definitions, including the
  starting-balance rule, the monthly-only rule and the up-period rule.
- `docs/layers/presentation.md`: the "Product 3 - Static site" section (the
  Drawdowns tables, the Rolling Returns tab, the up-and-down table, and the two
  formatting allowances of D7).
- Docstring comments on the new `MetricsResult` fields in `contracts.py`.
- `docs/decisions/2026-12.md` plus its `docs/DECISIONS.md` index line: one
  entry recording that Analytics owns these three figures, the definitions
  chosen, and the two deliberate differences from PortfolioVisualizer (the
  starting balance is not a high; the up/down table has four columns). No older
  entry is edited.

## Files

Changed:

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js`
- `tests/analytics/test_analytics.py`
- `tests/presentation/test_web.py`
- `docs/layers/analytics.md`, `docs/layers/presentation.md`,
  `docs/decisions/2026-12.md`, `docs/DECISIONS.md`

Not changed: `src/tassall/presentation/excel.py`,
`src/tassall/presentation/cli.py`, `src/tassall/orchestrator.py`,
`src/tassall/presentation/site_assets/site.css` (unless a new table needs a
rule that no existing class provides; say so in the implementation entry).

## Deferred

- **The Excel workbook.** Showing these figures in the Results workbook is a
  presentation-only change and its own issue.
- **Rolling returns for weekly and daily models.** Their periods do not divide
  a year evenly, so a window needs its own rule.
- **A running total of active return.** Dropped for good by owner decision; it
  ignores compounding.
- **Counting the starting balance as a high.** It would change Max Drawdown,
  the Ulcer Index, UPI and Score for some models and is not part of this issue.
- **Aligning `max_drawdown_start` and `max_drawdown_duration` with the episode
  definition** in the two exact-equality cases of D3.
- **PortfolioVisualizer's split of average active return** into periods ahead
  and periods behind.

## Review log

**Review #1 (Codex, 2026-12-15): NO-GO, all six items accepted.**

1. *Start and duration exceptions are separate.* Accepted. D3 now states two
   independent cases (the peak value occurred earlier; the recovery lands
   exactly on the old high) with four pinned fixtures. The v1 text wrongly
   tied both to a repeated high. Reproduced against the existing helpers
   before folding.
2. *One date key for rolling points.* Accepted. D6 requires the same date-only
   conversion as the period rows, with a written-page test of exact string
   equality and a later-starting benchmark.
3. *Empty overlap is not reachable through `compute()`.* Accepted and
   reproduced (`IndexError` with an all-missing benchmark; success with one
   shared observation). D1 and D5 say so; the empty case is tested on the
   helpers and the one-observation case through `compute()`.
4. *Rolling fixtures and `MS`.* Accepted. The 14-period fixture is
   non-constant and asserts mean, high and low; a long fixture covers all six
   windows; `MS` is pinned as not eligible.
5. *Field placement.* Accepted. The three fields go last, after
   `benchmark_metrics`.
6. *Unset fields and a lone chart point.* Accepted. An unset episode field
   gives an empty list; the line helper draws an isolated point as a visible
   dot (D7), checked at `/review-implementation`.

**Review #2 (Codex, 2026-12-15): GO.** All six review #1 items confirmed. Four
small additions folded as v3, none material: the 14-period fixture must give
three distinct products; the unset-field test also asserts the compared
benchmark's empty list; the isolated-dot rule uses the line helper's existing
plottability test, including the positive-value check on a logarithmic axis;
and the browser review checks the benchmark's first rolling point against its
own date.
