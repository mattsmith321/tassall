# Signals tab on tactical reports, with final and in-progress signals (#357)

**Type:** feat - Analytics supplies a model's final and in-progress signals,
and the published report shows them on a Signals tab
**Files:** `src/tassall/contracts.py`, `src/tassall/analytics/analytics.py`,
`src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #358 (merged, PR #359, main `443e497`)
**Branch:** feat/report-signals-tab  (this PR closes #357)
**Status:** GO v5 (approved for implementation)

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

The cards state the model's **decisions**. They never claim that a trade was
filled: under `next_close` execution the fill happens at a later session than
the decision.

The file `signals-mock.html` in this folder is the approved design reference
for layout, order, emphasis and styling. Where this spec and the mock differ
on wording or behaviour, this spec wins.

## Scope

In scope:

- Analytics builds both signals and the "is this period finished" answer, and
  carries them on the trades report.
- The Signals tab on the report page of every model that has a trades report
  (monthly tactical models: XDM and BAA with `trading_frequency == "ME"`),
  whenever it has signals to show. A trades report whose `signals` is `None`
  (D2: no eligible decision) has no Signals tab.
- The Summary tab's "Where it stands now" card becomes a short pointer.
- The finished test stops trusting an end date that lies in the future, for
  the Signals tab and the Model Trades tab alike (D1).
- Docs and tests for the above.

Out of scope (do not implement):

- Weekly and daily tactical models. They have no trades report and no signal
  today, and that does not change.
- A blend's report (#360), single funds and fixed portfolios. None gets a
  Signals tab.
- Any change to how signals, decisions or trades are computed, or to any
  existing figure, other than the one stated in D1.
- The Excel workbooks and the console. `ModelTradesReport.current_signal`
  and everything that reads it stay exactly as they are. The one exception is
  the D1 correction: the workbook renders the same trade records, so for a
  run with a future end date its Model Trades sheet shows the corrected
  partial end and as-of date.
- A trading-holiday calendar, or any attempt to tell a part-day price from a
  closing price.
- Score history or any "trending" view.
- The models page.

## Design

### D1. When a period is finished: one shared test

**The as-of date.** A period is judged against the run's as-of date:

```python
as_of = min(model.end_date, run_context.timestamp.date())
```

`model.end_date` alone is not enough. Model Store marks a run open whenever
its end date is today or later, and an explicit future end date survives
(`_finalize_open_run`). With `end_date: 2030-01-01` and a run today, the end
date says every period up to 2030 is finished although the data stops today.
The run date caps it.

`run_context.timestamp` is the naive local wall-clock time the Orchestrator
creates with `datetime.now()` after Simulation and immediately before
Analytics (the Analytics fallback `_resolve_run_context` does the same). Use
its `.date()` as it is; do not convert time zones. The `RunContext` docstring
says UTC, which the code has never done: correct the docstring to say naive
local time taken at that instant, and change no code there.

Model Store fixes its own `today` when it is constructed, and that date can be
injected. A replay with an injected date, or a run that crosses midnight, can
therefore classify `open_run` on one date and report on another. That is
accepted: the cap never changes a run whose end date is not in the future.

**The test.** One module-level helper in `analytics.py`:

```python
def _period_finished(as_of: date, label: pd.Timestamp) -> bool:
    """True once the as-of date reaches the period's last calendar day."""
    return as_of >= label.date()
