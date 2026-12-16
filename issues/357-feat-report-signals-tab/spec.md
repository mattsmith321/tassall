# Signals tab on tactical reports, with final and in-progress signals (#357)

**Type:** feat - Analytics supplies a model's final and in-progress signals,
and the published report shows them on a Signals tab
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #358 (merged, PR #359, main `443e497`)
**Branch:** feat/report-signals-tab  (this PR closes #357)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

On the published site a tactical model's signal sits in a "Where it stands
now" card on the Summary tab, as one line of small grey text with the scores
collapsed behind a link. The owner could not find it on their own site. It
also shows only one signal, built from the latest data, without saying that
the signal is provisional until the month ends.

This change gives monthly tactical reports a **Signals tab**, between Summary
and Active Returns, with two cards side by side:

- **Card 1, the final signal:** the scores from the most recent finished
  period, which decide the holding for the period after it.
- **Card 2, the signal in progress:** the scores from the period now under
  way, which are provisional and point at the period after that.

Each card states its answer in a banner, then shows how the model reached it
in two numbered steps, with the winning rows highlighted and one plain
sentence per step.

The file `signals-mock.html` in this folder is the approved design reference
for layout, order, emphasis and styling. Where this spec and the mock differ
on wording or behaviour, this spec wins.

## Scope

In scope:

- Analytics builds both signals and the "is the last period finished" answer,
  and carries them on the trades report.
- The Signals tab on the report page of every model that has a trades report
  (monthly tactical models: XDM and BAA with `trading_frequency == "ME"`).
- The Summary tab's "Where it stands now" card becomes a short pointer.
- Docs and tests for the above.

Out of scope (do not implement):

- Weekly and daily tactical models. They have no trades report and no signal
  today, and that does not change.
- A blend's report (#360), single funds and fixed portfolios. None gets a
  Signals tab.
- Any change to how signals, decisions or trades are computed, or to any
  existing figure.
- The Excel workbooks and the console. `ModelTradesReport.current_signal`
  and everything that reads it stay exactly as they are.
- A trading-holiday calendar, or any attempt to tell a part-day price from a
  closing price.
- Score history or any "trending" view.
- The models page.

## Design

### D1. Which period is finished: one shared answer

Let `T` be the last label of `result.period_returns.index`, the terminal live
period. The Model Trades tab already decides whether that period is finished,
inside `_compute_trades_report`:

```python
period_partial = model.end_date < live_index[-1].date()
```

Extract that test into one module-level helper in `analytics.py` and use it in
both places:

```python
def _terminal_period_finished(model: Model, terminal_label: pd.Timestamp) -> bool:
    """True once the run's end date reaches the period's last calendar day."""
    return model.end_date >= terminal_label.date()
```

`_compute_trades_report` then reads `period_partial = not finished`. Nothing
else in the trades logic changes: `open_partial`, `is_partial`, `as_of` and
`is_open` keep their current values in every case.

The Signals tab uses `finished` only. The `open_partial` condition (an open
`next_close` run whose trade is still marked at its signal close) concerns the
trade's return and does not make a signal provisional.

This is calendar alignment, chosen by the owner over a holiday-aware rule. Its
known consequences are accepted and are not to be "fixed":

- A month ending on a weekend day becomes finished on that calendar day, not
  on the Friday before.
- On the last calendar day of a month the month counts as finished even if
  that day's close is not in the data. The cards print the date of the last
  prices used, so the reader can see it.

### D2. Which rows the two signals come from

The decision rows are `result.decision_data.final_possession` (index of period
labels) and the frames beside it. Let `P` be the decision label immediately
before `T` in that index, when there is one.

| `finished` | Final signal (Card 1) | Signal in progress (Card 2) |
|-----------|-----------------------|-----------------------------|
| `False` | the row at `P`; absent when `T` is the only decision row | the row at `T` |
| `True` | the row at `T` | no row: the next period has no trading day yet |

Worked dates for a monthly model:

| Run date (`model.end_date`) | `T` | `finished` | Card 1 | Card 2 |
|---|---|---|---|---|
| Wed 2026-12-16 | 2026-12-31 | no | November row, for December | December row, for January |
| Fri 2026-10-30 | 2026-10-31 | no | September row, for October | October row, for November |
| Sat 2026-10-31 | 2026-10-31 | yes | October row, for November | none: November not started |
| Mon 2026-11-02 | 2026-11-30 | no | October row, for November | November row, for December |

If `T` is not a label of the decision index, `signals` is `None` (D3). That is
not expected to happen; it is a guard, not a feature.

### D3. Contracts (`src/tassall/contracts.py`)

Four new frozen dataclasses, placed after `CurrentModelSignal`. The existing
`SignalScoreRow`, `SignalContextTable` and `CurrentModelSignal` are not
changed.

```python
@dataclass(frozen=True)
class PeriodSignalRow:
    """One scored asset in a period signal table."""

    place: int        # 1-based position, best first
    ticker: str
    score: float
    is_marked: bool   # possession table: a Gate 1 winner; selection table: held


@dataclass(frozen=True)
class PeriodSignalTable:
    """One universe's scores for one period, best first."""

    universe: str     # "possession" | "offensive" | "defensive"
    weighting: str    # "PERF" | "RANK"
    rows: tuple[PeriodSignalRow, ...]


@dataclass(frozen=True)
class PeriodSignal:
    """A model's decision for one period, with the facts behind it."""

    period_end: date              # label of the period the scores come from
    target_end: date              # label of the period the decision applies to
    is_final: bool
    prices_through: date | None   # last trading day used; None = no trading day yet
    stance: str | None            # "offensive" | "defensive"; None = no decision
    holdings: tuple[tuple[str, float], ...]   # (ticker, weight), display order
    possession_mode: str          # "ABSOLUTE" | "BREADTH"
    risk_free: str                # risk-free ticker
    breadth_count: int | None
    breadth_threshold: int | None
    override_cause: str | None    # "period_loss_screen" | "no_eligible_offensive"
    screened_out: tuple[str, ...]
    awaiting: tuple[str, ...]
    tables: tuple[PeriodSignalTable, ...]


@dataclass(frozen=True)
class ModelSignals:
    """The final and in-progress signals of a monthly tactical model."""

    final: PeriodSignal | None    # None = no finished period yet
    current: PeriodSignal         # prices_through is None when not started
```

`ModelTradesReport` gains `signals: ModelSignals | None = None` as its last
field. Update its docstring: `signals` is the report-site view of the same
decisions; `current_signal` is unchanged and remains what the workbook reads.

### D4. Analytics (`src/tassall/analytics/analytics.py`)

`_compute_trades_report` sets `signals=_build_model_signals(result, model,
finished)`, passing the same `finished` value it used for `period_partial`.

**A `PeriodSignal` built from a decision row at label `L`:**

- `period_end = L.date()`; `target_end` is the next period label,
  `(L + to_offset(model.trading_frequency)).date()`.
- `prices_through`: the last day in `result.price_data.trading_calendar` that
  is on or before `L` and after the previous decision label (after the start
  of the calendar when `L` is the first label). `None` if there is none.
- `stance`: `final_possession` at `L`, or `None` when it is NaN.
- `holdings`: from `_canonicalize_holdings(final_assets.loc[L].tolist())`, the
  display-ordered `(ticker, weight)` pairs; empty when it returns `None`.
- `possession_mode` from `model.taa_config`; `risk_free` is
  `model.risk_free_ticker.ticker`.
- `override_cause`: `decision_data.decisions.loc[L, "override_cause"]`, with
  NaN and `None` both read as `None`.
- `screened_out`: when `decision_data.offensive_screen` is not `None`, the
  space-separated names in its `screened_out` column at `L`, as a tuple;
  otherwise empty.
- `awaiting`: only for the row at `T`: the tickers of
  `result.price_data.coverage_gaps` whose `gap_type == "partial"`, in that
  order (the rule `_build_current_model_signal` uses). Empty for any other row.
- `tables`: for each `Universe` in enum order whose indicator frame exists and
  is not empty, take the `lbp_score` row at `L` and build the table with the
  existing `_build_signal_context_table(scores, universe, model, stance,
  selected_assets)`, where `selected_assets` are the holding tickers and a
  `None` stance is passed as `""`. Convert its rows to `PeriodSignalRow`:
  `place` is the 1-based position in that already sorted list; `ticker` and
  `score` are copied.
  - Selection tables (`offensive`, `defensive`): `is_marked` is the helper's
    `is_selected`.
  - Possession table: `is_marked` is the value of
    `result.signal_data.possession_winners` at `L` for that ticker; `False`
    when the frame is `None`, the label is missing or the ticker is not a
    column.
  - `breadth_count` and `breadth_threshold` are copied from the possession
    table the helper returns.

**The empty in-progress signal** (when `finished`): `period_end` is the label
after `T`, `target_end` the label after that, `is_final=False`,
`prices_through=None`, `stance=None`, empty `holdings`, `tables`,
`screened_out` and `awaiting`, `override_cause=None`, breadth fields `None`,
`possession_mode` and `risk_free` from the model.

**Assembly:** per D2. `is_final` is `True` for the final signal and `False`
for the current one.

Keep each new function at cyclomatic complexity 10 or less; split helpers as
needed. `_compute_trades_report` is at 7 and `_build_current_model_signal` at
8; the latter is not to be modified.

### D5. Page text is composed in `web.py`

Every title, line and sentence on the two cards is a string composed in
`src/tassall/presentation/web.py` from the D3 facts, so it is unit-tested in
Python. `site.js` renders strings and tables and decides nothing about
wording. `web.py` formats and assembles; it computes no figure.

Formatting helpers:

- Month: `"November 2026"` from a date (`%B %Y`).
- Day: `"Nov 30, 2026"` (`%b`, day without leading zero, year).
- List: `"A"`, `"A and B"`, `"A, B and C"`.
- Holdings text `H`: the tickers joined as a list when all weights are equal;
  otherwise each as `"<ticker> <weight as whole percent>"`, joined the same way.

In the sentences below, `is`/`holds` are used on the final card and
`would be`/`would hold` on the provisional card. `S` is the period of
`period_end` and `N` the period of `target_end`, as month names.

**Titles and the line under them**

| Card | Title | Line under it |
|------|-------|---------------|
| Final | `<S> signals for <N>` | `Final. Prices through <day>.` |
| Current, with data | `Current data (as of <day>) for <N>` | `Provisional until <S> is finished.` |
| Current, not started | `Current data for <N>` | `Provisional until <S> is finished.` |
| Final absent | `Final signal` | (empty) |

`<day>` is `prices_through`. A final card whose `prices_through` is `None`
reads `Final.` only.

**Messages.** When a card has a message it shows the message in place of the
banner and steps:

| Case | Message | Tables |
|------|---------|--------|
| Current signal not started (`prices_through is None`) | `<S> has not started trading. The <final S> signals are the latest.` | none |
| `awaiting` is not empty | `Waiting for prices for <list>. The scores below are incomplete, so no pick is shown.` | all tables, under the headings "Possession scores", "Offensive scores", "Defensive scores", with no row marked |
| `stance is None` (and neither case above) | `No signal is available for <S>.` | none |
| Final absent | `No finished period yet.` | none |

**Banner** (no message): the stance word, capitalised, as the label, then:

- Final: `Hold <H> for <N>`
- Provisional: `Leaning to <H> for <N>`
- No holdings: `No eligible asset for <N>`

**Step 1, heading "Offensive or defensive?"**: the possession table, then one
sentence. `W` is the list of marked possession tickers other than `risk_free`.

| Case | Sentence |
|------|----------|
| `ABSOLUTE`, stance offensive, `W` not empty | `<W> beats <rf>, so the model is offensive.` (`beat` for several) |
| `ABSOLUTE`, stance defensive, `override_cause` not `no_eligible_offensive` | `Nothing beats <rf>, so the model is defensive.` |
| `ABSOLUTE`, `override_cause == "no_eligible_offensive"`, `W` not empty | `<W> beats <rf>, but no offensive asset is eligible, so the model falls back to defensive.` (provisional: `would fall back`) |
| `BREADTH`, no fallback | `<count> gate asset is positive and <threshold> is needed, so the model is <stance>.` (`assets are` / `are needed` by number) |
| `BREADTH`, `override_cause == "no_eligible_offensive"` | `<count> gate assets are positive and <threshold> are needed, but no offensive asset is eligible, so the model falls back to defensive.` |
| anything else | `The model is <stance>.` |

Row tag on marked possession rows: `Winner` for `ABSOLUTE`, `Positive` for
`BREADTH`.

**Step 2, heading "Offensive pick" or "Defensive pick"** (by stance): the
table of the stance's universe, then one sentence. Marked rows carry the tag
`Selected`.

| Case | Sentence |
|------|----------|
| no holdings | `No asset is eligible, so the model holds nothing.` |
| `override_cause == "period_loss_screen"` and `screened_out` not empty | `The one-period loss screen passed over <list>, so the model holds <H>.` |
| one holding, and it is the row at place 1 | `<X> has the best score, so the model holds <X>.` |
| `k` holdings (k > 1), and the marked rows are exactly places 1 to k | `The model holds the <k> best scores: <H>.` |
| anything else | `The model holds <H>.` |

**The side not used:** heading `<Other> assets` with the note `(not used)`,
the other universe's table, dimmed, no row marked. Omitted when that universe
has no table.

**Score column header:** `Score (higher is better)` for `PERF`,
`Score (lower is better)` for `RANK`. Rows are already best first in both.

**Summary line** for the Summary tab's pointer card (D7):

- Final signal with no message: `Final signal: hold <H> for <N> (<stance>).`,
  or `Final signal: no eligible asset for <N> (<stance>).`
- Otherwise the final card's message.

### D6. Report data (`src/tassall/presentation/web.py`)

`_signal` and the payload key `signal` are removed. `_report_results` gets
`signals=_signals(trades)`, where `_signals` returns `None` for a missing
report or missing `signals`. This removes one branch from `_report_results`,
which is at complexity 10 today.

```
signals = {
  "summary": str,
  "final": card,
  "current": card,
}
card = {
  "title": str, "sub": str,
  "message": str | None,
  "stance": "offensive" | "defensive" | None,     # banner label; None with a message
  "call": str | None,                              # banner text
  "steps": [ {"heading": str, "table": table, "result": str | None}, ... ],
  "unused": {"heading": str, "table": table} | None,
}
table = {
  "score_label": str,
  "weighting": "PERF" | "RANK",
  "tag": str,                                      # tag for marked rows
  "rows": [[place, ticker, score, marked], ...],
}
```

With the "waiting for prices" message, the tables go in `steps` with their
"... scores" headings, `result` `None` and every `marked` false; `unused` is
`None`. With any other message `steps` is empty and `unused` is `None`.

### D7. Report page (`site.js`)

- **Tab.** When `R.signals` is present, a tab with id `signals` and label
  "Signals" is added directly after Summary. It holds one `div.grid2` with the
  final card first and the current card second. `grid2` already puts them side
  by side on a wide window and stacks them on a narrow one.
- **Card.** Title (`h2`), the line under it, then either the message or the
  banner, the numbered steps and the unused block, as in the mock.
- **Tables.** Columns `#`, `Asset`, and the score under `score_label`. Scores
  are formatted as today: two-decimal percent for `PERF`, decimal for `RANK`.
  A marked row is highlighted and carries its tag after the ticker.
- **Long tables.** A table with more than 10 rows shows the rows at places 1
  to 10 plus any marked row beyond them, in place order, and a "Show all <n>"
  control that reveals the remaining rows. Position numbers are the `place`
  values from the data, never counted by the page.
- **Summary tab.** "Where it stands now" keeps its heading and its existing
  first line built from the open trade ("Holding <asset> (<stance>) since
  <month>"). Its second line is `R.signals.summary`. A link "See the Signals
  tab" switches to that tab. The collapsed score tables, the
  "Signal for next <unit>" line and the "Current Model Signal - as of" line
  are removed. The card is shown when `R.signals` is present.
- The page computes nothing: no counting, ranking, comparing scores or date
  arithmetic. `site.js` keeps its existing style (camelCase helpers, `var`,
  no build step).

### D8. Styles (`site.css`)

Move the rules in the mock's `#357 mock` block into `site.css`, keeping their
names and values: `.sigcard h3` and its `.step` and `.unused` forms, `.call`
with `.stance` and `.what`, `table.sig` with `td.num`, `tr.win td`, `.pick`
and `.dim`, `.result`, `.nodata`. Do not add `.mocknote`.

The highlighted row must win over the #358 stripe: the stripe rule is written
with `:where()` so that it does. Remove the `.cols` rules if nothing else
uses them once the collapsed score tables are gone.

## Implementation

Order: `contracts.py`, then Analytics (D1 helper first, with the trades tab's
tests still green before anything else is added), then `web.py`, then the
page. One or more commits on the branch; no staging across PRs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Analytics** (`tests/analytics/test_analytics.py`, beside the current-signal
tests, using the same result-building helpers):

- D1 boundary: `end_date` one day before `T` gives not finished; equal to `T`
  and one day after give finished.
- The trades tab is unchanged: for `signal_close`, the open trade's
  `is_partial` equals `not finished` in each boundary case; for an open
  `next_close` run that is finished by the calendar, `is_partial` is still
  `True` while `signals.final` is the row at `T`.
- Not finished: `final` is the row before `T`, `current` the row at `T`, with
  the right `period_end`, `target_end` and `is_final`.
- Finished: `final` is the row at `T`; `current` has the next two labels,
  `prices_through is None`, `stance is None` and no tables.
- A single decision row, not finished: `final is None`.
- A NaN terminal stance on a finished run: `final.stance is None`.
- `prices_through` is a `trading_calendar` day: with a non-trading row stamped
  on a weekend month-end label, it is the Friday before, not the label.
- `T` absent from the decision index: `signals is None`.
- Marks and places: `ABSOLUTE` offensive (one and several possession assets),
  `ABSOLUTE` defensive (risk-free marked), `BREADTH` with its count and
  threshold, selection rows marked from holdings, places 1 to n, and a `RANK`
  table listed lowest first.
- `possession_winners is None` gives no possession marks and no error.
- Loss screen row: `override_cause == "period_loss_screen"` and the
  `screened_out` tuple. Fallback row: `override_cause ==
  "no_eligible_offensive"`.
- `awaiting` is set only on the signal built from the row at `T`.
- Every existing `current_signal` test passes unmodified.

**Web** (`tests/presentation/test_web.py`), on hand-built `ModelSignals`:

- Titles and lines for the Dec 16, Oct 31 and Nov 2 rows of the D2 table.
- Each Step 1 and Step 2 sentence in D5, in its final and provisional form,
  including singular and plural, the fallback and the plain "anything else"
  sentence.
- Each message case, with the tables and marks D5 prescribes.
- Holdings text with equal and with unequal weights; the banner with no
  holdings.
- Tags (`Winner`, `Positive`, `Selected`) and both score labels.
- The summary line in each case.
- The report payload has `signals` and no `signal` key; a report with no
  trades report has `signals` `None`.
- Replace the existing `web._signal` test.

**Contracts** (`tests/test_contracts.py`): `ModelTradesReport.signals`
defaults to `None`; the four new records are frozen.

**Excel** (`tests/presentation/test_excel.py`): no test changes. The workbook
output for a model with a trades report is byte-for-byte what it was.

**Browser checks** (Claude at `/review-implementation`, headless Edge, light
and dark; Codex is not required to drive a browser):

1. Engine-root `tassall --publish`: each monthly tactical report has a Signals
   tab between Summary and Active Returns; the weekly model, benchmarks and
   fixed portfolios have none.
2. The two cards sit side by side at full width and stack in a narrow window.
3. Titles, lines, banners and sentences match D5 for the run date, and both
   cards print a prices-through date.
4. A marked row is highlighted with its tag and is not striped over.
5. A table with more than 10 rows shows ten, plus any marked row beyond them,
   and "Show all" reveals the rest with the data's place numbers.
6. Publishing with `end_date` set to a month's last calendar day shows that
   month on Card 1 as final and the "has not started trading" message on
   Card 2.
7. The Summary card shows its two lines and the link switches to the Signals
   tab; no collapsed scores remain.
8. No script error on any report page.

**Real CLI run (Codex).** `tassall TDM` prints the same figures as on `main`,
and `tassall TDM --excel-results` writes a workbook whose Model Trades sheet
is unchanged. Engine-root `tassall --publish` exits 0.

## Constraints

- **Zero computation in Presentation.** `web.py` and `site.js` compute no
  figure. Places, marks, counts, dates and the finished answer all come from
  Analytics.
- **Layer boundaries.** Analytics reads `BacktestResult` only. `web.py` reads
  `ModelTradesReport.signals` only; it does not read `decision_data`,
  `signal_data` or `indicator_data`.
- **All dataclasses stay in `contracts.py`.**
- **No change to existing outputs.** Every figure, the trades list, the
  workbook, the console block and the summary CSV are identical. In
  particular `is_partial`, `as_of` and `current_signal` keep their values.
- **xenon:** max-absolute B, cyclomatic complexity <= 10. `_report_results`
  is at 10 and must not grow.
- **Naming.** Python stays `snake_case`.
- **No outside files** on the page, and **no em-dashes** anywhere; use plain
  hyphens.

## Docs

Update in this change:

- `docs/layers/analytics.md`: the two signals, which rows they come from, the
  shared finished test and its calendar meaning, the `PeriodSignal` facts.
- `docs/layers/presentation.md`: the Signals tab, that card text is composed
  in `web.py`, the long-table rule, the Summary pointer card, and the known
  limits (calendar alignment, part-day prices not detected).
- `docs/USAGE.md`: a short paragraph in the publish section on reading the
  two cards.
- Contract docstrings as given in D3.

Left to `/close-issue` (Claude): the decision-log entry in
`docs/decisions/2026-12.md` with its `docs/DECISIONS.md` index line. It
records calendar alignment as the chosen rule and that this replaces the #346
spec's "Where it stands now" card contents.

## Files

- `src/tassall/contracts.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js`
- `src/tassall/presentation/site_assets/site.css`
- `tests/analytics/test_analytics.py`
- `tests/presentation/test_web.py`
- `tests/test_contracts.py`
- `docs/layers/analytics.md`
- `docs/layers/presentation.md`
- `docs/USAGE.md`
- `issues/357-feat-report-signals-tab/signals-mock.html` (reference only; do
  not edit)

## Deferred

- Weekly and daily tactical models (no trades report today).
- Sleeve holdings and signals on a blend's report (#360).
- A holiday-aware "no trading day remains" rule for finishing a period.
- Detecting a part-day price from a source that reports while the market is
  open. The owner plans to publish at 6 am, before the market opens.
- The underlying gap in which a run whose last price row is a non-trading
  month-end stamp from the inflation series has an all-NaN terminal decision
  row. This spec only makes the card say "No signal is available"; fixing the
  row is a separate issue.
- Score history or a "trending" view.
- The same two-signal view in the Excel workbook.

## Review log

(none yet)
