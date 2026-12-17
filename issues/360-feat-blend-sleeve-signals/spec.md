# Signals tab on a blend's report: each sleeve's holding and signal (#360)

**Type:** feat - a blend's published report shows, for every sleeve, its final
and in-progress decision
**Files:** `src/tassall/contracts.py`, `src/tassall/orchestrator.py`,
`src/tassall/analytics/analytics.py`, `src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #357 (merged, PR #361, main `2d0579d`)
**Branch:** feat/blend-sleeve-signals  (this PR closes #360)
**Status:** GO v4 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

A blend is a `PORTFOLIO` model whose tickers include `MODEL|` sleeves. On the
published site its report shows a "What it holds" bar with the sleeve weights
and nothing about what each sleeve holds or is leaning to. Reading a
four-sleeve blend's position means opening four reports. The blends are what
the owner trades.

#357 gave every monthly tactical model a Signals tab with two cards: the
final signal and the signal in progress. This change gives a blend's report
the same tab with the same two cards, each holding **one row per sleeve**:
the sleeve, its target weight in the blend, its stance, and what it holds or
is leaning to. A sleeve that has a report in the same publish is linked to
it, on its Signals tab when it is a monthly tactical model. The blend page
shows no scores of its own.

The file `blend-signals-mock.html` in this folder is the approved design
reference for layout and styling. Where this spec and the mock differ on
wording or behaviour, this spec wins.

This change adds **no rule of its own** about which period is final. It
reuses #357's as-of date, finished test, `PeriodSignal` records and wording.

## Scope

In scope:

- Analytics builds a blend's sleeve signals from the sleeve runs the
  Orchestrator already holds, and carries them on `MetricsResult`.
- The Signals tab on a blend's report page, and a link to it from the
  Summary tab's "What it holds" card.
- Docs and tests for the above.

Out of scope (do not implement):

- A combined holdings list for the whole blend (sleeve weight times
  holdings). A quarterly-rebalanced blend drifts from its target weights, so
  the honest figure needs each sleeve's actual weight from the simulation.
- Nested blends. Model Store rejects a constituent that itself contains a
  `MODEL` reference ("nested blends are not supported"), so no sleeve can be
  a blend and this change has nothing to show for one.
- Showing a fixed portfolio's weights in its row.
- Score tables on the blend page.
- Any change to #357's tactical Signals tab, to how signals, decisions or
  trades are computed, or to any existing figure.
- The Excel workbooks, the console and the summary CSV.
- The models page.
- Any change to the engine's example `configs/*.ini`.

## Design

### D1. Which reports get the tab

A report has blend signals when all of these hold for its model:

- `model.strategy == "PORTFOLIO"`, with a `portfolio_config` whose `weights`
  has one entry per ticker;
- at least one ticker has `source == "MODEL"`;
- `model.trading_frequency == "ME"`;
- at least one sleeve is of kind `signal` (D3): a monthly tactical sleeve.
  The tab is shown even if that sleeve has no signal for either card's month.

Otherwise `MetricsResult.blend_signals` is `None` and the report is unchanged.

Every ticker of the portfolio gets a row, in configured order, so the weights
in the table add up to the whole blend. A ticker that is not a `MODEL`
reference is a plain fixed holding.

### D2. The two cards' periods come from the as-of date

A blend has no decisions of its own, so its cards cannot be keyed to a
decision index. Their periods come from the same as-of date #357 uses,
`as_of = min(model.end_date, run_context.timestamp.date())`, computed once in
`AnalyticsLayer.compute`:

```python
offset = to_offset(model.trading_frequency)
cutoff = offset.rollforward(pd.Timestamp(as_of))     # month-end of the as-of date
finished = _period_finished(as_of, cutoff)           # true only on that last day
final_label = cutoff if finished else cutoff - offset
current_label = final_label + offset
```

| As-of date | `finished` | Final card | Card in progress |
|---|---|---|---|
| Wed 2026-12-16 | no | November, for December | December, for January |
| Sat 2026-10-31 | yes | October, for November | November: no rows, a message |
| Mon 2026-11-02 | no | October, for November | November, for December |

Each period's target is the label one period later.

A sleeve's signal belongs on a card only when its `period_end` equals that
card's label (D4). For a sleeve whose decisions are current this gives the
two signals #357 builds from that same sleeve run. Whether they equal the
sleeve's own separate report is a different question, answered in D9. A sleeve whose latest decision is for an
older month has no signal for the card's month, and its row says so; an older
month's pick is never shown under a newer month's title.

### D3. Contracts (`src/tassall/contracts.py`)

Three new records. `PeriodSignal` and `ModelSignals` from #357 are reused
unchanged.

```python
@dataclass(frozen=True, eq=False)
class SleeveRun:
    """One MODEL sleeve as the blend ran it: input to Analytics."""

    reference: str            # the MODEL reference as configured
    model: Model              # the sleeve model with the blend's window imposed
    result: BacktestResult


@dataclass(frozen=True)
class SleeveSignal:
    """One row of a blend's signal cards."""

    reference: str            # ticker or MODEL reference, as configured
    title: str                # sleeve display title; the ticker for a plain holding
    weight: int               # target weight in the blend, percent
    kind: str                 # "signal" | "fixed" | "tactical"
    final: PeriodSignal | None    # its signal for the final card's period, if any
    current: PeriodSignal | None  # its signal for the card in progress, if any


@dataclass(frozen=True)
class BlendSignals:
    """Each sleeve's final and in-progress decision, for a blend's report."""

    final_end: date           # label of the final card's period
    final_target: date
    current_end: date         # label of the period in progress
    current_target: date
    is_finished: bool         # the as-of period is finished: no current rows
    is_upcoming: bool         # finished, on an open run: the next period has not begun
    final_through: date | None    # prices date shared by every final row, else None
    current_through: date | None  # prices date shared by every current row, else None
    sleeves: tuple[SleeveSignal, ...]
```

`MetricsResult` gains `blend_signals: BlendSignals | None = None` as its last
field.

`kind` values:

| Kind | The sleeve is |
|------|---------------|
| `signal` | a `MODEL` sleeve that passes the trades-report gate: a monthly tactical model. Its `final` and `current` can still be `None` (no eligible decision, or none for the card's month) |
| `fixed` | a plain ticker, or a `MODEL` sleeve whose strategy is `ASSET` or `PORTFOLIO` |
| `tactical` | any other `MODEL` sleeve: a tactical model with no signal surface (weekly or daily), or one whose run was not supplied |

There is no kind for a nested blend: Model Store rejects one before any sleeve
runs.

`SleeveRun` objects exist only for the duration of the Analytics call. Only
the derived `BlendSignals` is kept on the metrics, so the Orchestrator's memo
can still be cleared between batches.

### D4. Analytics (`src/tassall/analytics/analytics.py`)

`AnalyticsLayer.compute` gains a keyword parameter
`sleeves: Sequence[SleeveRun] = ()` and sets
`metrics.blend_signals = _build_blend_signals(model, sleeves, as_of)`. The
helper returns `None` when D1 does not hold, so `compute` gains no branch (it
is at cyclomatic complexity 9).

For each `(ticker, weight)` of the blend, in order:

- **Plain ticker:** `kind="fixed"`, `title=ticker.ticker`, no signals.
- **`MODEL` ticker:** find the `SleeveRun` whose `reference` equals
  `ticker.ticker`.
  - None found: `kind="tactical"`, `title=ticker.ticker`.
  - Found: `title = run.model.title or run.model.name`.
    - The sleeve passes the trades-report gate: `kind="signal"`. Build its
      `ModelSignals` exactly as its own report would, with
      `_build_model_signals(run.result, run.model, as_of)`. When that returns
      `None` (no eligible decision label), `final` and `current` are `None`.
      Otherwise `final` is the `PeriodSignal` among
      `(signals.final, signals.current)` that has `is_started` true and whose
      `period_end` equals `final_end`, or `None`; `current` likewise for
      `current_end`. Started signals have distinct period labels, so at most
      one matches a card. A not-started signal never matches.
    - Otherwise `kind` by the table in D3, read from `run.model.strategy`.

A ticker listed once is one row, whether or not it is also the benchmark. A
`MODEL` reference used only as the benchmark is not a sleeve and has no row.

The gate is exactly the one `_compute_gated_trades_report` applies today:
`taa_config` is not `None`, `indicator_data` is not `None`, its `by_universe`
mapping is not empty, and `trading_frequency == "ME"`. It tests the mapping,
not whether any frame has rows. Share it (one predicate used by both) so the
two cannot drift.

**What the matching gives in #357's special cases.** A sleeve whose decision
index lags the as-of month can still fill a card when its latest decision
label equals that card's label; older periods match nothing. A clipped
historical `next_close` sleeve supplies its last decision as #357 defines it.
A sleeve with a single unfinished decision row supplies `current` only. A
matched signal with a NaN stance is shown as "No signal for <S>" unless a
partial gap takes precedence (D6).

**Shared prices dates.** `final_through` is the `prices_through` of the final
rows when at least one sleeve has a non-`None` `final` and every such signal
has the same non-`None` date; otherwise `None` (no matched row, a missing
date, or two different dates). `current_through` is the same for `current`,
and is also `None` when any of those signals has `prices_ahead`.

**`is_upcoming`** is `is_finished and model.open_run`, the rule #357 uses for a
period with no row.

`_build_model_signals`, `_period_finished` and every #357 helper are reused as
they are. Keep each new function at cyclomatic complexity 10 or less.

### D5. Orchestrator (`src/tassall/orchestrator.py`)

When a blend's prices are assembled, `_fetch_composite_prices` resolves and
runs each `MODEL` reference once through `_constituent_result`, with the
blend's `start_date` and `end_date` imposed. At that point it holds, for each
reference, the sleeve `Model` and its `BacktestResult`: everything D4 needs.

**Carry the sleeve runs forward from assembly. Do not look them up again.** A
second lookup is not free: resolving a single-section filename reference such
as `MODEL|tdm-test.ini` parses the INI on every call, and a cache hit in
`_constituent_result` replays the sleeve's coverage warnings.

- `_fetch_composite_prices` also collects a `SleeveRun` for each reference it
  resolves that is one of the composite's `tickers` (not a benchmark-only
  reference), in the objects it already has.
- They reach `_execute_loaded_run` alongside the prices and the result.
  `_run_loaded_model(config, label, config_dir)` keeps its two-value return,
  because `_constituent_result` and existing tests call it; add the path that
  also returns the sleeve runs beside it (for example an inner function that
  `_run_loaded_model` wraps). A model with no `MODEL` ticker has none.
- `_execute_loaded_run` passes them to
  `self.analytics_layer.compute(result, config, run_context, sleeves=...)`.

Collecting the sleeve runs adds **zero** reference resolutions, zero strategy
runs and zero replayed coverage warnings. The existing cache-hit replay stays
as it is where a sleeve result is genuinely reused, as in a weight sweep.

Under spawned batch workers each worker has its own memo, and a blend's sleeve
runs come from the worker that ran that blend, which is where its report is
rendered.

This runs for every blend run, not only a publish. `_published_constituents`
and `Constituent` are unchanged; the page still gets its links from them.

### D6. Report data (`src/tassall/presentation/web.py`)

`render_report` adds a top-level payload key `blend_signals` (beside
`parts`), `None` when `metrics.blend_signals` is `None`. It is built from
`metrics.blend_signals` and the `constituents` already passed in, which supply
each sleeve's `published_name`. `_report_results` is not touched.

All text is composed here and unit-tested, as in #357. `S` and `N` are the
month names of a card's period and target; `<day>` uses #357's day format.
Reuse #357's formatting helpers (`_word_list`, `_holdings_text`).

```
blend_signals = { "final": card, "current": card }
card = {
  "title": str, "sub": str,
  "message": str | None,
  "column": "Holds" | "Leaning to",
  "rows": [ {"title": str, "weight": int, "link": str | None,
             "stance": "offensive" | "defensive" | None, "text": str}, ... ],
  "note": str | None,
}
```

**Titles and the line under them**

| Card | Title | Line under it |
|------|-------|---------------|
| Final, `final_through` set | `<S> signals for <N>` | `Final. Prices through <day>.` |
| Final, otherwise | `<S> signals for <N>` | `Final.` |
| In progress, not finished, `current_through` set | `Current data (as of <day>) for <N>` | `Provisional until <S> is finished.` |
| In progress, not finished, otherwise | `Current data for <N>` | `Provisional until <S> is finished.` |
| In progress, finished, `is_upcoming` | `Current data for <N>` | `Provisional until <S> is finished.` |
| In progress, finished, not upcoming | `Current data for <N>` | (empty) |

**The card in progress when `is_finished`** has no rows and a message:
`<S> has not started.` when `is_upcoming`, otherwise
`This run has no signal for <S>.` The sentence
`The <final S> signals are the latest.` is appended when at least one row of
the final card shows a stance, judged after the waiting rule below: a row
that is waiting for prices shows no stance and does not count.

**Rows.** One per sleeve, in order. `P` is the sleeve's `PeriodSignal` for
the card (`final` or `current`); `S` is the card's month. The first matching
line applies:

| Sleeve | `stance` | `text` |
|--------|----------|--------|
| kind `fixed` | `None` | `No signal: fixed holding` |
| kind `tactical` | `None` | `No signal view for this model` |
| kind `signal`, `P` is `None` | `None` | `No signal for <S>` |
| kind `signal`, `P.awaiting` not empty | `None` | `Waiting for prices for <list>` |
| kind `signal`, `P.stance` is `None` | `None` | `No signal for <S>` |
| kind `signal`, `P` has no holdings | `P.stance` | `No eligible asset` |
| kind `signal`, otherwise | `P.stance` | the holdings text `H` |

"No finished period yet", which #357 shows on a tactical card, is not a
separate row message here: such a sleeve simply has no signal for the final
card's month, and "No signal for `<S>`" says exactly that.

**Row title and link.** `title` is the `SleeveSignal.title`. The link is
found by joining the row's configured `reference` to the `Constituent` with
the same `reference`: when that constituent has a `published_name`, `link` is
`report_file_name(published_name)`, which preserves display names and file
name sanitising, with `#signals` appended for kind `signal`; otherwise
`None`. A sleeve that is not published still has its row.

The link promises a page, not its contents. The publish plan lists the reports
that are due to be written; it cannot establish that the sleeve's own report
has a Signals tab or scores for the month on the card, and a sleeve whose own
run failed has a placeholder page. A `#signals` fragment on a page with no
such tab opens that page's first tab.

**Note under the table:** `Select a linked sleeve to open its report.` when
at least one row has a link; otherwise `None`. The note promises nothing
about scores: the only linked row may be a fixed holding, and a linked
tactical sleeve's own report may have no Signals tab.

### D7. Report page (`site.js`)

- **Tab.** When `DATA.blend_signals` is present, a tab with id `signals` and
  label "Signals" is added directly after Summary. A report never has both
  `R.signals` and `DATA.blend_signals`.
- **Cards.** One `div.grid2` with the final card first. Each card: title
  (`h2`), the line under it when not empty, then either the message (as #357
  shows one) or the sleeve table and the note.
- **Table.** Columns `Sleeve`, `Target weight`, `Stance`, and the card's
  `column`. The sleeve cell is a link when the row has one. The weight is the
  configured percentage, shown as `<weight>%`; "target" says plainly that a
  blend drifts from it between rebalances. The stance cell shows the stance as
  a coloured label, or nothing. The last cell shows `text`; it is emphasised
  only when the row has a stance.
- **Summary tab.** The "What it holds" card gains a link "See the Signals
  tab" under its legend when `DATA.blend_signals` is present.
- The page computes nothing. `site.js` keeps its existing style.

### D8. Styles (`site.css`)

Move the `table.sleeves` rules from the mock's `#360 mock` block into
`site.css`, keeping names and values. Emphasis on the last cell applies to
rows with a stance only. Do not add `.mocknote`. The mock's column header
"Weight" becomes "Target weight".

### D9. Agreement with the sleeve's own report

The blend shows each sleeve **as the blend ran it**: over the blend's date
range, with the sleeve's own settings. That run is authoritative for the
blend, because the blend's returns come from it.

**A different window can change a pick.** It is not true that the latest
decisions depend only on the end date. Warmup is measured in calendar days and
cannot guarantee a lookback's count of observations on a sparse calendar;
membership and validity change which rows are available; coverage is checked
inside the requested window; a mixed-cadence backfill can pass or fail
validation depending on the imposed start. In a reproduced case the same
monthly model, ending on the same day with the same last price date, selected
an asset with a 2017 start and had no eligible asset with a 2020 start. Both
runs are valid.

**What is guaranteed.** A sleeve's row equals the matching card of that
sleeve's own Signals tab (same stance, holdings, `period_end`, `target_end`
and `prices_through`) when the two runs have identical effective inputs: the
same date range, the same settings and the same as-of date, and the sleeve's
own card is a started signal for the same month.

**What is not reconciled.** The page shows the blend's run and does not
compare it with the sleeve's own report. They can differ when:

- the blend imposes a different start or end date than the sleeve's own run;
- a `[publish] set` entry other than the date range changes the sleeve's own
  run but not the sleeve inside the blend;
- the two runs are stamped on different dates (separate timestamps can cross
  midnight);
- the sleeve's own final card is for a different month (a lagging sleeve), or
  its own card in progress is the no-row message, which has no row on the
  blend.

These are documented limits, not defects. A `[publish] set` start date shared
by every model removes one source of difference, the start date. It does not
by itself give the guarantee: the sleeve's own run can still be pinned to a
different end date or receive an override the embedded sleeve does not.

## Implementation

Order: `contracts.py`, Analytics, the Orchestrator helper and call, `web.py`,
the page. One or more commits on the branch; no staging across PRs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Analytics** (`tests/analytics/test_analytics.py`):

- D1: `blend_signals` is `None` for a non-`PORTFOLIO` model, a portfolio with
  no `MODEL` ticker, a blend whose frequency is not `ME`, and a blend in which
  no sleeve has kind `signal`.
- D2 periods for the three as-of dates in its table, including a pinned run
  on a month-end (`is_finished` true, `is_upcoming` false) and an open run on
  a month-end (`is_upcoming` true).
- Rows follow the blend's ticker order and carry its weights, including a
  plain ticker between two sleeves.
- Kinds: a monthly tactical sleeve (`signal`), an `ASSET` sleeve and a fixed
  `PORTFOLIO` sleeve (`fixed`), a weekly tactical sleeve and a `MODEL` ticker
  with no `SleeveRun` (`tactical`), a plain ticker (`fixed`).
- A monthly tactical sleeve with no eligible decision label is kind `signal`
  with `final` and `current` `None`, and a blend whose only tactical sleeve
  is that one still has `blend_signals`.
- A ticker that is also the benchmark has one row; a benchmark-only `MODEL`
  reference has none.
- Matching: a current sleeve gives its two signals; a sleeve one month behind
  fills the final card mid-month when its last decision label equals that
  card's label and has no `current`; older periods match nothing; a
  not-started signal never matches; a single unfinished decision row gives
  `current` only.
- `final_through` and `current_through`: set when all matched rows agree;
  `None` with no matched row, with a missing date, and with two different
  dates; `current_through` `None` when one signal has `prices_ahead`.
- `compute` called without `sleeves` leaves `blend_signals` `None` and every
  existing result unchanged.

**Orchestrator** (`tests/test_model_blend_integration.py`, with its existing
CSV-backed fixtures plus a monthly `XDM` sleeve over `CASH` and `SAVINGS`,
month-unit lookbacks and `signal_close` execution). These go through the
batch path, since the fixture's existing direct two-argument Analytics calls
carry no sleeves by design. A returned `RunSummaryRecord` has no
`blend_signals`, so each test inspects a rendered report or captures the
metrics inside the run.

- A blend's report carries `blend_signals` with one row per ticker, in a
  serial run and in a spawned run of at least two submitted tasks.
- Two weight-sweep variants of one blend carry their own target weights, and
  the existing return parity still holds. Give the variants distinct output
  names if both write reports.
- The existing sweep test spies on `_run_loaded_model` and counts host and
  sleeve calls. If the host now takes an inner path, move the spy to the
  common execution point and keep those counts as they are: one strategy run
  and one frequency validation per model.
- Collecting the sleeve runs adds nothing. Measured on the same batch or
  publish path as on `main` (which already resolves links in
  `_published_constituents`), with a filename reference
  (`MODEL|<file>.ini`): the count of reference resolutions, of strategy runs
  and of replayed coverage warnings is unchanged.
- A `MODEL` benchmark reference does not appear as a sleeve.

D9, with fixtures that actually reach the intended states:

- **Agreement on both cards.** On these month-end CSV sources a run that ends
  on December 31, 2022 has no started signal for the period in progress, and
  pinning the end to December 15 leaves no started December row either. Use
  an input window through December 31, 2022 with a `RunContext` dated
  December 15, 2022: both signals are then started. The blend row's `final`
  and `current` equal the sleeve's own `trades_report.signals` from a run
  with the same window, settings and context (same stance, holdings,
  `period_end`, `target_end` and `prices_through`).
- **No row for a not-started signal.** With the report dated on the last day
  of the window, the sleeve's own current signal has `is_started` false and
  the blend stores `None` for that sleeve's `current`.
- **A valid difference.** A later imposed start alone does not change the
  pick on the dense `CASH` and `SAVINGS` histories, so do not use them for
  this. Build a sparse fixture as in review #1: a source reported as daily
  with weekly observations and a lookback counted in days, so that a late
  start leaves too few observations. Assert that the two runs end on the same
  day and give different final picks, and that the blend's row shows the
  imposed-window decision.

**Web** (`tests/presentation/test_web.py`), on hand-built `BlendSignals`:

- Every row of the titles table and both finished messages, with and without
  the "signals are the latest" sentence.
- Every row of the rows table, for both cards, including unequal holding
  weights. The "latest" sentence is absent when the only final rows are
  waiting for prices.
- Links: published `signal` sleeve (with `#signals`), published sleeve of
  another kind (no fragment), unpublished sleeve and plain ticker (`None`), a
  sleeve published under a display name; the note present only when a row has
  a link.
- The note in the case that broke the earlier wording: an unpublished monthly
  tactical sleeve beside a published `ASSET` sleeve. The tab is shown, the
  only link opens the fixed holding's report, and the note says nothing about
  scores.
- The payload has `blend_signals` `None` for a report without them, and a
  blend's `results.signals` is `None`.

**Contracts** (`tests/test_contracts.py`): `MetricsResult.blend_signals`
defaults to `None`; `SleeveSignal` and `BlendSignals` are frozen.

**Browser checks** (Claude at `/review-implementation`, headless Edge, light
and dark, on a scratch run root with a blend of engine example models; Codex
is not required to drive a browser):

1. The blend's report has a Signals tab directly after Summary; tactical
   reports keep their own Signals tab unchanged; other reports have none.
2. Two cards side by side at full width, stacked when narrow.
3. Titles and lines per D6; each sleeve row shows its target weight, stance
   and holding; a plain ticker and a weekly sleeve show their plain messages.
4. Navigation: each linked sleeve name opens the planned report. A report
   with a Signals tab opens on it; a successful report without one opens on
   Summary; a failed sleeve's link opens its placeholder page.
5. Comparison, only where every D9 condition holds (same date range,
   settings and as-of date, and the sleeve's card is a started signal for the
   same month): the row matches that card.
6. The "What it holds" card links to the tab.
7. No script error on any report.

**Real CLI run (Codex).** `tassall TDM` prints the same figures as on `main`,
and engine-root `tassall --publish` exits 0. Publish once from a scratch run
root outside the repo whose configs add a blend of engine example models, and
confirm the blend page's data carries one row per sleeve.

## Constraints

- **Zero computation in Presentation.** `web.py` and `site.js` compute no
  figure and do no date arithmetic. Periods, matching and shared dates come
  from Analytics.
- **Layer boundaries.** Analytics receives the sleeve runs as an argument and
  reads nothing else. `web.py` reads `MetricsResult.blend_signals` and the
  `constituents` it is given.
- **All dataclasses stay in `contracts.py`.**
- **No change to existing outputs.** Every figure, the tactical Signals tab,
  the trades list, the workbook, the console and the summary CSV are
  identical. No sleeve is run an extra time and no warning is logged twice.
- **Report signals guardrail (CLAUDE.md, #357).** Signals are read by label;
  the finished test is `_period_finished` against the as-of date.
- **xenon:** max-absolute B, cyclomatic complexity <= 10.
  `AnalyticsLayer.compute` is at 9.
- **Naming.** Python stays `snake_case`.
- **No outside files** on the page, and **no em-dashes** anywhere.

## Docs

Update in this change:

- `docs/layers/analytics.md`: blend signals, the card periods, the matching
  rule, the kinds.
- `docs/layers/presentation.md`: the blend's Signals tab, the row messages,
  and the D9 limits.
- `docs/layers/analytics.md`, where `AnalyticsLayer.compute` is described,
  and the orchestration snippet in `docs/ARCHITECTURE.md` that shows the
  `compute` call: the `sleeves` argument and who supplies it.
- `docs/USAGE.md`: one or two sentences in the publish section.
- Contract docstrings as given in D3.

Left to `/close-issue` (Claude): the decision-log entry in
`docs/decisions/2026-12.md` with its `docs/DECISIONS.md` index line.

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/orchestrator.py`
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js`
- `src/tassall/presentation/site_assets/site.css`
- `tests/analytics/test_analytics.py`
- `tests/test_model_blend_integration.py`
- `tests/presentation/test_web.py`
- `tests/test_contracts.py`
- `docs/layers/analytics.md`
- `docs/layers/presentation.md`
- `docs/ARCHITECTURE.md`
- `docs/USAGE.md`
- `issues/360-feat-blend-sleeve-signals/blend-signals-mock.html` (reference
  only; do not edit)

## Deferred

- A combined holdings list for the whole blend, at target or actual weights.
- Showing a fixed portfolio's weights in its row.
- Signals for weekly and daily tactical sleeves (they have no signal surface).
- Reconciling a sleeve's row with its own report when their date ranges or
  overrides differ (D9).
- Nested blends, which the engine does not support.

## Review log

**Review #1 (Codex, 2026-12-16): NO-GO, seven findings, all accepted.**

| # | Finding | Outcome |
|---|---------|---------|
| 1 | D9 promised agreement for runs that can produce different picks: a shorter imposed window changed a real decision | Accepted. D9 now guarantees agreement only for identical effective inputs, lists the valid differences, and the tests assert both. The blend's imposed-window decision stays authoritative. |
| 2 | The spec described a nested blend, which Model Store rejects | Accepted. The `blend` kind, its badge and its acceptance row are removed. A monthly tactical sleeve with no eligible decision is kind `signal` with no signals, and is tested. |
| 3 | Looking the sleeve runs up again is not free: a filename reference parses the INI on each resolution | Accepted. D5 now carries the sleeve runs forward from price assembly and requires zero added resolutions, runs and warning replays. |
| 4 | Memo contents and lifetime check out; a benchmark-only reference has no row | Accepted (D3, D4, D5). |
| 5 | Periods and matching verified; define the shared date with zero matched rows; the "latest" sentence must be judged after the waiting rule | Accepted (D4, D6, Tests). |
| 6 | A link cannot promise a Signals tab or scores; label the weight as the target | Accepted. The note is reworded, the link's limits are stated, and the column is "Target weight". A `#signals` fragment on a page without the tab opens its first tab (checked in `site.js`). |
| 7 | The gate tests the `by_universe` mapping; the fixture is buildable; exercise the batch path, a spawned report and a sweep | Accepted (D4, Tests). |

**Review #2 (Codex, 2026-12-16): NO-GO, five findings, all accepted.** The D5
route and the removal of nested sleeves were confirmed. The remaining issues
were what the page promises and what the tests require.

| # | Finding | Outcome |
|---|---------|---------|
| 1 | D9's last sentence, a sentence in D2 and browser check 4 gave different conditions for agreement | Accepted. The shared-start sentence now says it removes one difference and does not give the guarantee; D2 points to D9; the browser check is split into navigation and a comparison that requires every D9 condition. |
| 2 | The note sent the reader to a linked report "for the scores" when the only link may be a fixed holding | Accepted. The note is "Select a linked sleeve to open its report.", with a test for that case. |
| 3 | The two D9 tests did not reach their intended states on the CSV fixtures | Accepted. The agreement test uses a report date inside the window, a third test asserts `None` for a not-started signal, and the different-pick test uses a sparse fixture. |
| 4 | D5 is workable; keep the sweep test's call counts, measure on the same path, use two spawned tasks, inspect a rendered report | Accepted (Tests). |
| 5 | D1 to D4 are consistent on missing decisions | No change. |

**Review #3 (Codex, 2026-12-16): GO.** The single agreement condition, the
note, the three D9 fixtures and the Orchestrator test mechanics were all
confirmed. One non-blocking wording note, accepted: the Goal's last sentence
implied that every sleeve links to its own Signals tab; it now says a sleeve
with a report in the same publish is linked to it, on its Signals tab when it
is a monthly tactical model.