```

**Where it is applied.** `AnalyticsLayer.compute` works out `as_of` once and
passes it through `_compute_gated_trades_report` to `_compute_trades_report`.
Both gain a keyword parameter `as_of: date | None = None`; `None` means
`model.end_date`, so existing direct callers and tests keep their behaviour.

- **Model Trades tab:** `period_partial = not _period_finished(as_of,
  live_index[-1])`, replacing `model.end_date < live_index[-1].date()`. The
  terminal-episode guard, `open_partial`, and the `is_open`, `is_partial` and
  `as_of` assignments are otherwise untouched.
- **Signals tab:** the same helper on the last eligible decision label (D2).

Each tab applies the test to its own last period. Those are the same period
except in two cases, both covered by D2: when Simulation clips the live tail,
the trades list ends earlier than the decisions; and when the input holds
decisions later than the as-of period, the Signals tab stops at the as-of
period while the trades list runs on.

**What changes for the trades tab, and what does not.** For every run whose
end date is not in the future, `as_of == model.end_date` and the trades tab,
the workbook and the console are identical to today. For an open run with an
explicit future end date, the open trade in an unfinished period now reads
partial, with its `as_of` price date, where today it reads closed; `is_open`
stays true. The owner approved this as a correction. No model in the engine's `configs/` has a future end
date.

**The Signals tab ignores `open_partial`.** An open `next_close` run can show
a partial trade beside a final signal: the trade's return is not known until
the next period's first close, but the decision is settled at period end.

This is calendar alignment, chosen by the owner over a holiday-aware rule. Its
known consequences are accepted and are not to be "fixed":

- A month ending on a weekend day becomes finished on that calendar day, not
  on the Friday before.
- On the last calendar day of a month the month counts as finished even if
  that day's close is not in the data. The cards print the date of the last
  prices used, so the reader can see it.

### D2. Which rows the two signals come from

The signals are read from the **decision index**,
`result.decision_data.final_possession.index`.

**Only decisions up to the as-of period count.** The as-of period's label is
`to_offset(model.trading_frequency).rollforward(pd.Timestamp(as_of))`, the
month-end of the as-of date for `ME`. The eligible labels are the decision
labels on or before it. Let `T` be the last eligible label and `P` the
eligible label immediately before `T`, when there is one.
`finished = _period_finished(as_of, T)`. With no eligible label,
`signals = None`.

The input can hold decisions later than the as-of period: Analytics accepts a
dated `RunContext`, and Market Data bounds prices by the requested end, not by
the report date. Without this step an unfinished month could be labelled
final. With an as-of date of March 15 and decisions through April 30, `T` is
March 31 and not finished, so February is final, March is provisional, and
April supplies neither card. A same-month stamp later than the as-of date is
still allowed (D4, `prices_ahead`).

This guarantees `prices_through <= period_end <= as_of` for every final
signal. It applies to the Signals tab only; the trade records and the
workbook's signal are not filtered.

Do not take `T` from `result.period_returns`. Simulation can drop the last
live period while its decision exists: with `next_close` execution, a
historical `end_date` of 2024-03-31 and prices through March 29, the last
decision label is March 31 and the last live return is February 29
(`_clip_unexecutable_tail`; `_clip_dead_periods` can do the same). The cards
must describe the March decision, and must not say March has not started.

| `finished` | Final signal (Card 1) | Signal in progress (Card 2) |
|-----------|-----------------------|-----------------------------|
| `False` | the row at `P`; absent when `T` is the only decision row | the row at `T` |
| `True` | the row at `T` | no row: this run has no decision for the next period |

Worked dates for a monthly model:

| As-of date | `T` | `finished` | Card 1 | Card 2 |
|---|---|---|---|---|
| Wed 2026-12-16 | 2026-12-31 | no | November row, for December | December row, for January |
| Fri 2026-10-30 | 2026-10-31 | no | September row, for October | October row, for November |
| Sat 2026-10-31 | 2026-10-31 | yes | October row, for November | no row (November, upcoming) |
| Mon 2026-11-02 | 2026-11-30 | no | October row, for November | November row, for December |
| 2024-03-31 (a closed run), `next_close`, prices to Mar 29 | 2024-03-31 | yes | March row, for April | no row (April, not upcoming) |
| 2020-05-31, last decision label 2020-04-30 | 2020-04-30 | yes | April row, for May | no row (May, not upcoming) |
| 2020-03-15, decision labels through 2020-04-30 | 2020-03-31 | no | February row, for March | March row, for April |

An empty decision index gives `signals = None`.

**A missing decision row says what this run reported, not when a month
started trading.** The decision index follows the possession score grid, which
is not always the month of the last price row. With a day-unit possession
lookback, a last canonical observation of April 17, 2020 and an inflation-only
row stamped May 31, the last decision label is April 30 even when the as-of
date is May 31 (the last row of the table above). The cards must not say May
"has not started". D3 therefore records whether the period with no row is
still **upcoming** on the as-of date, and D5 words the two cases differently.
An `ME` label can also postdate the last observation inside its own month;
that is the ordinary in-progress case and needs nothing special.

Allocation's single `shift(1)` and `signal_period` are what make the decision
at one label the target for the next period; this is why Card 1 on an
unfinished run describes the current holding period.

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
    is_started: bool              # False only for a period with no decision row
    is_upcoming: bool             # no row on an open run whose next period has not begun
    prices_through: date | None   # last calendar day in the period; None if none
    prices_ahead: bool            # prices_through is later than the as-of date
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
    current: PeriodSignal         # is_started False when the period has no row
```

`is_started` and `prices_through` are separate facts on purpose. A real
decision row can have no trading day in its period (an empty calendar, or a
month with no observation); that is not the same as a period with no decision
row. `is_upcoming` separates a period that has not begun by the calendar from
one this run simply has no decision for. `prices_ahead` flags a date that is
a period stamp, not an observation the run could have seen (D4).

`ModelTradesReport` gains `signals: ModelSignals | None = None` as its last
field. Update its docstring: `signals` is the report-site view of the same
decisions; `current_signal` is unchanged and remains what the workbook reads.

### D4. Analytics (`src/tassall/analytics/analytics.py`)

