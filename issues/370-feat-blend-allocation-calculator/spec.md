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
**Status:** draft v1 (pre-Codex-review)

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
  its last row (D3).
- Analytics publishes a `BlendAllocation` on every `BlendSignals` (D4, D5).
- `web.py` composes the calculator's text and data (D6).
- `site.js` draws the card and does the reader arithmetic (D7, D8), with a
  "Copy as text" button and a "Clear" button.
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
asset") holds the pseudo-fund `FUND_NOT_INVESTED` at weight 1.0. It is
treated as a fund everywhere below and is labelled "Not invested" on the
page.

A sleeve is **unchanged** when `dict(held) == dict(target)`. Both lists come
from the same helper, so equal weights are equal floats.

### D3. Strategy: the rebalance schedule (`buy_and_hold.py`, `contracts.py`)

The PORTFOLIO strategy owns the rebalance rule. Today it builds
`rebal_dates` inside `_build_portfolio_allocation` and discards it. On the
last day of a month the report's target month has no row in the blend's
index yet, so Analytics cannot read whether that month rebalances. The
strategy publishes it.

`AllocationSeries` gains one optional field, last, with a default:

```python
rebalance_due: pd.Series | None = None  # label -> bool; PORTFOLIO only
```

For a PORTFOLIO run it is a bool Series indexed by the strategy's trading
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

`BuyAndHoldAsset` and the Allocation layer leave the field `None`.
Simulation already passes the `AllocationSeries` through to
`BacktestResult.allocations` unchanged, so no Simulation change is needed.

### D4. Contracts (`src/tassall/contracts.py`)

Add, next to `BlendSignals`:

```python
FUND_NOT_INVESTED = "NOT_INVESTED"


@dataclass(frozen=True)
class SleeveMove:
    """One sleeve's holdings in the balance month and the target month."""

    title: str
    held: tuple[str, ...]  # funds held in the balance month, display order
    target: tuple[str, ...]  # funds held in the target month, display order
    changed: bool


@dataclass(frozen=True)
class FundAllocation:
    """One row of a blend's allocation calculator."""

    fund: str  # ticker, or FUND_NOT_INVESTED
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
    funds: tuple[FundAllocation, ...]
    sleeves: tuple[SleeveMove, ...]
    blocked_reason: str | None = None  # None = figures available
    blocked_sleeve: str | None = None  # sleeve title, when one sleeve blocks
    blocked_month: date | None = None  # label of the missing decision
    blocked_tickers: tuple[str, ...] = ()
```

`BlendSignals` gains `allocation: BlendAllocation | None = None` as its last
field. A blocked `BlendAllocation` has empty `funds` and `sleeves` and
`rebalance_due` `False`.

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

**Blocks.** Checked in this order; the first that applies wins. For sleeve
checks, sleeves are taken in the blend's ticker order.

| `blocked_reason` | When | Extra fields |
|------------------|------|--------------|
| `membership` | any blend ticker has `membership` set | none |
| `no_weights` | `result.allocations.weights` has no row at `B`, or that row has a NaN, or `result.allocations.rebalance_due` is `None` or has no label `T` | `blocked_month` = `B` |
| `no_run` | a `MODEL` ticker with no `SleeveRun` | sleeve |
| `nested_blend` | the sleeve's model has strategy `PORTFOLIO` | sleeve |
| `not_monthly` | sleeve kind `tactical` with a run | sleeve |
| `waiting` | `SleeveSignal.final` exists and its `awaiting` is not empty | sleeve, `blocked_tickers` = `awaiting` |
| `no_signal` | `SleeveSignal.final` is `None` or has no stance | sleeve, `blocked_month` = `B` |
| `no_signal` | label `P` is not in the sleeve's `decision_data.final_possession` index, or the stance there is NaN | sleeve, `blocked_month` = `P` |

`blocked_sleeve` is the sleeve's `SleeveSignal.title`.

**Sleeve weights.** `w_s` is the sleeve's column of
`result.allocations.weights` at label `B`: its share of the blend at the
start of the balance month, after that month's rebalance if there was one.
The columns are the blend's ticker strings, which are the `SleeveSignal`
references. `n_s` is the sleeve's configured weight divided by 100 (Model
Store requires the weights to total 100).

**Who owns a fund's balance.** Sleeve `s` owns this share of fund `f`'s
balance at the close of `B`:

```
own(s, f) = w_s * held_s(f) / sum over sleeves s' of w_s' * held_s'(f)
```

