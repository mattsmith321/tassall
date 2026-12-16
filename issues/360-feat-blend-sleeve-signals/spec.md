# Signals tab on a blend's report: each sleeve's holding and signal (#360)

**Type:** feat - a blend's published report shows, for every sleeve, its final
and in-progress decision
**Files:** `src/tassall/contracts.py`, `src/tassall/orchestrator.py`,
`src/tassall/analytics/analytics.py`, `src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #357 (merged, PR #361, main `2d0579d`)
**Branch:** feat/blend-sleeve-signals  (this PR closes #360)
**Status:** draft v1 (pre-Codex-review)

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
the sleeve, its weight in the blend, its stance, and what it holds or is
leaning to. The sleeve's name links to that sleeve's own Signals tab, where
the scores are.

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
- Expanding a nested blend's sleeves in place, or showing a fixed
  portfolio's weights in its row.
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
- at least one sleeve has a signal surface of its own (D4, kind `signal`).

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
card's label (D4). For a sleeve whose decisions are current this gives exactly
the two signals its own report shows. A sleeve whose latest decision is for an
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
    kind: str                 # "signal" | "fixed" | "tactical" | "blend"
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
| `signal` | a `MODEL` sleeve with a signal surface: #357 built `ModelSignals` for it |
| `blend` | a `MODEL` sleeve that is itself a `PORTFOLIO` with a `MODEL` ticker |
| `fixed` | a plain ticker, or a `MODEL` sleeve whose strategy is `ASSET` or `PORTFOLIO` |
| `tactical` | any other `MODEL` sleeve: a tactical model with no signal surface (for example a weekly one), or one whose run is not available |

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
  - Found: `title = run.model.title or run.model.name`. Build the sleeve's
    `ModelSignals` exactly as its own report would: when the sleeve passes the
    trades-report gate (`taa_config` present, a non-empty indicator frame,
    `trading_frequency == "ME"`), call
    `_build_model_signals(run.result, run.model, as_of)`; otherwise none.
    - Signals built: `kind="signal"`. `final` is the started `PeriodSignal`
      among `(signals.final, signals.current)` whose `period_end` equals
      `final_end`, or `None`; `current` likewise for `current_end`.
    - No signals: `kind` by the table in D3, read from `run.model`.

The gate above is the one `_compute_gated_trades_report` applies. Share it
(one predicate used by both) so the two cannot drift.

**Shared prices dates.** `final_through` is the `prices_through` of the final
rows when every sleeve with a non-`None` `final` has the same non-`None` date;
otherwise `None`. `current_through` is the same for `current`, and is also
`None` when any of those signals has `prices_ahead`.

**`is_upcoming`** is `is_finished and model.open_run`, the rule #357 uses for a
period with no row.

`_build_model_signals`, `_period_finished` and every #357 helper are reused as
they are. Keep each new function at cyclomatic complexity 10 or less.

### D5. Orchestrator (`src/tassall/orchestrator.py`)

When a blend's prices are assembled, each `MODEL` reference is resolved and
run once and memoised in `_constituent_result_cache`, with the blend's
`start_date` and `end_date` imposed. That memo already holds everything D4
needs.

- Add a helper that returns the blend's `SleeveRun`s: for each `MODEL` ticker
  of a `PORTFOLIO` model, the memoised `(model, result)` for that reference.
  It reads the memo; it must **not** call `_constituent_result`, whose cache
  hit replays the sleeve's coverage warnings and would log them a second
  time. Factor the memo key into one function used by both. A reference with
  no memo entry is skipped. `MODEL` benchmark references are not sleeves.
- `_execute_loaded_run` passes them to
  `self.analytics_layer.compute(result, config, run_context, sleeves=...)`.

This runs for every blend run, not only a publish. It adds no model run and
no I/O. `_published_constituents` and `Constituent` are unchanged; the page
still gets its links from them.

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
             "stance": "offensive" | "defensive" | None,
             "badge": str | None, "text": str}, ... ],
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
the final card shows a stance.

**Rows.** One per sleeve, in order. `P` is the sleeve's `PeriodSignal` for
the card (`final` or `current`); `S` is the card's month. The first matching
line applies:

| Sleeve | `stance` | `badge` | `text` |
|--------|----------|---------|--------|
| kind `blend` | `None` | `Blend` | `See its report` |
| kind `fixed` | `None` | `None` | `No signal: fixed holding` |
| kind `tactical` | `None` | `None` | `No signal view for this model` |
| kind `signal`, `P` is `None` | `None` | `None` | `No signal for <S>` |
| kind `signal`, `P.awaiting` not empty | `None` | `None` | `Waiting for prices for <list>` |
| kind `signal`, `P.stance` is `None` | `None` | `None` | `No signal for <S>` |
| kind `signal`, `P` has no holdings | `P.stance` | `None` | `No eligible asset` |
| kind `signal`, otherwise | `P.stance` | `None` | the holdings text `H` |

"No finished period yet", which #357 shows on a tactical card, is not a
separate row message here: such a sleeve simply has no signal for the final
card's month, and "No signal for `<S>`" says exactly that.

**Row title and link.** `title` is the `SleeveSignal.title`. `link` is the
sleeve's report file (`report_file_name(published_name)`) when the sleeve is a
`MODEL` reference published in this run, with `#signals` appended for kind
`signal`; otherwise `None`. A sleeve that is not published still has its row.