`_compute_trades_report` sets `signals=_build_model_signals(result, model,
as_of)`.

**Read every frame by label.** Each fact for a signal at label `L` is read at
`L` with a label lookup. Never read "the last row" or "the row before the
last" of any frame: the frames do not all end at the same label (a universe
using day or week lookbacks is cut to the canonical calendar before
resampling, while one using month lookbacks can keep one more month from the
outer price index). A frame that has no row at `L` contributes nothing; it is
never replaced by a neighbouring row.

**The period of `L`** is the half-open interval `(L - one period, L]`, where
one period is `to_offset(model.trading_frequency)`. It is defined by the
period itself, not by the previous decision label.

**A `PeriodSignal` built from the decision row at `L`:**

- `period_end = L.date()`; `target_end = (L + one period).date()`;
  `is_started = True`; `is_upcoming = False`.
- `prices_through`: the last day of `result.price_data.trading_calendar` that
  falls in the period of `L`; `None` when there is none. A single observation
  in the period counts.
- `prices_ahead`: `True` when `prices_through` is later than `as_of`. Market
  Data windows prices to the requested end, and a month-native source stamps
  its observation on the month-end, so on a run with a future end date the
  calendar's last day can be a period stamp later than the run itself. The
  date is reported as it is and flagged; it is never capped, because the
  scores were derived from that row.
- `stance`: `final_possession` at `L`, or `None` when it is NaN.
- `holdings`: the holdings component of
  `_canonicalize_holdings(final_assets.loc[L].tolist())`, in its display order
  and with its weights (slots `A, A, B` give `A` at two thirds and `B` at one
  third); empty when it returns `None`.
- `possession_mode` from `model.taa_config`; `risk_free` is
  `model.risk_free_ticker.ticker`.
- `override_cause`: the `override_cause` value of `decision_data.decisions` at
  `L`; `None` when the frame has no such column, no row at `L`, or the value
  is NaN or `None`.
- `screened_out`: the space-separated names in the `screened_out` column of
  `decision_data.offensive_screen` at `L`, as a tuple; empty when the frame is
  `None` or has no row at `L`.
- `awaiting`: the tickers of `result.price_data.coverage_gaps` with
  `gap_type == "partial"` whose `window_end` (the price anchor Market Data
  records for a partial gap) falls in the period of `L`, in list order. A gap
  anchored in March must not suppress a February pick.
- `tables`: for each `Universe` in enum order whose indicator frame exists,
  is not empty and has a row at `L`, take that frame's `lbp_score` row at `L`
  and build the table with the existing
  `_build_signal_context_table(scores, universe, model, stance,
  selected_assets)`, where `selected_assets` are the holding tickers and a
  `None` stance is passed as `""`. A universe with no row at `L` has no table.
  Convert the helper's rows to `PeriodSignalRow`: `place` is the 1-based
  position in that already sorted list; `ticker` and `score` are copied.
  - Selection tables (`offensive`, `defensive`): `is_marked` is the helper's
    `is_selected`.
  - Possession table: `is_marked` is the value of
    `result.signal_data.possession_winners` at `L` for that ticker; `False`
    when the frame is `None`, has no row at `L`, or has no such column.
  - `breadth_count` and `breadth_threshold` are copied from the possession
    table the helper returns; `None` when there is no possession table.

**The signal with no row** (when `finished`): `period_end = (T + one
period).date()`, `target_end = (T + two periods).date()`, `is_final=False`,
`is_started=False`, `is_upcoming = model.open_run and as_of <= T.date()`
(the period after `T` begins the day after `T`; a run pinned to a past end
date is never upcoming, because it has no later decision for the plain reason
that it stops there), `prices_through=None`, `prices_ahead=False`,
`stance=None`, empty `holdings`,
`tables`, `screened_out` and `awaiting`, `override_cause=None`, breadth fields
`None`, `possession_mode` and `risk_free` from the model.

**Assembly:** per D2. `is_final` is `True` for the final signal and `False`
for the current one.

Rank, breadth and period arithmetic stay here. Keep each new function at
cyclomatic complexity 10 or less; split helpers as needed.
`_compute_trades_report` is at 7 and `_build_current_model_signal` at 8; the
latter is not to be modified.

### D5. Page text is composed in `web.py`

Every title, line and sentence on the two cards is a string composed in
`src/tassall/presentation/web.py` from the D3 facts, so it is unit-tested in
Python. `site.js` renders strings and tables and decides nothing about
wording. Formatting a date as a month name and choosing a sentence from the
supplied places and marks are presentation work; `web.py` computes no figure.

Formatting helpers:

- Month: `"November 2026"` from a date (`%B %Y`).
- Day: `"Nov 30, 2026"` (`%b`, day without leading zero, year).
- List: `"A"`, `"A and B"`, `"A, B and C"`.
- Holdings text `H`: the tickers joined as a list when all weights are equal;
  otherwise each as `"<ticker> <weight as whole percent>"`, joined the same
  way (`A 67% and B 33%`).

In the sentences below, `is`/`holds` are used on the final card and
`would be`/`would hold` on the provisional card. `S` is the period of
`period_end` and `N` the period of `target_end`, as month names.

**Titles and the line under them**

| Card | Title | Line under it |
|------|-------|---------------|
| Final, with a prices date | `<S> signals for <N>` | `Final. Prices through <day>.` |
| Final, no prices date | `<S> signals for <N>` | `Final.` |
| Current, started, with a prices date, not `prices_ahead` | `Current data (as of <day>) for <N>` | `Provisional until <S> is finished.` |
| Current, started, `prices_ahead` | `Current data (stamped <day>) for <N>` | `Provisional until <S> is finished.` |
| Current, started, no prices date | `Current data for <N>` | `Provisional until <S> is finished.` |
| Current, no row, `is_upcoming` | `Current data for <N>` | `Provisional until <S> is finished.` |
| Current, no row, not upcoming | `Current data for <N>` | (empty) |
| Final absent | `Final signal` | (empty) |

`<day>` is `prices_through`. "Stamped" replaces "as of" when the date is a
period stamp later than the run: the card must not present it as a day the
run observed. A missing date implies `prices_ahead` is false. A final signal
cannot have `prices_ahead`: D2 guarantees its period ended on or before the
as-of date.

**Messages.** When a card has a message it shows the message in place of the
banner and steps. The first matching row applies:

| Case | Message | Tables |
|------|---------|--------|
| Final absent | `No finished period yet.` | none |
| Current, no row, `is_upcoming` | `<S> has not started.` | none |
| Current, no row, not upcoming | `This run has no signal for <S>.` | none |
| `awaiting` is not empty | `Waiting for prices for <list>. The scores below are incomplete, so no pick is shown.` | every table present, under the headings "Possession scores", "Offensive scores", "Defensive scores", with no row marked |
| `stance is None` | `No signal is available for <S>.` | none |

For both no-row messages, the sentence `The <final S> signals are the
latest.` is appended when, and only when, the final card shows its decision:
the final signal exists, has a stance and has an empty `awaiting`. A final
card that is itself showing a message must not be pointed to as "the latest".

"Has not started" is a calendar statement, true when the period begins after
the as-of date. It replaces the wording "has not started trading" agreed at
review, which the engine cannot establish. When the period has already begun
by the calendar, the card says only what the run contains.

**Banner** (no message): the stance word, capitalised, as the label, then:

- Final: `Hold <H> for <N>`
- Provisional: `Leaning to <H> for <N>`
- No holdings: `No eligible asset for <N>`

**Step 1, heading "Offensive or defensive?"**: the possession table when
there is one, then one sentence. For `ABSOLUTE`, `W` is the list of marked
possession tickers other than `risk_free`. The first matching row applies:

| Case | Sentence |
|------|----------|
| `ABSOLUTE`, `override_cause == "no_eligible_offensive"`, `W` not empty | `<W> beats <rf>, but no offensive asset is eligible, so the model falls back to defensive.` (`beat` for several; provisional: `would fall back`) |
| `ABSOLUTE`, stance offensive, `W` not empty | `<W> beats <rf>, so the model is offensive.` (`beat` for several) |
| `ABSOLUTE`, stance defensive, the `risk_free` row is marked | `Nothing beats <rf>, so the model is defensive.` |
| `BREADTH`, `override_cause == "no_eligible_offensive"`, a breadth count present | `<count> gate assets are positive and <threshold> are needed, but no offensive asset is eligible, so the model falls back to defensive.` (`asset is` / `is needed` by number, as in the next row; provisional: `would fall back`) |
| `BREADTH`, a breadth count present | `<count> gate asset is positive and <threshold> is needed, so the model is <stance>.` (`assets are` / `are needed` by number) |
| anything else | `The model is <stance>.` |

"Nothing beats `<rf>`" is used only with the evidence of a marked risk-free
row. When the risk-free score is missing the Signal layer returns defensive
and marks nothing; no comparison took place, and the plain sentence applies.

Row tag on marked possession rows: `Winner` for `ABSOLUTE`, `Positive` for
`BREADTH`. In a `BREADTH` table every marked row keeps its tag, including the
risk-free asset when it is configured as a gate asset.

**Step 2, heading "Offensive pick" or "Defensive pick"** (by stance): the
table of the stance's universe when there is one, then one sentence. Marked
rows carry the tag `Selected`. The first matching row applies:

| Case | Sentence |
|------|----------|
| no holdings | `No <stance> asset is eligible, so the model holds nothing.` |
| stance offensive, `override_cause == "period_loss_screen"`, `screened_out` not empty | `The one-period loss screen passed over <list>, so the model holds <H>.` |
| one holding, and the table's row at place 1 is marked | `<X> has the best score, so the model holds <X>.` |
| `k` holdings (k > 1), and the marked rows are exactly places 1 to k | `The model holds the <k> best scores: <H>.` |
| anything else | `The model holds <H>.` |

The loss-screen sentence names only the assets actually passed over. A
defensive row can carry an offensive screen record that did not decide the
holding, which is why the sentence also requires an offensive stance.

**The side not used:** heading `<Other> assets` with the note `(not used)`,
the other universe's table, dimmed, no row marked. Omitted when that universe
has no table.

**Score column header:** `Score (higher is better)` for `PERF`,
`Score (lower is better)` for `RANK`. Rows are already best first in both.

**Summary line** for the Summary tab's pointer card (D7), from the final
signal. The Summary tab shows no scores, so these do not reuse the card
messages:

| Final signal | Summary line |
|---|---|
| absent | `No finished period yet.` |
| `awaiting` not empty | `Final signal: waiting for prices for <list>.` |
| `stance is None` | `Final signal: none available for <S>.` |
| no holdings | `Final signal: no eligible asset for <N> (<stance>).` |
| otherwise | `Final signal: hold <H> for <N> (<stance>).` |

### D6. Report data (`src/tassall/presentation/web.py`)

`_signal` and the payload key `signal` are removed; the shipped Summary card
is their only reader. `_report_results` gets `signals=_signals(trades)`, where
`_signals` returns `None` for a missing report or missing `signals`. Moving
the inline conditional into `_signals` takes `_report_results` from
complexity 10 to 9.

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
  "steps": [ {"heading": str, "table": table | None, "result": str | None}, ... ],
  "unused": {"heading": str, "table": table} | None,
}
table = {
  "score_label": str,
  "weighting": "PERF" | "RANK",
  "tag": str,                                      # tag for marked rows
  "rows": [[place, ticker, score, marked], ...],
}
```

With the "waiting for prices" message, the tables that exist go in `steps`
with their "... scores" headings, `result` `None` and every `marked` false;
`unused` is `None`. With any other message `steps` is empty and `unused` is
`None`. With no message there are always exactly two steps; a step whose
universe has no table has `table` `None` and still carries its sentence.

### D7. Report page (`site.js`)

- **Tab.** When `R.signals` is present, a tab with id `signals` and label
  "Signals" is added directly after Summary. It holds one `div.grid2` with the
  final card first and the current card second. `grid2` already puts them side
  by side on a wide window and stacks them on a narrow one.
- **Card.** Title (`h2`), the line under it when it is not empty, then either
  the banner, the numbered steps and the unused block, as in the mock, or the
  message. With the "waiting for prices" message the score tables in `steps`
  are rendered after the message, each under its heading, without step
  numbers.
- **Tables.** Columns `#`, `Asset`, and the score under `score_label`. Scores
  are formatted as today: two-decimal percent for `PERF`, decimal for `RANK`.
  A marked row is highlighted and carries its tag after the ticker.
- **Long tables.** A table with more than 10 rows shows the rows at places 1
  to 10 plus any marked row beyond them, in place order, and a "Show all <n>"
  control that reveals the remaining rows. `<n>` is the length of the supplied
  rows array, which the #346 display rule allows (counting the rows the page
  itself displays). Position numbers are the `place` values from the data,
  never counted by the page.