where `held_s(f)` is the fund's weight in the sleeve's held list, 0 when
absent. This uses start-of-month weights for a month-end split. It is exact
when every sleeve that held the fund earned the same return on it during
`B`, because then each sleeve's dollars in the fund grow by the same factor.
Sleeves on different `trade_execution` bases can differ slightly; that is
accepted and stated in the layer doc. A fund whose denominator is 0 is not
held.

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
sleeves with `w_s > 0`, at least one of which changed. It lists
`(sleeve title, own(s, f))` in the blend's ticker order. Otherwise it is
`()`.

**Order of `funds`.** Funds held in `T` first, in order of first appearance
walking the sleeves in ticker order and each sleeve's target list in display
order. Then funds held only in `B`, in order of first appearance walking the
held lists the same way.

**`sleeves`.** One `SleeveMove` per blend ticker, in ticker order, with the
fund names of its held and target lists and `changed` (the opposite of
unchanged in D2).

**`rebalance_due`.** `bool(result.allocations.rebalance_due.at[T])`.

Worked example (the mock's second month). Sleeves A 50%, B 20%, C 20%,
D 10%. Held: A VEU; B VEU and SPY, half each; C TLT; D QQQ. Target: A SPY;
B VEU and SPY, half each; C TLT; D DBC. With `w` = 0.512, 0.196, 0.201,
0.091: VEU is owned 0.512 / (0.512 + 0.098) = 83.9% by A and 16.1% by B.
A changed and B did not, so `moves(VEU)` is SPY 0.839 and VEU 0.161.
`moves(QQQ)` is DBC 1.0. Target weights: VEU 0.10, SPY 0.60, TLT 0.20,
DBC 0.10, QQQ 0.

### D6. Report data (`src/tassall/presentation/web.py`)

`_blend_signals` adds a third key, `calculator`, built by a new helper
`_blend_calculator(signals)`. It is `None` when `signals.allocation` is
`None`. `web.py` composes every sentence and formats nothing numeric except
the percentages inside sentences; it does no arithmetic on the shares.

Month text: `Bm` = `balance_end` as `%B %Y`, `Tm` = `target_end` as `%B %Y`,
`Bs` and `Ts` the same as `%B`. Dates use the existing `_signal_day`. Lists
of names use the existing `_word_list`. The pseudo-fund is written
"Not invested" as a row name and "no holding" inside a sentence.

Keys:

| Key | Value |
|-----|-------|
| `title` | `Allocation calculator for {Tm}` |
| `intro` | `From the final {Bm} signals, on prices through {day}. Type one account's balances at the end of {Bm}. Nothing typed here is saved or added to the site.` The clause `, on prices through {day}` is left out when `signals.final_through` is `None`. |
| `message` | `None` when available; otherwise `No figures for {Tm}. ` plus the block sentence below |
| `rebalance` | `allocation.rebalance_due` |
| `rebalance_note` | `{Tm} is a rebalance month for this blend.` or `{Tm} is not a rebalance month for this blend.` |
| `balance_heading` | `Balance at end of {Bm}` |
| `target_heading` | `Target for {Tm}` |
| `copy_title` | `allocation for {Tm}` |
| `funds` | list of `dict(name, tag, target, moves)` in the contract's order; `moves` is a list of `[name, share]` |
| `follow_notes` | list of sentences, below |
| `rebalance_notes` | list of sentences, below |

A fund's `tag` is `new for {Ts}` when it is not held in `B`,
`held in {Bs} only` when its `target_weight` is 0, otherwise `None`.

Block sentences:

| Reason | Sentence |
|--------|----------|
| `membership` | `This blend's weights follow a membership file.` |
| `no_weights` | `The blend has no weights for {blocked month as %B %Y}.` |
| `no_run` | `{sleeve} was not run for this report.` |
| `nested_blend` | `{sleeve} is a blend, and its holdings are not listed.` |
| `not_monthly` | `{sleeve} has no monthly signal.` |
| `waiting` | `{sleeve} is waiting for prices for {tickers}.` |
| `no_signal` | `{sleeve} has no signal for {blocked month as %B %Y}.` |

`follow_notes`, in order:

1. `Not rebalanced. The account keeps its own percentages, and only a sleeve whose holdings change trades.`
2. One sentence per changed sleeve, in order:
   `{title} moves from {held funds} to {target funds}.`
3. One sentence for the unchanged sleeves, when there are any:
   `{titles} keep their holdings.`, or `{title} keeps its holdings.` for one.
4. One sentence per fund with `owners`:
   `{fund} was held by {count} sleeves. Its balance is counted as {share} {title}, ... and {share} {title}, by the weights the sleeves had in the blend at the start of {Bm}.`
   Shares are percentages with one decimal.

`rebalance_notes` is one sentence:
`Rebalanced. The total, less cash, is split by the blend's target weights: {title} {weight}%, ..., {title} {weight}%.`
with each sleeve's title and configured weight from `signals.sleeves`.

When blocked, `funds`, `follow_notes` and `rebalance_notes` are empty lists
and `rebalance` is `False`.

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
- Table columns: `Holding`, `balance_heading`, `Actual %`, `target_heading`,
  `Target %`, `Change`.
- First row "Cash / money market" with the small line "outside the model":
  a text input for the balance and a text input for the target whose
  placeholder is "unchanged".
- One row per fund: name, its `tag` as a small line, a text input for the
  balance. A blank input counts as 0.
- A Total row.
- Under the table: a problem line (D8), the notes as a list
  (`follow_notes` when the box is unticked, `rebalance_notes` when ticked),
  and the fixed line "Each percent is the dollar figure beside it as a share
  of the total less cash."

Every input has an `aria-label` naming its row and column. Inputs use
`inputmode="decimal"`.

**Clear** empties every input and leaves the checkbox as it is.

**Copy as text** copies the table as fixed-width text:

```
Example blend - allocation for December 2026
Not rebalanced: the account keeps its own percentages.

Holding                    Balance  Actual %      Target  Target %     Change
Cash / money market          2,000                 2,000                    0
VEU                         21,500     60.6%      21,500     60.6%          0
SPY                          3,600     10.1%       3,600     10.1%          0
TLT                          7,300     20.6%       7,300     20.6%          0
DBC                              0                 3,100      8.7%     +3,100
QQQ                          3,100      8.7%           0               -3,100
Total                       37,500    100.0%      37,500    100.0%          0

Balance at end of November 2026. Target for December 2026.
```

- Line 1 is the report's model name (the page's existing `M.name`), ` - `,
  and `copy_title`.