**Note under the table:** `Open a sleeve to see the scores behind its
decision.` when at least one row has a link ending in `#signals`; otherwise
`None`.

### D7. Report page (`site.js`)

- **Tab.** When `DATA.blend_signals` is present, a tab with id `signals` and
  label "Signals" is added directly after Summary. A report never has both
  `R.signals` and `DATA.blend_signals`.
- **Cards.** One `div.grid2` with the final card first. Each card: title
  (`h2`), the line under it when not empty, then either the message (as #357
  shows one) or the sleeve table and the note.
- **Table.** Columns `Sleeve`, `Weight`, `Stance`, and the card's `column`.
  The sleeve cell is a link when the row has one. Weight is shown as
  `<weight>%`. The stance cell shows the stance as a coloured label, or the
  badge as a neutral label, or nothing. The last cell shows `text`; it is
  emphasised only when the row has a stance.
- **Summary tab.** The "What it holds" card gains a link "See the Signals
  tab" under its legend when `DATA.blend_signals` is present.
- The page computes nothing. `site.js` keeps its existing style.

### D8. Styles (`site.css`)

Move the `table.sleeves` rules from the mock's `#360 mock` block into
`site.css`, keeping names and values. Add a neutral label style for the badge
(reuse `.tag`). Emphasis on the last cell applies to rows with a stance only.
Do not add `.mocknote`.

### D9. Agreement with the sleeve's own report

The blend shows each sleeve **as the blend ran it**: over the blend's date
range, with the sleeve's own settings. That is the run the blend's returns
come from, so it is what the blend holds.

In one publish, a sleeve's row equals that sleeve's own Signals tab (same
stance, holdings, periods and prices date) when the sleeve's own run has the
same end date as the blend and no override beyond the date range. The latest
decisions depend only on history before them, which Market Data's warmup
supplies whatever the start date.

The two can legitimately differ, and the page does not reconcile them:

- the sleeve's own config pins it to a different end date than the blend's;
- a `[publish] set` entry other than the date range changes the sleeve's own
  run but not the sleeve inside the blend.

Both are documented limits, not defects.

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
- Kinds: a monthly tactical sleeve (`signal`), a sleeve that is a blend
  (`blend`), an `ASSET` sleeve and a fixed `PORTFOLIO` sleeve (`fixed`), a
  weekly tactical sleeve and a `MODEL` ticker with no `SleeveRun`
  (`tactical`), a plain ticker (`fixed`).
- Matching: a current sleeve gives its two signals; a sleeve whose latest
  decision is one period old gives `final`/`current` of `None` where its
  period does not equal the card's, and never another month's signal.
- `final_through` and `current_through`: set when all rows agree; `None` when
  two sleeves have different dates; `current_through` `None` when one signal
  has `prices_ahead`.
- `compute` called without `sleeves` leaves `blend_signals` `None` and every
  existing result unchanged.

**Orchestrator** (`tests/test_model_blend_integration.py`, with its existing
CSV-backed fixtures, adding a monthly tactical sleeve):

- A blend's metrics carry `blend_signals` with one row per ticker.
- The sleeve-run helper reads the memo and logs nothing: running a blend
  emits each sleeve's coverage warnings the same number of times as on `main`.
- **Agreement (D9):** for a blend and one of its monthly tactical sleeves run
  with the same end date, the blend row's `final` and `current` have the same
  stance, holdings, `period_end`, `target_end` and `prices_through` as the
  sleeve's own `trades_report.signals`.
- A `MODEL` benchmark reference does not appear as a sleeve.

**Web** (`tests/presentation/test_web.py`), on hand-built `BlendSignals`:

- Every row of the titles table and both finished messages, with and without
  the "signals are the latest" sentence.
- Every row of the rows table, for both cards, including unequal holding
  weights.
- Links: published `signal` sleeve (with `#signals`), published sleeve of
  another kind (no fragment), unpublished sleeve and plain ticker (`None`);
  the note present only with a `#signals` link.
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
3. Titles and lines per D6; each sleeve row shows its weight, stance and
   holding; a plain ticker and a weekly sleeve show their plain messages.
4. Each published signal sleeve's name opens that sleeve's Signals tab, and
   the row matches what that tab shows.
5. The "What it holds" card links to the tab.
6. No script error on any report.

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
- Expanding nested blends; showing a fixed portfolio's weights.
- Signals for weekly and daily tactical sleeves (they have no signal surface).
- Reconciling a sleeve's row with its own report when their end dates or
  overrides differ (D9).

## Review log

(none yet)