- **Summary tab.** "Where it stands now" keeps its heading and its existing
  first line built from the open trade ("Holding <asset> (<stance>) since
  <month>"), shown only when there is an open trade. Its second line is
  `R.signals.summary`. A link "See the Signals tab" switches to that tab. The
  collapsed score tables, the "Signal for next <unit>" line and the "Current
  Model Signal - as of" line are removed. The card is shown when `R.signals`
  is present.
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

Order: `contracts.py`, then Analytics (D1 first, with the trades tab's
existing tests green before anything else is added), then `web.py`, then the
page. One or more commits on the branch; no staging across PRs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Analytics** (`tests/analytics/test_analytics.py`, beside the current-signal
tests). The existing fixtures need local extension: a trading calendar,
per-label possession winners and score rows, and the audit column (the default
decisions frame has no columns).

D1, the finished test and the trades tab:

- As-of one day before `T`: not finished. Equal to `T` and one day after:
  finished.
- A future end date with observations mid-month (run date before the period
  end): not finished; the open trade is `is_partial` with its `as_of`; the
  current signal is the row at `T`.
- For every case with `end_date` on or before the run date, the trades list
  is what it is on `main`: `signal_close`, an open `next_close` run, and a
  pinned historical end date.
- An open `next_close` run that is finished by the calendar: the open trade
  is still `is_partial` while `signals.final` is the row at `T`.
- `_compute_trades_report(result, model)` called without `as_of` behaves as
  before.
- One test through `AnalyticsLayer.compute` with an explicit `RunContext`
  whose timestamp is before a future `end_date`: the report's open trade is
  partial and the current signal is the row at `T`. This catches a missing
  forwarding argument.

D2, row mapping:

- Not finished: `final` is the row before `T`, `current` the row at `T`, with
  the right `period_end`, `target_end`, `is_final` and `is_started`.
- Finished, as-of equal to `T`, on an open run: `final` is the row at `T`; `current` has the
  next two labels, `is_started` false, `is_upcoming` true, `prices_through is
  None`, `stance is None`, no tables.
- A stale run: the as-of date is a full period or more after `T`. `current`
  is the no-row signal with `is_upcoming` false.
- Through the real Indicator, Signal and Decision layers, on the existing
  April 2020 price fixture with an added inflation-only row stamped May 31
  and an as-of date of May 31, in both configurations from review #2: a
  day-unit lookback on the possession universe (last decision label April 30,
  so `current` has no row and is not upcoming), and a day-unit lookback on the
  offensive universe (a May 31 decision label with a NaN stance, so the signal
  at that label has `stance is None`).
- The clipped run in D2 (historical `next_close`, last live return one period
  before the last decision): `final` is the last decision row and the current
  signal is the no-row one for the period after it, not upcoming because the
  run is closed.
- As-of equal to `T` on a closed run (`open_run` false): `is_upcoming` is
  false, and everything else matches the open run.
- A single decision row, not finished: `final is None`.
- An empty decision index: `signals is None`.
- Decisions later than the as-of period are ignored: with an as-of date of
  March 15 and decision labels through April 30, February is `final`, March
  is `current` and provisional, and no fact from the April decision row
  appears on either. April is still the March signal's `target_end`. With
  every decision label later than the as-of period, `signals is None`. Build
  it on the existing April 2020 fixture through `AnalyticsLayer.compute` with
  a `RunContext` dated March 15.
- Every final signal built in these tests satisfies
  `prices_through <= period_end <= as_of` when it has a prices date.
- An empty trade list, and a last trade episode that ends before the terminal
  label: `signals` is still built.

D4, the facts:

- The two signals carry distinct score values taken at their own labels.
- One universe's indicator frame has no row at the signal's label: that
  universe has no table, and no other row's scores appear.
- `prices_through`: the last calendar day in the period; a Saturday month-end
  label with a non-trading row stamped on it gives the Friday; a period with
  one observation gives that day; an empty calendar gives `None` on a started
  signal.
- A single unfinished row with no calendar, and a finished row with no
  stance.
- `prices_ahead`: a future end date with a month-end stamp later than the
  as-of date in the terminal period gives that stamp as `prices_through` with
  `prices_ahead` true; an ordinary run gives false.
- `awaiting`: a partial gap whose `window_end` is in the terminal period
  appears on that signal only; a gap anchored in a later period than the final
  signal does not appear on the final signal.
- Marks and places: `ABSOLUTE` offensive (one and several possession assets),
  `ABSOLUTE` defensive (risk-free marked), a missing risk-free score (nothing
  marked), `BREADTH` offensive with the risk-free asset configured as a gate
  asset (all contributors marked), `BREADTH` defensive with its count and
  threshold, selection rows marked from holdings, places 1 to n, a `RANK`
  table listed lowest first.
- `possession_winners is None` gives no possession marks and no error; a
  decisions frame with no `override_cause` column gives `None`.
- Holdings from duplicate slots (`A, A, B`) keep order and weights.
- Loss screen row and membership fallback row carry their `override_cause`;
  `screened_out` is the tuple of names.
- Every existing `current_signal` test passes unmodified.

**Web** (`tests/presentation/test_web.py`), on hand-built `ModelSignals`:

- Titles and lines for every row of the D5 titles table, including the D2
  examples for Dec 16, Oct 31 and Nov 2.
- Every row of the Step 1 and Step 2 tables, in final and provisional form,
  with singular and plural; the missing-risk-free case gives the plain
  sentence in both forms.
- Every message case with the tables and marks D5 prescribes, including both
  no-row messages, each with and without the "signals are the latest"
  sentence.
- A final signal with a stance and a non-empty `awaiting`, beside a no-row
  current signal: the final card and the Summary line say they are waiting for
  prices, and the current card does not call the final signals "the latest".
- The "stamped" title for `prices_ahead`, and the empty line under a no-row
  card that is not upcoming.
- A step whose table is missing still has its sentence.
- Holdings text with equal and unequal weights; the banner with no holdings.
- Tags (`Winner`, `Positive`, `Selected`) and both score labels.
- Every row of the summary-line table.
- The report payload has `signals` and no `signal` key; a report with no
  trades report has `signals` `None`.
- Replace the `web._signal` serializer test, and update the report test at
  `tests/presentation/test_web.py` that asserts `payload["signal"]`. The
  shared Excel fixture it builds on sets only `current_signal`, so the web
  test supplies its own `ModelSignals`.

**Contracts** (`tests/test_contracts.py`): `ModelTradesReport.signals`
defaults to `None`; the four new records are frozen.

**Excel** (`tests/presentation/test_excel.py`): no test changes.

**Browser checks** (Claude at `/review-implementation`, headless Edge, light
and dark; Codex is not required to drive a browser):

1. Engine-root `tassall --publish`: each monthly tactical report has a Signals
   tab between Summary and Active Returns; the weekly model, benchmarks and
   fixed portfolios have none.
2. The two cards sit side by side at full width and stack in a narrow window.
3. Titles, lines, banners and sentences match D5 for the run date. A
   prices-through date is printed wherever the signal has one.
4. A marked row is highlighted with its tag and is not striped over.
5. A table with more than 10 rows shows ten, plus any marked row beyond them,
   and "Show all" reveals the rest with the data's place numbers.
6. Publishing with `end_date` set to a past month's last calendar day that
   has a decision row (for example `2026-11-30`) shows that month on Card 1 as
   final and "<next month> has not started." on Card 2. A future month-end is
   not a valid input for this check: it is the D1 counterexample.
7. The Summary card shows its two lines and the link switches to the Signals
   tab; no collapsed scores remain.
8. No script error on any report page.

**Real CLI run (Codex).** `tassall TDM` prints the same figures as on `main`.
`tassall TDM --excel-results` writes a workbook whose Model Trades sheet has
the same cells and styles as on `main`; compare the sheet's cells and styles,
not the file's bytes, which carry variable metadata. Engine-root
`tassall --publish` exits 0.

## Constraints

- **Zero computation in Presentation.** `web.py` and `site.js` compute no
  figure. Places, marks, counts, dates and the finished answer all come from
  Analytics.
- **Layer boundaries.** Analytics reads `BacktestResult` only. `web.py` reads
  `ModelTradesReport.signals` only; it does not read `decision_data`,
  `signal_data` or `indicator_data`.
- **All dataclasses stay in `contracts.py`.**
- **No change to existing outputs** for any run whose end date is not in the
  future: every figure, the trades list, the workbook, the console block and
  the summary CSV are identical, and `current_signal` keeps its value in every
  case. The only permitted change is the one stated in D1.
- **xenon:** max-absolute B, cyclomatic complexity <= 10. `_report_results`
  is at 10 and must not grow.
- **Naming.** Python stays `snake_case`.
- **No outside files** on the page, and **no em-dashes** anywhere; use plain
  hyphens.

## Docs

Update in this change:

- `docs/layers/analytics.md`: the two signals, which rows they come from, the
  as-of date and the shared finished test with its calendar meaning, the
  label-based reads, the `PeriodSignal` facts.
- `docs/layers/presentation.md`: the Signals tab, that card text is composed
  in `web.py`, the long-table rule, the Summary pointer card, and the known
  limits (calendar alignment, part-day prices not detected).
- `docs/USAGE.md`: a short paragraph in the publish section on reading the
  two cards.
- Contract docstrings as given in D3, and the `RunContext` docstring (D1).

Left to `/close-issue` (Claude): the decision-log entry in
`docs/decisions/2026-12.md` with its `docs/DECISIONS.md` index line. It
records calendar alignment and the as-of date as the chosen rule, the trades
tab correction for a future end date, and that this replaces the #346 spec's
"Where it stands now" card contents.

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
- The workbook's current signal reads the last score row of each universe
  (`_build_signal_context_tables`), which D4 forbids for the new signals. It
  is unchanged here; whether it needs the same label-based read is a separate
  question.
- Score history or a "trending" view.
- The same two-signal view in the Excel workbook.

## Review log

**Review #1 (Codex, 2026-12-16): NO-GO, seven findings, all accepted.**

| # | Finding | Outcome |
|---|---------|---------|
| 1 | The finished test trusted `model.end_date`, which can be an explicit future date on an open run | Accepted. D1 now judges a period against an as-of date, the earlier of the end date and the run date. The owner approved applying it to the trades tab as well, which corrects that tab for a future end date and changes nothing else. |
| 2 | Taking the terminal period from `period_returns` can discard the newest decision (a clipped historical `next_close` run) and announce that an observed month has not started | Accepted. D2 now reads the decision index, with the clipped run as a worked example and a test. The cards state decisions, never fills. |
| 3 | `awaiting` must be matched to the signal's period by the gap's `window_end`; an indicator frame can lack the requested label; reading the last row would show another month's scores | Accepted. D4 requires label reads throughout, defines a missing row as no table, and matches gaps by period. |
| 4 | `prices_through=None` conflated "not started" with "no observation"; the interval was defined by the previous decision label | Accepted. `is_started` is a separate fact, the period is `(L - one period, L]`, and D5 has a title and message for each case. |
| 5 | "Nothing beats <rf>" claimed a comparison the Signal layer may not have made; `BREADTH` can be offensive with the risk-free asset in the gate; the Summary line reused text that refers to scores "below" | Accepted. The sentence requires a marked risk-free row, `BREADTH` keeps every marked row, and the Summary line has its own table. |
| 6 | Selection and screen records support the sentences with qualifications (duplicate-slot weights, screen record on a defensive row, `failed_held`, empty pick) | Accepted. D4 and the Step 2 table say so explicitly. |
| 7 | Consumers and verification: the old payload key has a second test; fixtures need extending; compare workbook cells and styles, not bytes; complexities confirmed | Accepted (Tests, D6). |

**Review #2 (Codex, 2026-12-16): NO-GO, six findings, all accepted.** The
decision-index change from review #1 was confirmed to fix the clipped run.

| # | Finding | Outcome |
|---|---------|---------|
| 1 | The card for a period with no decision row could say a month "has not started trading" on its last day: the decision index follows the possession score grid, not the last price row | Accepted. D3 adds `is_upcoming`; D5 says "has not started" only when the period begins after the as-of date and otherwise "This run has no signal for <S> yet", with no "provisional until" line. The owner's agreed wording "has not started trading" is replaced, because the engine cannot establish it. Tests cover both configurations and a stale run. |
| 2 | The no-row card called the final signals "the latest" even when the final card was withholding its pick | Accepted. The sentence is appended only when the final card shows its decision. |
| 3 | The run timestamp is taken after Simulation; Model Store's `today` is separate; forward the date through the gated function and test through `compute` | Accepted (D1, Tests). |
| 4 | On a future-end run a month-end stamp can be later than the run date, so "as of <day>" could print a future date | Accepted. D3 adds `prices_ahead`; the title says "stamped <day>" and the date is never capped. |
| 5 | Interval arithmetic, gap attribution and the D5 tables check out; render waiting tables after the message; apply the plural rule to the breadth fallback; "Show all <n>" needs permission to show a count | Accepted (D5, D7). |
| 6 | Browser check 6 needs a past month-end with a decision row; cross-reference the Excel exception in Scope | Accepted. |

**Review #3 (Codex, 2026-12-16): NO-GO, one blocking finding and one minor,
both accepted.** The stale-month and withheld-pick fixes from review #2 were
confirmed, as were the fixtures for the two real-layer tests.

| # | Finding | Outcome |
|---|---------|---------|
| 1 | When the input holds decisions later than the as-of period (a dated `RunContext`, or data past the report date), D2 took the predecessor of the last decision as final without testing it, so an unfinished month could be labelled final | Accepted. D2 now selects only decision labels on or before the as-of period's label before applying its rules, returns `None` when there are none, and states the invariant `prices_through <= period_end <= as_of` for a final signal. A March 15 regression is added. The trade records and the workbook signal are not filtered. |
| 3 | The "as of" title row also matched a signal with `prices_ahead` | Accepted. The row is qualified with "not `prices_ahead`". |

**Review #4 (Codex, 2026-12-16): GO.** Both findings from review #3 confirmed
resolved; all seven worked rows of D2 checked against the pandas offset, and
the final-date guarantee confirmed in both branches. Two non-blocking wording
notes, both accepted with no design change:

| # | Note | Outcome |
|---|------|---------|
| 3 | D1 said the two tabs' last periods differ only when Simulation clips the live tail; they also differ when D2 filters later decisions. Scope's statement that every monthly tactical report gets the tab is subject to D2 | D1 now names both cases and says "last eligible decision label". Scope says a report whose `signals` is `None` has no tab. |
| 4 | In the March regression, April's decision facts are excluded while April remains the March signal's target month | The test wording says so. |

**Implementation review (Claude, 2026-12-16): one correction made at review.**
The engine's own `Universe-Demo` example, pinned to `end_date: 2003-12-31`,
rendered "January 2004 has not started." in a report built in December 2026.
The spec had defined "upcoming" against the as-of date, which for a pinned
run is its end date. `is_upcoming` now also requires `model.open_run`, so
only a live run can say a month has not started, and the other message drops
"yet" to read "This run has no signal for <S>.", which is true of a stale run
and of a pinned one alike. D2, D3, D4, D5 and the Tests are updated to match.
