# Allocation calculator on a blend's Signals tab (#370)

**Type:** feat - a blend's published report turns one account's typed
balances into next month's dollar targets and trades
**Files:** `src/tassall/contracts.py`,
`src/tassall/strategies/buy_and_hold.py`,
`src/tassall/analytics/analytics.py`, `src/tassall/presentation/web.py`,
`src/tassall/presentation/site_assets/site.js`,
`src/tassall/presentation/site_assets/site.css`, tests, docs (see Docs)
**Prerequisite:** #360 (merged, PR #362, main `c724e0f`)
**Branch:** feat/blend-allocation-calculator  (this PR closes #370)
**Status:** GO v6 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

A blend is a `PORTFOLIO` model whose tickers include `MODEL|` sleeves. Since
#360 its report has a Signals tab with one row per sleeve: what the sleeve
holds for the coming month and what it is leaning to. The owner trades
blends across several accounts. The tab says what each sleeve holds, and it
does not say how many dollars of each fund an account should hold, or what
to sell and buy.

This change adds one card under the two signal cards: an **allocation
calculator** for the month the final signals apply to. The reader types one
account's balances at the end of the month just finished. The card shows the
dollar target and the change for each fund.

It has two ways of setting the targets, chosen by one checkbox:

- **Not rebalanced (box unticked).** The account keeps its own percentages.
  Only a sleeve whose holdings change trades. A fund that no sleeve leaves
  has a change of 0. Nothing is synced to the model's own weights.
- **Rebalanced (box ticked).** The total, less cash, is split by the blend's
  target weights. The box starts ticked when the target month is a rebalance
  month for the blend.

Beside the reader's own percentages the card shows an **Expected %** for
each fund: where the blend itself stood at the end of the finished month,
from its target weights at the last rebalance and each sleeve's returns
since. It is a check on how far an account has wandered from the model. It
is never a target.

Under the table the card lists the trades in plain steps: the sales, a wait,
then the purchases.

The engine publishes every share the page needs. The page does arithmetic
only on the figures the reader typed (D8). That is a named exception to the
rule that Presentation computes nothing, and this change writes it down
(D10).

The file `calculator-mock.html` in this folder is the approved design
reference for layout and styling. It uses a made-up blend of engine example
models with made-up shares. Where this spec and the mock differ on wording,
data layout or behaviour, this spec wins.

## Scope

In scope:

- The PORTFOLIO strategy publishes its rebalance schedule, one period past
  its last row, and its weights at the close of each period (D3).
- Analytics publishes a `BlendAllocation` on every `BlendSignals` (D4, D5).
- `web.py` composes the calculator's text and data (D6).
- `site.js` draws the card, does the reader arithmetic and lists the trades
  as steps (D7, D8), with a "Copy as text" button and a "Clear" button.
- The written exception to the zero-computation rule (D10).

Out of scope (see Deferred): a calculator for the provisional month, keeping
typed figures in the browser, share counts, per-account labels, choosing
which fund a cash change comes from, and blends with a nested blend or a
non-monthly tactical sleeve.

## Design

### D1. Where the card appears

Every report that has `BlendSignals` (#360, D1 of that spec) carries a
`BlendAllocation` and shows the card. The card is either **available**, with
figures, or **blocked**, with one sentence naming the cause (D5). There is no
partial state: one sleeve that cannot be read blocks the whole card.

Reports without `BlendSignals` are unchanged.

### D2. The months and the holdings

All labels come from the existing `BlendSignals`; this change adds no period
rule.

| Name | Value | Example, report dated Dec 20, 2026 |
|------|-------|-------------------------------------|
| Balance month `B` | `final_end` | Nov 30, 2026 |
| Target month `T` | `final_target` | Dec 31, 2026 |
| Previous label `P` | `B` minus one period of the blend's `trading_frequency` | Oct 31, 2026 |

The reader types balances at the close of `B` and gets targets for `T`.

`BlendSignals` carries these as Python dates, and a Python date is not found
in a `DatetimeIndex`. Convert `B`, `P` and `T` to `pd.Timestamp` for every
index lookup. The contract keeps dates.

**Included sleeves.** A sleeve whose configured weight is 0 is left out of
the calculator altogether: it cannot block the card, has no `SleeveMove`,
appears in no note and adds no fund. Everything below is about the included
sleeves.

That exclusion is about the calculator's own sleeve checks and rows. The
blend's run still needs every ticker live, a zero-weight one included: the
strategy leaves the whole weight row NaN in a month where any constituent
is not live, and D3 keeps that. If `B` is such a month the card is blocked
with `no_weights` (D5).

Each sleeve has two holdings lists, each a tuple of `(fund, weight)` whose
weights sum to 1:

- **held**: what the sleeve held during `B`. This is its decision at label
  `P`.
- **target**: what the sleeve holds during `T`. This is its decision at
  label `B`, the same record the final card shows.

By sleeve type:

| Sleeve | held and target |
|--------|-----------------|
| Plain ticker (source is not `MODEL`) | `((ticker, 1.0),)` for both |
| `MODEL` sleeve, strategy `ASSET` | `((run.model.tickers[0].ticker, 1.0),)` for both |
| `MODEL` sleeve of kind `signal` | target is `SleeveSignal.final.holdings`; held is read from the sleeve run's `decision_data.final_assets` at label `P` with `_canonicalize_holdings`, the same helper `_decision_signal` uses |
| Anything else | blocks the card (D5) |

A decision with a stance and no holdings (the final card's "No eligible
asset") blocks the card (D5). The sleeve's uninvested money would sit in the
same brokerage cash as the reader's outside cash, and the card cannot tell
the two apart.

A sleeve is **unchanged** when `dict(held) == dict(target)`. Both lists come
from the same helper, so equal weights are equal floats.

### D3. Strategy: the rebalance schedule and closing weights (`buy_and_hold.py`, `contracts.py`)

The PORTFOLIO strategy owns the rebalance rule. Today it builds
`rebal_dates` inside `_build_portfolio_allocation` and discards it. On the
last day of a month the report's target month has no row in the blend's
index yet, so Analytics cannot read whether that month rebalances. The
strategy publishes it.

`AllocationSeries` gains two optional fields, last, with defaults:

```python
rebalance_due: pd.Series | None = None  # label -> bool; PORTFOLIO only
closing_weights: pd.DataFrame | None = None  # date x ticker; PORTFOLIO only
```

**Rebalance schedule.** For a PORTFOLIO run `rebalance_due` is a bool Series indexed by the strategy's trading
index **plus one label**: `index[-1] + to_offset(model.trading_frequency)`.
A label is `True` when it is a scheduled rebalance label.

Move the schedule into one new helper, `_rebalance_schedule(index, model)`,
which returns this Series. It applies today's rule to the extended index:

- `rebalance_frequency` of `none` (any case): only `index[0]` is `True`.
- Otherwise: the first label of each `rebalance_frequency` bucket of the
  extended index, plus `index[0]`.

`_build_portfolio_allocation` takes its `rebal_dates` set from the `True`
labels of this Series, so there is one copy of the rule. Appending a later
label cannot change which label is first in an earlier bucket, so every
existing weight row is identical. An empty index gives an empty Series.

The Series is the schedule only. It does not record the reset a composite
makes when its sleeves become live again, and it says nothing for
membership-file portfolios (D5 blocks those).

**Closing weights.** `weights[t]` is the blend's weights at the start of
period `t`, after any rebalance. `_portfolio_weight_rows` already drifts each
row through the period's returns with `_drift_portfolio_weights` to get the
next row, and a rebalance then overwrites the result. `closing_weights[t]`
keeps it: the weights at the close of period `t`, before any rebalance. It
has the same index and columns as `weights`. A row is all-NaN where the
`weights` row is all-NaN. Where a period's returns have a NaN the existing
drift helper returns the row unchanged, and the closing row is that value.
It is present for every row whose `weights` row is not NaN, including the
last row before a composite gap and the last row of the index.
`_portfolio_weight_rows` returns the closing rows along with the weight
rows; the weight rows do not change. The membership path
(`_membership_weight_rows`) leaves `closing_weights` `None`.

`BuyAndHoldAsset` and the Allocation layer leave both fields `None`.
Simulation already passes the `AllocationSeries` through to
`BacktestResult.allocations` unchanged, so no Simulation change is needed.

### D4. Contracts (`src/tassall/contracts.py`)

Add, next to `BlendSignals`:

```python
@dataclass(frozen=True)
class SleeveMove:
    """One sleeve's holdings in the balance month and the target month."""

    title: str
    weight: int  # configured weight in the blend
    execution: str  # the sleeve model's trade_execution; a plain ticker
    # is "signal_close"
    held: tuple[str, ...]  # funds held in the balance month, display order
    target: tuple[str, ...]  # funds held in the target month, display order
    changed: bool


@dataclass(frozen=True)
class FundAllocation:
    """One row of a blend's allocation calculator."""

    fund: str  # ticker
    expected_weight: float | None  # share of the blend at the close of the
    # balance month; None if not held then
    target_weight: float  # share of the blend in the target month; 0.0 if none
    held: bool  # a sleeve held it in the balance month
    moves: tuple[tuple[str, float], ...]  # (fund, share of this balance)
    owners: tuple[tuple[str, float], ...]  # (sleeve title, share of balance)


@dataclass(frozen=True)
class BlendAllocation:
    """What a blend's report needs to turn typed balances into targets."""

    balance_end: date
    target_end: date
    rebalance_due: bool
    prices_basis: str  # "shared" | "mixed" | "none"
    prices_through: date | None  # set only when prices_basis is "shared"
    funds: tuple[FundAllocation, ...]
    sleeves: tuple[SleeveMove, ...]
    blocked_reason: str | None = None  # None = figures available
    blocked_sleeve: str | None = None  # sleeve title, when one sleeve blocks
    blocked_month: date | None = None  # label of the missing decision
    blocked_tickers: tuple[str, ...] = ()
```

`BlendSignals` gains `allocation: BlendAllocation | None = None` as its last
field. A blocked `BlendAllocation` has empty `funds` and `sleeves`,
`rebalance_due` `False`, `prices_basis` `"none"` and `prices_through`
`None`.

### D5. Analytics (`src/tassall/analytics/analytics.py`)

`AnalyticsLayer.compute` is at cyclomatic complexity 9 and
`_build_blend_signals` at 10. Add no branch to either. Replace the one call
in `compute` with a new wrapper:

```python
metrics.blend_signals = _build_blend_report(result, model, sleeves, as_of)
```

`_build_blend_report` calls `_build_blend_signals` as today and, when it
returns a value, returns it with `allocation` set by
`_build_blend_allocation(result, model, sleeves, signals)`. Split that
builder into small helpers; every new function stays at or under B.

Analytics reads only what it is given: the blend's `BacktestResult`, the
`Model`, the sleeve runs and the `BlendSignals`. It imports no strategy or
Simulation helper.

**Blocks.** Reasons are tried in table order. A sleeve reason applies when
it applies to any included sleeve of its scope, and the first such sleeve in
the blend's ticker order is named. So a sleeve waiting for prices is
reported ahead of an earlier sleeve with no signal.

| `blocked_reason` | Scope | When | Extra fields |
|------------------|-------|------|--------------|
| `unsupported_weights` | blend | any configured weight is below 0 (Model Store accepts signed weights) | none |
| `membership` | blend | any blend ticker has `membership` set | none |
| `no_weights` | blend | `result.allocations.closing_weights` is `None`, or has no row at `B`, or any value in that row is NaN, or an included sleeve's value in it is not above 0 | `blocked_month` = `B` |
| `no_schedule` | blend | `result.allocations.rebalance_due` is `None` or has no label `T` | `blocked_month` = `T` |
| `no_run` | `MODEL` tickers | no `SleeveRun` | sleeve |
| `nested_blend` | `MODEL` tickers with a run | the sleeve's model has strategy `PORTFOLIO` | sleeve |
| `not_monthly` | `MODEL` tickers with a run | sleeve kind `tactical` | sleeve |
| `waiting` | kind `signal` | `SleeveSignal.final` exists and its `awaiting` is not empty | sleeve, `blocked_tickers` = `awaiting` |
| `no_signal` | kind `signal` | `SleeveSignal.final` is `None` or has no stance | sleeve, `blocked_month` = `B` |
| `no_signal` | kind `signal` | label `P` is not in the sleeve's `decision_data.final_possession` index, or the stance there is NaN | sleeve, `blocked_month` = `P` |
| `no_holding` | kind `signal` | `SleeveSignal.final` has a stance and no holdings | sleeve, `blocked_month` = `T` |
| `no_holding` | kind `signal` | the decision at `P` has a stance and no holdings | sleeve, `blocked_month` = `B` |

`blocked_sleeve` is the sleeve's `SleeveSignal.title`. A plain ticker and an
`ASSET` sleeve never block: their `final` is `None` by design and D2 gives
their holdings.

The `membership` block is defensive. A membership portfolio has no
configured weight list, fails the existing `_build_blend_signals` gate and
has no `BlendSignals` at all; that stays as it is.

**No block for timing.** A month is finished by the calendar (#357), and the
engine cannot tell a late price feed from a month whose last trading day is
before its last calendar day. The card is not blocked for either. It states
its basis instead (D6): the day the prices run through, and the two notes
about estimates.

**Sleeve weights.** `c_s` is the sleeve's column of
`result.allocations.closing_weights` at label `B`: its share of the blend at
the close of the balance month, before any rebalance. The columns are the
blend's ticker strings, which are the `SleeveSignal` references. `n_s` is
the sleeve's configured weight divided by 100 (Model Store requires the
weights to total 100). Every share is a plain float at full precision;
nothing is rounded in the engine.

**Expected weights.** For a fund held in `B`:

```
expected_weight(f) = sum over sleeves s of c_s * held_s(f)
```

where `held_s(f)` is the fund's weight in the sleeve's held list, 0 when
absent. A fund held only in `T` has `None`. The expected weights sum to 1
across the held funds. A sleeve that holds several funds is counted at its
recorded holding weights; drift between its funds inside the month is not
tracked. That is accepted, stated in the layer doc and said on the card
(D6). A sleeve that trades at the next close can earn its `B` return
through a close after the end of `B`, so its closing weight is an estimate
of where it stood at the end of `B`; that too is said on the card. Every included sleeve
has `c_s` above 0, so a held fund's expected weight is above 0.

**Who owns a fund's balance.** Sleeve `s` owns this share of fund `f`'s
balance at the close of `B`:

```
own(s, f) = c_s * held_s(f) / expected_weight(f)
```

**Moves.** For a fund `f` held in `B`, the share of its balance that goes to
fund `g` is:

```
moves(f, g) = sum over sleeves s of own(s, f) * goes(s, f, g)
goes(s, f, g) = 1 if g == f else 0        when sleeve s is unchanged
goes(s, f, g) = target_s(g)               when sleeve s changed
```

A changed sleeve pools its money and splits it by its target weights. An
unchanged sleeve is left as it is, even when it holds several funds whose
weights have drifted. Zero entries are dropped. The shares for one `f` sum
to 1.

A fund held only in `T` has `moves` `((fund, 1.0),)`, so a balance the reader
types against it stays where it is.

**Target weights.** `target_weight(g) = sum over sleeves of n_s * target_s(g)`.
They sum to 1 across the funds.

**Owners.** `owners` is filled for a fund that was held in `B` by two or more
sleeves, at least one of which changed. It lists
`(sleeve title, own(s, f))` in the blend's ticker order. Otherwise it is
`()`.

**Order of `funds`.** Funds held in `T` first, in order of first appearance
walking the sleeves in ticker order and each sleeve's target list in display
order. Then funds held only in `B`, in order of first appearance walking the
held lists the same way.

**`sleeves`.** One `SleeveMove` per included sleeve, in ticker order, with
its configured weight, the fund names of its held and target lists and
`changed` (the opposite of unchanged in D2). `execution` is
`run.model.trade_execution` for every included `MODEL` sleeve, an `ASSET`
sleeve included: ASSET supports `next_close`, and the Orchestrator keeps the
constituent's own execution setting when it builds the synthetic series. A
plain ticker has `"signal_close"`, the host's own basis.

**`rebalance_due`.** `bool(result.allocations.rebalance_due.at[T])`.

**Price day.** `BlendSignals.final_through` is not used for the card. It is
worked out over every sleeve with a final signal, a zero-weight sleeve
included, and it cannot tell "no date" from "dates differ". The card has
its own, over the final signals of the included sleeves of kind `signal`
only (plain tickers and `ASSET` sleeves carry no price stamp):

- `prices_basis` is `"none"` when there is no such signal.
- It is `"shared"` when every such signal has the same `prices_through` and
  that value is not `None`; `prices_through` is then that day.
- Otherwise it is `"mixed"`: the days differ, or one is missing.

The two existing signal cards and `final_through` are unchanged.

Worked example (the mock's second month). Sleeves A 50%, B 20%, C 20%,
D 10%. Held: A VEU; B VEU and SPY, half each; C TLT; D QQQ. Target: A SPY;
B VEU and SPY, half each; C TLT; D DBC. With `c` = 0.512, 0.196, 0.201,
0.091:

- Expected weights: VEU 0.610, SPY 0.098, TLT 0.201, QQQ 0.091.
- VEU is owned 0.512 / 0.610 by A and 0.098 / 0.610 by B. A changed and B
  did not, so `moves(VEU)` is SPY 0.839344 and VEU 0.160656 (shown here to
  six decimals; the engine keeps full precision). `moves(QQQ)` is DBC 1.0.
- Target weights: SPY 0.60, VEU 0.10, TLT 0.20, DBC 0.10, QQQ 0.
- Order of `funds`: SPY (A's target), VEU (B's), TLT, DBC, then QQQ.

### D6. Report data (`src/tassall/presentation/web.py`)

`_blend_signals` adds a third key, `calculator`, built by a new helper
`_blend_calculator(signals)`. It is `None` when `signals.allocation` is
`None`. `web.py` composes every sentence and formats nothing numeric except
the percentages inside sentences. It does no arithmetic on the shares and
passes them to the page unrounded.

Month text: `Bm` = `balance_end` as `%B %Y`, `Tm` = `target_end` as `%B %Y`,
`Bs` and `Ts` the same as `%B`. Dates use the existing `_signal_day`. Lists
of names use the existing `_word_list`.

Keys:

| Key | Value |
|-----|-------|
| `title` | `Allocation calculator for {Tm}` |
| `intro` | `From the final {Bm} signals.` then the price sentence, then `Type one account's balances at the end of {Bm}. Nothing typed here is saved or added to the site.` The price sentence follows `allocation.prices_basis`: `shared` gives `The tactical sleeves' prices run through {day}.`; `mixed` gives `A common price day is not available for the tactical sleeves.`, which covers days that differ and a day that is missing; `none` gives no sentence. A blocked card has only the first sentence: it has nothing to type into. |
| `message` | `None` when available; otherwise `No figures for {Tm}. ` plus the block sentence below |
| `rebalance` | `allocation.rebalance_due` |
| `rebalance_note` | `{Tm} is a rebalance month for this blend.` or `{Tm} is not a rebalance month for this blend.` |
| `balance_heading` | `Balance at end of {Bm}` |
| `target_heading` | `Target for {Tm}` |
| `copy_title` | `allocation for {Tm}` |
| `expected_note` | `Expected %: where the blend itself stood at the end of {Bm}, from its target weights at the last rebalance and each sleeve's returns since.` |
| `funds` | list of `dict(name, tag, expected, target, moves)` in the contract's order; `expected` is `expected_weight` (a number or `None`); `moves` is a list of `[name, share]` |
| `follow_notes` | list of sentences, below |
| `rebalance_notes` | list of sentences, below |
| `basis_notes` | list of sentences, below; often empty |

A fund's `tag` is `new for {Ts}` when it is not held in `B`,
`held in {Bs} only` when its `target_weight` is 0, otherwise `None`.

Block sentences:

| Reason | Sentence |
|--------|----------|
| `unsupported_weights` | `This blend has a negative weight.` |
| `membership` | `This blend's weights follow a membership file.` |
| `no_weights` | `The blend has no weights for {blocked month as %B %Y}.` |
| `no_schedule` | `The blend has no rebalance schedule for {blocked month as %B %Y}.` |
| `no_run` | `{sleeve} was not run for this report.` |
| `nested_blend` | `{sleeve} is a blend, and its holdings are not listed.` |
| `not_monthly` | `{sleeve} has no monthly signal.` |
| `waiting` | `{sleeve} is waiting for prices for {tickers}.` |
| `no_signal` | `{sleeve} has no signal for {blocked month as %B %Y}.` |
| `no_holding` | `{sleeve} holds nothing in {blocked month as %B %Y}.` |

`follow_notes`, in order:

1. `Not rebalanced. The account keeps its own percentages. Only a sleeve whose holdings change trades, unless you change the cash target.`
2. One sentence per changed sleeve, in order:
   `{title} moves from {held funds} to {target funds}.` When the two lists
   name the same funds and only the weights differ, the sentence is
   `{title} changes its weights in {funds}.`
3. One sentence for the unchanged sleeves, when there are any:
   `{titles} keep their holdings.`, or `{title} keeps its holdings.` for one.
4. One sentence per fund with `owners`:
   `{fund} was held by {count} sleeves. Its balance is counted as {share} {title}, ... and {share} {title}, by the weights the sleeves had in the blend at the end of {Bm}.`
   Shares are percentages with one decimal.

`rebalance_notes` is one sentence:
`Rebalanced. The total, less cash, is split by the blend's target weights: {title} {weight}%, ..., {title} {weight}%.`
with each included sleeve's title and configured weight from
`allocation.sleeves`.

`basis_notes`, in order, each only when it applies:

1. One sentence per sleeve whose `execution` is not `signal_close`:
   `{title} trades at the next close, so its return for {Bm} can run to a close after the month ends. Expected % and the split of a shared fund are estimates for the end of {Bm}.`
2. One sentence per sleeve that held more than one fund in `B`:
   `{title} holds several funds, counted at the weights it chose for {Bm}. Expected % and the split of a shared fund are estimates for the end of {Bm}.`

When blocked, `funds` and the three note lists are empty and `rebalance` is
`False`.

`web.py` functions near the complexity limit (`_absolute_result` 10; several
at 9) are not touched. The new code goes in new helpers.

### D7. Report page (`site.js`)

On a blend's Signals tab, under the `grid2` that holds the two sleeve cards,
add a full-width card when `DATA.blend_signals.calculator` is set. Follow the
mock:

- Heading `title`, sub line `intro`.
- Blocked: the `message` in a `.nodata` paragraph and nothing else.
- Controls row: a checkbox labelled "Rebalance to the target weights",
  initially `rebalance`; the `rebalance_note` beside it; on the right the
  buttons "Copy as text" and "Clear".
- Table columns: `Holding`, `balance_heading`, `Actual %`, `Expected %`,
  `target_heading`, `Target %`, `Change`.
- First row "Cash / money market" with the small line "outside the model":
  a text input for the balance and a text input for the target whose
  placeholder is "unchanged".
- One row per fund: name, its `tag` as a small line, a text input for the
  balance, and its published `expected` as a percentage with one decimal
  (blank when `None`). A blank input counts as 0.
- A Total row.
- Under the table, in this order: a problem line (D8); the steps under the
  heading "What to do" (D8); the notes as a list (`follow_notes` when the
  box is unticked, `rebalance_notes` when ticked); one line made of the
  fixed sentence "Actual % is each balance as a share of the fund balances
  typed.", then `expected_note`, then the fixed sentence "Target % is the
  blend's target weight when the box is ticked; otherwise it is each target
  as a share of the amount invested."; and each of the `basis_notes` as its
  own line.

Every input has an `aria-label` naming its row and column. Inputs use
`inputmode="decimal"`.

**Clear** empties every input and leaves the checkbox as it is.

**Copy as text** copies the table as fixed-width text:

```
Example blend - allocation for December 2026
Not rebalanced: the account keeps its own percentages.

Holding                     Balance  Actual %  Expected %       Target  Target %        Change
Cash / money market           2,000                              2,000                       0
SPY                           3,600     10.1%        9.8%       21,646     61.0%       +18,046
VEU                          21,500     60.6%       61.0%        3,454      9.7%       -18,046
TLT                           7,300     20.6%       20.1%        7,300     20.6%             0
DBC                               0                              3,100      8.7%        +3,100
QQQ                           3,100      8.7%        9.1%            0                  -3,100
Total                        37,500    100.0%      100.0%       37,500    100.0%             0

What to do:
1. Sell $18,046 of VEU
2. Sell all of QQQ ($3,100)
3. Wait for the sales to clear
4. Buy $18,046 of SPY
5. Buy $3,100 of DBC
This leaves about $2,000 in cash / money market.

Balance at end of November 2026. Target for December 2026.
```

- Line 1 is the report's model name (the page's existing `M.name`), ` - `,
  and `copy_title`.
- Line 2 is `Rebalanced to the target weights.` when the box is ticked.
- Column widths: 22 left-aligned, then 13, 10, 12, 13, 10, 14 right-aligned.
  With the D8 limit on amounts no value touches the one before it.
- After the table, a blank line, `What to do:`, the numbered steps and the
  closing line from D8.
- The last line is `balance_heading`, `. `, `target_heading`, `.`.
- Every computed cell of the copied table (`Actual %`, `Expected %`, target
  dollars, `Target %`, `Change` and the totals) is the text the table on
  the page shows (D8). The typed cells are copied as the values they were
  read as: a balance as its whole-dollar value, so a blank input copies as
  `0`, and the cash target as `cash_target`, so a blank one copies as the
  cash balance. The inputs on the page keep the reader's own text.

Copying happens only when the reader clicks the button. The page tries
`navigator.clipboard.writeText` when that function exists. If it does not
exist, or the write is rejected, the page falls back to a temporary
`textarea` with `document.execCommand('copy')`. The button reads "Copied"
for 1.5 seconds only when the write resolved or `execCommand` returned
`true`. When the fallback returns `false` or throws, it reads "Copy failed"
for 1.5 seconds. When there is nothing to copy (D8) it reads "Nothing to
copy yet" for 1.5 seconds and copies nothing.

The page itself stores and sends nothing: no `localStorage`,
`sessionStorage`, cookie or request. Reloading the page clears the inputs.
The copy is the reader's own export, made on their click.

### D8. The reader arithmetic (`site.js`)

This is the whole of the arithmetic the page may do. Keep it in one function
that takes the published data, the typed strings and the checkbox, and
returns the figures, so the drawing code holds no arithmetic.

**Reading an input.** Remove `$`, commas and white space. Empty is 0 and
counts as blank. Otherwise take `Number(text)`: a value that is not finite
or is negative is **bad**; a good value is rounded to whole dollars. A
rounded value above 100,000,000 is **oversized**. A typed `0` is a typed
value, not a blank.

**Sums.** `held` = sum of the fund balances. `total` = cash balance + `held`.
`cash_target` = the cash balance when the cash target is blank, otherwise
the typed target. `invest` = `total` - `cash_target`.

**Problems.** The first that applies is shown on the problem line and no
target or change is shown:

1. Any bad input: `Enter amounts as plain dollar figures.` The input gets
   the `bad` class.
2. Any oversized input, or `total` above 100,000,000:
   `Amounts above $100,000,000 are not supported.` An oversized input gets
   the `bad` class. Within this limit every sum is exact and the rounding
   below cannot overshoot.
3. `cash_target` > `total`: `The cash target is more than the total.`
4. Box unticked, something typed, and `held` is 0:
   `There are no fund balances to carry forward. Tick the box to split the total by the target weights.`

With nothing typed at all, there is no problem line and no figures.

**Targets before rounding**, for each fund row `g`:

- Unticked: `(invest / held) * sum over fund rows f of balance_f * share(f, g)`,
  where `share(f, g)` is the published share in `f`'s `moves`, 0 when
  absent.
- Ticked: `invest * target_g`.

**Rounding.** Whole dollars that are never negative and sum to `invest`:

1. Round every target down.
2. Hand the dollars still missing from `invest`, one each, to the rows with
   the largest fractional parts, the earlier row first on a tie.

The targets are used as computed. Nothing is snapped to a whole number
first: snapping can overspend when there are very many rows, and it erases
the fractions that break ties. A target that is exactly whole keeps its
value. If float noise leaves a whole-dollar target a hair below its value,
it rounds down by one and is then among the largest fractions, so it gets
that dollar back. Within the amount limit the unrounded targets sum to
`invest` to well within a dollar. The rounded-down targets sum to a whole
number below `invest` + 1, so they never sum to more than `invest`.

Keep the rounding in its own small function of (targets, `invest`), so it
can be checked on plain arrays.

**Shown figures.**

- `Actual %` = `balance / held`, one decimal; blank when the balance is 0.
- `Expected %` is the published `expected`, one decimal; blank when `None`.
- `Target %`: ticked, the published `target`, blank when 0; unticked,
  `target dollars / invest`, blank when the target is 0 or `invest` is 0.
- `Change` = target - balance, written `+1,234`, `-1,234` or `0`. For the
  cash row it is `cash_target` - cash balance.
- Dollars use `toLocaleString('en-US')` on whole numbers.

**What is shown in each state.** "Typed" means at least one input is not
blank.

| State | Balance total | `Actual %` | Target dollars, `Change`, steps | `Target %` | Copy |
|-------|---------------|------------|---------------------------------|------------|------|
| Nothing typed | blank | blank | blank | ticked: published; unticked: blank | nothing to copy |
| Problem 1 or 2 | blank | blank | blank | as above | nothing to copy |
| Problem 3 or 4 | shown | shown | blank | as above | nothing to copy |
| Valid | shown | shown | shown | ticked: published; unticked: from the targets | copies |

`Expected %` and its total of `100.0%` are always shown. The `Actual %` and
`Target %` totals read `100.0%` when at least one cell of their column shows
a value, and are blank otherwise. In the valid state the target total is
`total` and the change total is `0`.

Work out every computed cell's text once, in one function, and use it for
both the table and the copied text (D7 says how the typed cells are
copied). The figures kept for copying are discarded as
soon as an input or the box puts the card in any state but valid.

Cases this settles:

- Only a cash target above 0 typed: problem 3.
- Only a cash target of 0 typed: ticked, a valid result of zeros that reads
  `No trades.`; unticked, problem 4.
- Zeros typed, box ticked: every target is 0 and the steps read `No trades.`
- Cash only, box ticked, cash target blank: nothing is invested and the
  steps read `No trades.` A cash target of 0 invests it all.
- Cash target equal to the total, with holdings: every target is 0, every
  held fund reads `Sell all of ...`, there is no wait line, and the closing
  line gives the total.

**Steps.** Shown under the heading "What to do" whenever targets are shown.
They only arrange the changes already worked out and add no arithmetic.

1. One line per fund row with a negative change, in row order:
   `Sell ${amount} of {name}`, or `Sell all of {name} (${amount})` when the
   row's target is 0.
2. When there is at least one sale and at least one purchase:
   `Wait for the sale to clear`, or `Wait for the sales to clear` for two or
   more sales.
3. One line per fund row with a positive change, in row order:
   `Buy ${amount} of {name}`.

The lines are numbered. Under them, not numbered:
`This leaves about ${cash_target} in cash / money market.` When there is no
line at all, the block is the heading and `No trades.`

Expected results for the mock's data are in the Tests section.

### D9. Styles (`site.css`)

Add the mock's calculator rules, renamed to fit the stylesheet and without
the mock-only ones (`.mocknote`, `.prov`, `.warn`, the `.seg` override). The
card must work in light and dark with the existing variables; add no colour
literals.

### D10. The zero-computation exception

Presentation computes nothing; that rule stays. This change makes one named
exception and writes it into the guardrails (see Docs):

> The blend allocation calculator (#370) is the one place the report page
> does arithmetic. It adds, subtracts, multiplies and divides only figures
> the reader typed, using shares the engine published. It computes no model
> figure. It also lists the resulting trades in words. The page stores and
> sends nothing; the reader can copy the result as text with a button.

Everything that depends on the model stays in the engine: holdings, target
weights, who owns a shared fund, the moves and the rebalance flag. `web.py`
still computes nothing.

## Implementation

Two commits on the branch, in this order. The suite passes after each.

1. **Engine.** D3, D4, D5 with their tests and the Analytics and strategy
   layer docs.
2. **Page.** D6, D7, D8, D9, D10 with their tests and the remaining docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions.

**Strategy** (`tests/strategies/`, with the existing PORTFOLIO tests):

- `rebalance_due` has the trading index plus one label, for `ME`, `QE`, `YE`
  and `none`. With monthly rows ending in December and `QE`, the appended
  January label is `True`; ending in January, the appended February label is
  `False`. With `none` only the first label is `True`.
- The weight rows of every existing PORTFOLIO test are unchanged (the
  existing assertions pass untouched), including a composite with a gap.
- The appended label for a daily, a business-daily, each weekly anchor and a
  monthly index, across a weekend and across the end of February in a leap
  year.
- `closing_weights` has the index and columns of `weights`. Where a row and
  the next row are both live and the next label is not a rebalance, the
  closing row equals the next `weights` row. On a rebalance boundary it
  differs from the next row and equals its own `weights` row drifted by its
  period's returns.
- Around a composite gap: the last live row before the gap has a closing
  row; the gap rows are all-NaN in both frames; the first live row after it
  resets to target as today, also with `rebalance_frequency` of `none`, and
  has its own closing row.
- A period whose returns have a NaN: the closing row equals its `weights`
  row.
- The last closing row is present. The membership path leaves the field
  `None`.
- `BuyAndHoldAsset` and a TAA model leave both fields `None`.

**Analytics** (`tests/analytics/test_analytics.py`), on hand-built sleeve
runs in the style of the #360 tests:

- A blend of single-fund sleeves where one sleeve changes: target weights,
  moves, order of funds, `SleeveMove` rows, `rebalance_due` read at `T`.
- Expected weights for single-fund and two-fund sleeves, read from the
  closing weights row at `B`: they sum to 1 across the held funds, and a
  fund held only in `T` has `None`.
- A fund shared by three sleeves where two leave: `own` matches the closing
  weights row at `B`, `moves` splits the balance, and `owners` lists the three in
  ticker order. The same fund with no sleeve leaving has `owners` `()` and
  `moves` of itself at 1.0.
- The worked example in D5: the shares equal `0.098 / 0.610` and
  `0.512 / 0.610` to 1e-12, and the funds come in the stated order.
- A sleeve holding two funds that keeps both is unchanged; one that swaps
  one fund pools and re-splits.
- A plain ticker and an `ASSET` sleeve hold themselves in both months.
- A decision with a stance and no holdings blocks with `no_holding`: at
  label `B` with `blocked_month` `T`, and at label `P` with `blocked_month`
  `B`.
- A fund held only in `T` has `held` `False` and moves of itself; a fund
  held only in `B` has `target_weight` 0.0 and comes after the `T` funds.
- Every block in the D5 table, each with its extra fields. Precedence: an
  earlier sleeve with no decision at `P` and a later sleeve waiting for
  prices gives `waiting`. A plain ticker and an `ASSET` sleeve beside
  healthy signal sleeves do not block.
- `no_weights` and `no_schedule` are told apart: closing weights missing at
  `B`, and the schedule missing at `T`.
- Weights: a negative configured weight blocks. A zero-weight sleeve is left
  out, with a fund only it holds and with a fund it shares: no row, no
  `SleeveMove`, no block even when it has no signal.
- The lookups work from the contract's dates (a test that fails if a Python
  date is used against the index).
- A membership portfolio still has no `blend_signals`; the `membership`
  block is exercised by calling the builder directly.
- Zero weight and gaps: a zero-weight sleeve with no signal does not block;
  a zero-weight constituent that is not live in `B` leaves the host row NaN
  and blocks with `no_weights`.
- Price day: `shared` with its day; `mixed` when two included signals
  differ and when one has no stamp; `none` when the only tactical sleeve
  has weight 0; a zero-weight sleeve with a different day does not turn
  `shared` into `mixed`. `final_through` is unchanged in each.
- Timing: a blend with a `next_close` sleeve beside `signal_close` sleeves
  is available and carries the `execution` values, for a tactical sleeve
  and for a `next_close` `ASSET` sleeve; a month-end run whose
  prices stop a day short is available and `prices_through` is that day; a
  month whose last trading day is before its last calendar day is
  available; a pinned run ending on a month-end is available with `T` the
  appended label. In each, both existing signal cards are unchanged.
- The month-end case: as-of on the last day of a month, `T` is the appended
  label and `rebalance_due` is read from it.
- For every available case: each fund's `moves` sum to 1 and the target
  weights sum to 1, within 1e-9.
- `compute` without `sleeves` leaves `blend_signals` `None`. Every existing
  `BlendSignals` assertion still passes.

**Integration** (`tests/test_model_blend_integration.py`): the #360 blend
fixture's report carries an available `allocation` whose funds are in the
D5 order and whose sums satisfy the invariants above, in a serial run. No sleeve is run again: the
strategy-run count is unchanged.

**Web** (`tests/presentation/test_web.py`), on hand-built `BlendAllocation`:

- Every key of the D6 table for an available allocation.
- Tags: new, held only, neither. `expected` as a number and as `None`.
  `expected_note`.
- `follow_notes` for no changed sleeve, one, several; one and several
  unchanged sleeves; a sleeve that keeps its funds and changes its weights;
  a fund with `owners`.
- `rebalance_notes`, from `allocation.sleeves`.
- `basis_notes`: empty; a next-close tactical sleeve; a sleeve that held two
  funds; and, through the whole payload, a signal-close tactical sleeve
  beside a next-close `ASSET` sleeve, which must carry the next-close note.
- The intro for each `prices_basis`.
- Shares reach the payload unrounded.
- Every block sentence.
- `calculator` is `None` when `allocation` is `None`, and the payload of a
  report without `blend_signals` is unchanged.

**Contracts** (`tests/test_contracts.py`): the three new dataclasses are
frozen; `BlendSignals.allocation` `AllocationSeries.rebalance_due` and
`AllocationSeries.closing_weights` default to `None`.

**Browser checks** (Claude at `/review-implementation`, headless Edge, light
and dark; Codex is not required to drive a browser). There is no JavaScript
test runner in this repo, so the arithmetic is checked on a harness page: a
published blend report whose `calculator` data is replaced with a fixture,
with a script that fills the inputs and dispatches `input` events. The mock
in this folder is such a fixture and is not engine output.

Fixture 1 is the D5 worked example: rows SPY, VEU, TLT, DBC, QQQ, with
`moves(VEU)` of `0.098 / 0.610` to VEU and `0.512 / 0.610` to SPY.
Balances: cash 2,000; SPY 3,600; VEU 21,500; TLT 7,300; QQQ 3,100; DBC
blank.

1. Unticked: targets 21,646, 3,454, 7,300, 3,100, 0; changes +18,046,
   -18,046, 0, +3,100, -3,100; `Actual %` 10.1, 60.6, 20.6, blank, 8.7;
   `Expected %` 9.8, 61.0, 20.1, blank, 9.1; `Target %` 61.0, 9.7, 20.6,
   8.7, blank. The steps are the five in the D7 sample, then "This leaves
   about $2,000 in cash / money market."
2. Ticked: targets 21,300, 3,550, 7,100, 3,550, 0.
3. Cash target 5,000, ticked: targets 19,500, 3,250, 6,500, 3,250, 0; cash
   change +3,000. Steps: Sell $18,250 of VEU; Sell $800 of TLT; Sell all of
   QQQ ($3,100); Wait for the sales to clear; Buy $15,900 of SPY; Buy $3,250
   of DBC; then "This leaves about $5,000 in cash / money market."
4. Cash target 37,500, ticked: every target 0; four "Sell all of" lines and
   no wait line; "This leaves about $37,500 in cash / money market."
5. Only TLT 7,300 typed, unticked: "No trades."
6. Only cash 2 with a cash target of 0, ticked: SPY 1 and TLT 1, the others
   0. `Target %` still reads the published 60.0, 10.0, 20.0, 10.0.
7. Each row of the D8 state table, and each case listed under it.
8. In every valid state above, the copied text's computed cells equal the
   table's cells, a blank balance copies as `0` and a blank cash target as
   the cash balance, while the inputs keep what was typed. After a valid
   state, typing a bad value leaves nothing to copy.
8a. An input of `1e308` shows problem 2 and no figures. Two balances of
    60,000,000 show problem 2. One balance of 100,000,000, ticked, is valid
    and its copied columns do not touch.

Rounding fixtures:

9. Four funds with targets of 0.25 each, only cash 2 typed with a cash
   target of 0, ticked: 1, 1, 0, 0. No target is negative.
10. Funds X, Y, A, B where X stays and Y moves half to A and half to B; X
    100 and Y 1 typed, unticked: X 100 with a change of 0, A 1, B 0, Y 0.
10a. The rounding function, lifted into a scratch page and run on plain
     arrays with no table drawn. 10,001 targets of `10000 / 10001` with
     10,000 to invest: they sum to exactly 10,000 and none is above 1. A
     first target of 100 followed by 10,001 targets of `1 / 10001`, with 101
     to invest: the first stays 100 and exactly 1 goes to the rest.

Card:

11. Clear empties the inputs and keeps the box.
12. Copy as text on a real click in a visible Edge window pastes the D7
    layout, steps included. With `navigator.clipboard` removed the fallback
    is used. With a rejected write the fallback is used. With the fallback
    returning `false` the button reads "Copy failed" and never "Copied".
13. A blocked card shows only its message.
14. After typing and copying, the page's `localStorage` and `sessionStorage`
    are empty.

Engine output, on a scratch run root with a blend of engine example models:

15. The card sits under the two signal cards, reads correctly in light and
    dark, and no report has a script error. Tactical and other reports are
    unchanged.
16. The rows are in the order of the payload's `funds`. For one set of typed
    balances, unticked and ticked, the page's dollars equal figures worked
    out separately from the payload's shares by the D8 rules.

**Real CLI run (Codex).** `tassall TDM` prints the same figures as on
`main`, and engine-root `tassall --publish` exits 0. Publish once from a
scratch run root outside the repo whose configs add a blend of engine
example models, and confirm the blend page's data carries `calculator` with
one `funds` entry per fund and shares that sum to 1.

## Constraints

- **Zero computation in Presentation, with the one D10 exception.** `web.py`
  computes no figure and does no date arithmetic. `site.js` does only the D8
  arithmetic, in one function.
- **Layer boundaries.** The strategy publishes the schedule on its own
  output contract. Analytics reads `BacktestResult`, the `Model` and the
  sleeve runs it is given, and imports no strategy or Simulation helper.
- **Report signals guardrail (CLAUDE.md, #357, #360).** Decisions are read
  by label, never from the last row of a frame. Sleeve runs are the ones the
  blend already made; no sleeve is resolved or run again.
- **All dataclasses stay in `contracts.py`.**
- **No change to existing outputs.** Every figure, both signal cards, the
  workbook, the console and the summary CSV are identical. Blend weight rows
  are identical.
- **xenon:** max-absolute B, cyclomatic complexity <= 10. Current readings:
  `AnalyticsLayer.compute` 9, `_build_blend_signals` 10, `_sleeve_signal`
  10, `_build_portfolio_allocation` 8, `_portfolio_weight_rows` 7;
  `web.py` `_absolute_result` 10. Put new logic in new helpers.
- **No lab data in the repo.** Tests, docs and the mock use engine example
  models or made-up names only.
- **Naming.** Python stays `snake_case`.
- **No outside files** on the page, and **no em-dashes** anywhere.

## Docs

Update in this change:

- `CLAUDE.md`: in the hard rule "Presentation does zero computation" and in
  the publish bullet's sentence about `web.py` and `site.js`, add the D10
  exception by name. Add one sentence to the report-signals bullet: the
  calculator's shares come from Analytics and the rebalance schedule from
  the PORTFOLIO strategy.
- `docs/layers/presentation.md`: the Responsibility paragraph and the
  "Zero computation, one exception" bullet name the second exception; the
  static-site section describes the card, its text, the D8 arithmetic, the
  steps and that nothing is stored.
- `docs/layers/analytics.md`, "Monthly blend signals": `BlendAllocation`,
  the months, held and target, expected weights and their limit for a
  sleeve holding several funds, ownership, moves, the blocks.
- `docs/layers/strategies.md`: PORTFOLIO publishes `rebalance_due` one label
  ahead and `closing_weights`.
- `docs/ARCHITECTURE.md`: the Presentation box says "Zero computation";
  note the exception there.
- `docs/AGENTS.md`: wherever it states the Presentation rule without the
  exception, name it.
- `docs/decisions/2026-12.md`: a new entry, with its line in
  `docs/DECISIONS.md`. It records the exception, why the unticked setting
  follows the account and not the model's drifted weights, and what was left
  out. It supersedes nothing; the #360 entry's "combined holdings list" is
  what this delivers.
- Contract docstrings in `contracts.py`.

## Files

- `src/tassall/contracts.py`
- `src/tassall/strategies/buy_and_hold.py`
- `src/tassall/analytics/analytics.py`
- `src/tassall/presentation/web.py`
- `src/tassall/presentation/site_assets/site.js`
- `src/tassall/presentation/site_assets/site.css`
- `tests/strategies/` (PORTFOLIO tests), `tests/analytics/test_analytics.py`,
  `tests/test_model_blend_integration.py`,
  `tests/presentation/test_web.py`, `tests/test_contracts.py`
- `CLAUDE.md`, `docs/AGENTS.md`, `docs/ARCHITECTURE.md`,
  `docs/layers/presentation.md`, `docs/layers/analytics.md`,
  `docs/layers/strategies.md`, `docs/decisions/2026-12.md`,
  `docs/DECISIONS.md`

## Deferred

- **A calculator for the provisional month.** It needs balances from the day
  it is read, so it cannot reuse the month-end figures. The "Leaning to"
  card shows the direction.
- **Keeping typed figures in the browser.** One saved set per blend does not
  fit several accounts. Copy as text is the record.
- **Per-account labels** in the card or the copied text.
- **Share counts.** The card works in dollars.
- **Choosing which fund a cash change comes from.** A cash target spreads
  across all funds in proportion.
- **The model's drifted weights as a target.** They are shown as Expected %
  and used to split a shared fund. They are never a target.
- **A row for a fund the model does not list.**
- **Blends with a nested blend sleeve, a non-monthly tactical sleeve or a
  negative weight.** The card is blocked for them.
- **A month in which a sleeve holds nothing.** The card is blocked. A "Not
  invested" row was agreed at review and dropped in review #2: the
  uninvested money shares one brokerage cash balance with the reader's
  outside cash.
- **Exact figures for a sleeve that trades at the next close, and drift
  inside a sleeve that holds several funds.** Expected % and the split of a
  shared fund are estimates there, and the card says so.

## Review log

- v1 (2026-12-20): first draft, from the design agreed on the issue and the
  approved mock.
- v2 (2026-12-20): before any review, at the owner's request: the Expected %
  column, with closing weights published by the strategy (they also replace
  start-of-month weights in the ownership split), and the list of steps on
  the card and in the copied text.
- v3 (2026-12-20): review #2 (NO-GO, nine findings), all accepted.
  1. Rounding: round down and hand out the missing dollars by largest
     fraction; no negative target, no trade in an unchanged fund.
  2. Weights: a negative weight blocks; a zero-weight sleeve is left out.
  3. Lookups use `pd.Timestamp`; sleeve blocks are scoped by sleeve kind;
     `no_schedule` is its own reason; precedence is by reason; the
     membership block is defensive.
  4. Timing never blocks. The card states the price day and says when
     Expected % and a shared fund's split are estimates.
  5. Shares keep full precision; the mock is a fixture, with rows in the D5
     order; the engine payload is checked in the browser; the first note
     mentions the cash target.
  6. A table of what each state shows; the copied text uses the table's own
     cells.
  7. The "Not invested" row is dropped (owner's decision): a decision with
     no holding blocks the card.
  8. Strategy tests cover gaps, a NaN return, the last closing row and the
     appended label across weekends and leap years.
  9. A sleeve that only changes its weights has its own sentence; two more
     docs name the exception; the copy button reports success only on a
     real copy.
- v4 (2026-12-20): review #3 (NO-GO, five findings), all accepted.
  1. `execution` is read from every included `MODEL` sleeve's run, `ASSET`
     included; both estimate notes name Expected % and the shared-fund
     split.
  2. The card has its own price day over the included tactical signals
     (`prices_basis`, `prices_through`); `final_through` is not used for it.
  3. A zero-weight sleeve is left out of the card's checks, and the host's
     closing row at `B` must still be whole.
  4. A cash target of 0 alone is valid when ticked; the copied typed cells
     are the values read; the footnote says what each percent is.
  5. Amounts and totals are limited to $100,000,000; the copied columns
     are widened to fit.
- v5 (2026-12-20): review #4 (NO-GO, one blocking and one minor finding),
  both accepted.
  1. Rounding no longer snaps a target to a whole number first. It rounds
     down and hands out the missing dollars by the targets' own fractions.
     Two array checks cover the review's cases.
  2. The `mixed` price sentence says a common day is not available, which
     covers both different and missing days.
- v6 (2026-12-20): review #5, GO. One wording refinement folded in the
  rounding rationale: a whole-dollar target left slightly low is among the
  largest fractions, not necessarily the largest. No change to the rule.
- After the implementation review (2026-12-21), at the owner's request: a
  blocked card's intro is its first sentence only. The sentences about
  typing balances are left off a card that has no inputs.