- Line 2 is `Rebalanced to the target weights.` when the box is ticked.
- Column widths: 22 left-aligned, then 12, 10, 12, 10, 11 right-aligned.
- The last line is `balance_heading`, `. `, `target_heading`, `.`.
- It uses `navigator.clipboard.writeText` when present and falls back to a
  temporary `textarea` with `document.execCommand('copy')`. The button reads
  "Copied" for 1.5 seconds on success, "Copy failed" on failure, and
  "Nothing to copy yet" for 1.5 seconds when no figures are shown.

The page stores nothing: no `localStorage`, `sessionStorage`, cookie or
request. Reloading the page clears the inputs.

### D8. The reader arithmetic (`site.js`)

This is the whole of the arithmetic the page may do. Keep it in one function
that takes the published data, the typed strings and the checkbox, and
returns the figures, so the drawing code holds no arithmetic.

**Reading an input.** Remove `$`, commas and white space. Empty is 0 and
counts as blank. Otherwise take `Number(text)`: a value that is not finite
or is negative is **bad**; a good value is rounded to whole dollars.

**Sums.** `held` = sum of the fund balances. `total` = cash balance + `held`.
`cash_target` = the cash balance when the cash target is blank, otherwise
the typed target. `invest` = `total` - `cash_target`.

**Problems.** The first that applies is shown on the problem line and no
target or change is shown:

1. Any bad input: `Enter amounts as plain dollar figures.` The input gets
   the `bad` class.
2. `cash_target` > `total`: `The cash target is more than the total.`
3. Box unticked, something typed, and `held` is 0:
   `There are no fund balances to carry forward. Tick the box to split the total by the target weights.`

With nothing typed at all, there is no problem line and no figures.

**Targets before rounding**, for each fund row `g`:

- Unticked: `(invest / held) * sum over fund rows f of balance_f * share(f, g)`,
  where `share(f, g)` is the published share in `f`'s `moves`, 0 when
  absent.
- Ticked: `invest * target_g`.

**Rounding.** Round each target to whole dollars, then add
`invest - (sum of the rounded targets)` to the row with the largest
unrounded target (the first such row on a tie). The targets then sum to
`invest`.

**Shown figures.**

- `Actual %` = `balance / held`, one decimal; blank when the balance is 0.
- `Target %`: ticked, the published `target`, blank when 0, shown even
  before anything is typed; unticked, `target dollars / invest`, blank when
  the target is 0 or `invest` is 0.
- `Change` = target - balance, written `+1,234`, `-1,234` or `0`. For the
  cash row it is `cash_target` - cash balance.
- Dollars use `toLocaleString('en-US')` on whole numbers.
- Total row: `total`; `100.0%`; `total`; `100.0%`; `0`. The two dollar
  totals show once something valid is typed; the `Actual %` total shows when
  `held` > 0.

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
> figure, and nothing typed is stored or leaves the page.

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
- `BuyAndHoldAsset` and a TAA model leave `rebalance_due` `None`.

**Analytics** (`tests/analytics/test_analytics.py`), on hand-built sleeve
runs in the style of the #360 tests:

- A blend of single-fund sleeves where one sleeve changes: target weights,
  moves, order of funds, `SleeveMove` rows, `rebalance_due` read at `T`.
- A fund shared by three sleeves where two leave: `own` matches the weights
  row at `B`, `moves` splits the balance, and `owners` lists the three in
  ticker order. The same fund with no sleeve leaving has `owners` `()` and
  `moves` of itself at 1.0.
- The worked example in D5, to four decimals.
- A sleeve holding two funds that keeps both is unchanged; one that swaps
  one fund pools and re-splits.
- A plain ticker and an `ASSET` sleeve hold themselves in both months.
- A decision with a stance and no holdings gives `FUND_NOT_INVESTED`, as a
  target and as a held fund.
- A fund held only in `T` has `held` `False` and moves of itself; a fund
  held only in `B` has `target_weight` 0.0 and comes after the `T` funds.
- Every block in the D5 table, each with its extra fields, and the order
  when two apply.
- The month-end case: as-of on the last day of a month, `T` is the appended
  label and `rebalance_due` is read from it.
- For every available case: each fund's `moves` sum to 1 and the target
  weights sum to 1, within 1e-9.
- `compute` without `sleeves` leaves `blend_signals` `None`. Every existing
  `BlendSignals` assertion still passes.

**Integration** (`tests/test_model_blend_integration.py`): the #360 blend
fixture's report carries an available `allocation` whose funds and sums
satisfy the invariants above, in a serial run. No sleeve is run again: the
strategy-run count is unchanged.

**Web** (`tests/presentation/test_web.py`), on hand-built `BlendAllocation`:

- Every key of the D6 table for an available allocation, with and without
  `final_through`.
- Tags: new, held only, neither.
- `follow_notes` for no changed sleeve, one, several; one and several
  unchanged sleeves; a fund with `owners`; the pseudo-fund in a sentence and
  as a row name.
- `rebalance_notes`.
- Every block sentence.
- `calculator` is `None` when `allocation` is `None`, and the payload of a
  report without `blend_signals` is unchanged.

**Contracts** (`tests/test_contracts.py`): the three new dataclasses are
frozen; `BlendSignals.allocation` and `AllocationSeries.rebalance_due`
default to `None`.

**Browser checks** (Claude at `/review-implementation`, headless Edge, light
and dark; Codex is not required to drive a browser). There is no JavaScript
test runner in this repo, so the arithmetic is checked on a harness page: a
published blend report whose `calculator` data is replaced with the mock's
second month, with a script that fills the inputs and dispatches `input`
events.

Balances: cash 2,000; VEU 21,500; SPY 3,600; TLT 7,300; QQQ 3,100; DBC blank.

1. Unticked, with the moves from the D5 worked example (VEU to VEU 0.1607
   and SPY 0.8393): targets VEU 3,455, SPY 21,645, TLT 7,300, DBC 3,100,
   QQQ 0; changes -18,045, +18,045, 0, +3,100, -3,100; `Actual %` 60.6,
   10.1, 20.6, blank, 8.7; `Target %` 9.7, 61.0, 20.6, 8.7, blank.
2. Ticked: targets 3,550, 21,300, 7,100, 3,550, 0, summing to 35,500.
3. Cash target 5,000 ticked: `invest` 32,500 and the targets sum to it; cash
   change +3,000.
4. Each problem line, and that a bad input shows no targets.
5. Nothing typed: no figures; ticking the box shows the published
   `Target %` only.
6. Clear empties the inputs and keeps the box.
7. Copy as text on a real click in a visible Edge window pastes the D7
   layout.
8. A blocked card shows only its message.
9. On a scratch run root with a blend of engine example models: the card
   sits under the two signal cards, reads correctly in light and dark, and
   no report has a script error. Tactical and other reports are unchanged.
10. After typing, the page's `localStorage` and `sessionStorage` are empty.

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
  static-site section describes the card, its text, the D8 arithmetic and
  that nothing is stored.
- `docs/layers/analytics.md`, "Monthly blend signals": `BlendAllocation`,
  the months, held and target, ownership and its same-return assumption,
  moves, the blocks.
- `docs/layers/strategies.md`: PORTFOLIO publishes `rebalance_due` one label
  ahead.
- `docs/ARCHITECTURE.md`: only if its Presentation box or invariants need
  the exception noted.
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
- `CLAUDE.md`, `docs/layers/presentation.md`, `docs/layers/analytics.md`,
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
- **The model's drifted weights as a target.** They are used only to split a
  shared fund.
- **A row for a fund the model does not list.**
- **Blends with a nested blend sleeve or a non-monthly tactical sleeve.**
  The card is blocked for them.

## Review log

- v1 (2026-12-20): first draft, from the design agreed on the issue and the
  approved mock.
