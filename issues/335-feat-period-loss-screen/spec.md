# One-period-loss eligibility screen with substitution down the ranking (#335)

**Type:** feat - opt-in Decision-layer override: an offensive candidate that
lost `period_loss_threshold` percent or more over the trading period just
ended is ineligible; the model holds the highest-ranked eligible candidate(s)
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/market_data/market_data.py`,
`src/tassall/indicators/period_return.py` (new),
`src/tassall/indicators/indicators.py`,
`src/tassall/signals/signals.py`, `src/tassall/decisions/decisions.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Branch:** feat/period-loss-screen  (this PR closes #335)
**Status:** GO v5 (approved for implementation)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The Decision layer is a confirmed pass-through today, apart from the
membership empty-offensive fallback (#199). This change adds its first
discretionary override: a one-period-loss eligibility screen on the offensive
universe.

When a model sets `period_loss_threshold: T` (a whole percent number), an
offensive candidate whose total return over the trading period just ended is
`-T%` or worse is ineligible. The model holds the highest-ranked eligible
candidate. The test applies down the whole ranking: the replacement must pass
too. The screen never changes possession and never touches the defensive
universe.

The need is concrete. The maintainer's research workspace has pre-registered a
formal test of this rule (after two N=1 stock sleeves re-held a stock that had
just fallen 33.9% and then fell a further 37.6%), and the test cannot be run
without engine support. This spec delivers the rule, its audit trail, the
parameter (settable and sweepable), and the debug-dump surfaces. Explaining a
substitution in the results workbook is split to #336 and waits on the
research verdict.

**This un-defers one slice of the deferred Decision override logic, on the
owner's explicit instruction (#335).** Only the one-period-loss screen is in
play. Gate 2, the asset and model drawdown thresholds, TIMEOUT, AUDIBLE /
TURNOVER, decision flags and DecisionProfile all stay deferred.

With `period_loss_threshold` unset (the default), nothing changes: no new
frames, no new sheets, and every existing output is identical.

## Scope

In scope:

- `Model.period_loss_threshold` (optional whole number), INI parsing,
  validation at load and after overrides, including distinct offensive
  ticker names on a screened model (D12), and the screened warmup (D1-D3).
- A one-period return per offensive ticker in the Indicator layer (D4), and
  the Market Data clean-calendar requirement it creates (D11).
- The full offensive ranking and the per-candidate return carried through
  `SignalData` (D5).
- The screen, the substitution, the screened offensive sleeve and the audit
  trail in the Decision layer (D6-D7).
- Debug-dump sheets, a Parameters-tab row, one aggregated log line (D9).
- Wording fixes where `SUBSTITUTION` is described as drawdown-only (D10).
- Docs and a decision-log entry.

Out of scope:

- Results-workbook surfacing of substitutions (Offensive Signals screened-out
  column, Trades tab indicators, Read Me line) - #336. Until it lands, a
  screened workbook shows the replacement without explaining it (see D8).
- Fractional thresholds, a depth cap on the ranking walk, a configurable loss
  lookback.
- Substitution to cash or defensive, falling to the least-bad candidate,
  intra-period stop-losses, and every other deferred override.
- Supporting a ticker repeated within `offensive_tickers` on a screened
  model (it is rejected, D12), and rejecting repeats on unscreened models
  or in other roles (#337).
- `asset_drawdown_threshold`: the commented-out placeholder in
  `configs/defaults.ini` stays exactly as is.
- Any change to shipped model INIs. No shipped model sets the parameter.

## Design

All decisions below are owner-approved (issue #335 body, 2026-12-01, and the
spec-time resolutions that followed). D-numbers are referenced from Tests and
from the hand-off.

### D1 - The parameter

- New flat field on `Model` in `src/tassall/contracts.py`, placed directly
  after `num_defensive_assets`:
  `period_loss_threshold: int | None = None`.
- Meaning: a whole percent number. `period_loss_threshold: 10` makes a
  candidate ineligible when its one-period return is `<= -(10 / 100.0)`.
  `None` means no screen.
- INI: read in `_parse_core` (`model_store.py`). An absent key or a blank
  value hydrates to `None`; a blank value is how a section switches off a
  value inherited from a `[DEFAULT]`. Any other value goes through the
  existing `_parse_int_value` (`model_store.py:1360`), so `7.5` fails with the
  standard "must be an integer" `ModelError`.
- The field is flat, not inside `TaaConfig`, on purpose: `--set` coercion
  (`cli.py:103` `_unwrap_optional` + `_coerce_primitive`) and the generic
  integer sweep (`cli.py:892` `_is_scalar_int_sweep_field`) both key on flat
  `Model` fields typed `int` or `int | None`. No CLI change is needed.
  `--set period_loss_threshold=10` and
  `--sweep 'period_loss_threshold={5,10,15}'` must work as-is; tests pin both.
- A new shared constant in `contracts.py`:
  `PERIOD_RETURN_COL = "period_return"` (the indicator column name, used by
  the Indicator and Signal layers).

### D2 - Validation at both seams

Add a module-level function in `model_store.py`:

```python
def validate_period_loss_threshold(model: Model) -> None:
    """Raise ModelError when period_loss_threshold cannot apply to model."""
```

`model.period_loss_threshold is None` returns immediately. Otherwise, in this
order:

1. Value that is not a plain `int` (a `float`, a `str`, or a `bool`):
   `ModelError`
   `"Model '<name>': period_loss_threshold must be a whole number (got <v!r>)"`.
   This runs BEFORE the range check. The CLI already coerces `--set` and
   `--sweep` values to `int`, but programmatic `RunSpec` flat overrides bypass
   that coercion, so `7.5` or `True` can reach this seam.
2. Value outside `1..99`: `ModelError`
   `"Model '<name>': period_loss_threshold must be a whole number from 1 to 99 (got <v>)"`.
3. The model is not a TAA model: `ModelError`
   `"Model '<name>': period_loss_threshold applies only to TAA strategies; set it on the constituent sections"`.
   A TAA model is one whose `strategy` is a TAA strategy AND whose
   `taa_config` is not `None`. Both must hold. Checking `taa_config` alone
   is not enough (review #3): a programmatic override can attach a
   `taa_config` to a PORTFOLIO model, which then still dispatches as
   PORTFOLIO (`orchestrator.py:623`) and would ignore the screen. Decide
   "TAA strategy" the way hydration does: factor the `("XDM", "BAA")`
   tuple in `_parse_strategy_specific` (`model_store.py:610`) into one
   module constant used by both.
   This is deliberate fail-fast. A PORTFOLIO of `MODEL|` sleeves that carried
   the parameter would otherwise run unscreened and read as "the screen made
   no difference".
4. `model.trading_frequency` not one of `ME`, `W-MON`..`W-FRI`, `D`, `B`:
   `ModelError`
   `"Model '<name>': period_loss_threshold supports trading_frequency ME, W-MON..W-FRI, D or B (got <f>)"`.
   The warmup (D3) and the clean-calendar requirement (D11) are defined for
   these cadences only.
5. Repeated resolved offensive ticker names (D12): `ModelError`
   `"Model '<name>': period_loss_threshold requires distinct offensive tickers (repeated: <names>)"`.

Call sites (both required):

1. `_finish_hydration` (`model_store.py`), next to
   `validate_universe_role_disjointness(model)`. This covers `load()`,
   `load_section()` (and so `MODEL|` constituents) and universe-file models.
2. `_validate_model_overrides` (`orchestrator.py:1399`), which runs on the
   final model of every override path (`--set`, `--sweep`, batch workers and
   programmatic `RunSpec` overrides, including ticker-list and direct
   `taa_config` overrides).

The warmup handling in D3 happens at the same two seams, after validation.

Accepted consequence (owner decision): the parameter cannot sit in a
file-level `[DEFAULT]` or in `defaults.ini` when that scope also contains an
ASSET or PORTFOLIO section, because the section inherits it and fails. The
loader cannot tell an inherited value from one written in the section.

### D3 - Warmup for a screened model

`_derive_warmup_days` (`model_store.py:1281`) derives warmup from LBP
lookbacks only. The one-period return at the decision that drives the first
live period needs two consecutive period closes before `start_date`. A model
whose longest lookback is shorter than that (for example monthly trading with
nothing longer than a 20-day lookback) would have no one-period return at its
first decision, and a missing return passes (D6), so the screen would be
silently off there.

**Screened warmup.** Add a module-level helper in `model_store.py`:

```python
def period_loss_warmup_days(model: Model) -> int:
    """Warmup for a screened TAA model: LBP reach or two period closes."""
```

It returns `max(<the _derive_warmup_days computation on model.taa_config>,
<floor for model.trading_frequency>)`, computed from the model's CURRENT
`taa_config` and cadence, never from the stored `model.warmup_days`. Floors
(calendar days), as a named constant table:

| cadence | floor | why |
|---|---|---|
| `ME` | 62 | `(1 + 1) * 31`, the existing monthly conversion: always spans two month-ends |
| `W-MON`..`W-FRI` | 16 | `(1 + 1) * 8`, the existing weekly conversion |
| `D`, `B` | 7 | two consecutive trading days must precede `start_date`; the existing daily conversion (4) can contain only one trading day across a three-day weekend |

Factor the LBP derivation into a module-level function so
`_derive_warmup_days` and this helper share one implementation.

**Where it is applied.**

- Hydration (`_finish_hydration`, after validation): if the threshold is set,
  `warmup_days = period_loss_warmup_days(model)`. If it is unset the model is
  returned untouched.
- Override seam (`_validate_model_overrides`, after validation). It gains a
  keyword parameter carrying the pre-override base model; its three call
  sites (`orchestrator.py:1748`, `:1779`, `:1793`) pass the `model` they
  started from. Three cases:

  | base threshold | final threshold | final `warmup_days` |
  |---|---|---|
  | any | set | `period_loss_warmup_days(final)` |
  | set | `None` (screen cleared) | the LBP derivation on the final `taa_config` |
  | `None` | `None` | exactly what the existing override code produced |

Why these three cases (reviews #1 and #2):

- A stale floor must not survive an override. Loading a screened `ME` model
  whose only lookback is `1 D` gives 62. Overriding only `trading_frequency`
  to `D`, or clearing the threshold with a programmatic `None` override, or
  replacing `taa_config` directly, must each give exactly what loading that
  final configuration directly gives. More warmup changes the fetch window
  and the debug-dump history.
- The unscreened-to-unscreened row preserves legacy behaviour byte for byte,
  including two things that are NOT general invariants and are deliberately
  left alone: `test_taa_scalar_only_preserves_warmup`
  (`tests/test_orchestrator.py:1735`) expects a hand-built model's 37 days to
  survive a breadth-only override, and a direct programmatic `taa_config`
  replacement keeps the stored warmup today. Neither is changed by this
  spec. Draft v2's "derive always" rule would have changed both.

Also:

- `warmup_days` stays non-overridable by the user (the existing guard in
  `_partition_overrides` is unchanged); this is the engine deriving it.
- Update the `Model.warmup_days` comment in `contracts.py` to say it covers
  the LBP lookbacks and, when the screen is on, two period closes.
- A larger warmup changes the fetch window, so on a REAL run turning the
  screen on can change the fetched history when the floor binds. That is
  intended. The "identical with the screen on and off" statements in D5 are
  about identical input `PriceData`.

### D4 - Indicator layer: the one-period return

**Definition.** The one-period return of a ticker is the change between its
closes in two consecutive trading periods, where:

- A *period* is a `trading_frequency` bucket that contains at least one
  canonical trading-calendar row. A bucket with no canonical row is not a
  period (a weekend on daily trading; a week the market never opened).
- **Causality.** A canonical row may only contribute to a period whose
  label is on or after the row's own date. A later price must never change
  an earlier label's return.
- A ticker's *period close* is its last non-NaN price on a canonical row
  inside that period, in the price frame AS MARKET DATA DELIVERS IT, or NaN
  if the frame has none.
- `period_return[p] = close[p] / close[p-1] - 1` over consecutive periods.
  It is NaN when either close is NaN. This computation itself fills
  nothing.

**Prices as delivered: a carried-forward price counts (owner decision,
review #3).** `MarketData.fetch` builds the availability mask and then
forward-fills prices (`market_data.py:296-321`), so `PriceData.prices` has
no interior NaN: a ticker priced 100, then missing for a period, then 80
arrives as 100, 100, 80. The screen uses those prices unchanged:

- In the missing period the return is 0% from the carried price, and the
  availability mask (step 2 below) makes the cell NaN, as it does the score.
- In the period the ticker comes back, the return is -20%, measured from
  the last known price. It COUNTS: the cell is available, and the candidate
  fails a 10 threshold. This matches how every LBP score already treats
  carried prices, and how the research replay computed its one-month
  return.
- Only leading history has genuine NaN closes (before a ticker's first
  price): there the return is NaN and the candidate passes.
- A price observed while the ticker was outside its membership window is a
  real price and counts as history. Membership gates only the decision
  date, through the existing availability mask.
- No per-period availability is carried into the endpoint calculation. That
  alternative was considered and rejected.

This is a new, self-contained computation. Drafts v1 and v2 reused the LBP
period-performance code; review #2 showed that is wrong for this purpose in
ways that are legacy LBP behaviour and must not be touched here:

- On monthly-native inputs with mixed reporting dates (one ticker on the
  15th, another at month-end, two joined rows per month) the ME-source branch
  takes `pct_change` between adjacent rows and can report 0% for a month in
  which the ticker fell 20%.
- On a daily-resolved model with monthly-dated observations, the business
  month-end bucketing can put a weekend-dated month-end observation
  (2024-03-31, a Sunday) in the following month and repeat the prior return.
- After an empty bucket, a forward-filled value inside the next bucket can
  re-apply an old loss.

The LBP scores keep their existing behaviour exactly. `lbp.py` is not
changed.

**New module `src/tassall/indicators/period_return.py`** with one public
function:

```python
def compute_period_return(
    prices: pd.DataFrame,
    tickers: list[str],
    trading_frequency: str,
    trading_calendar: pd.DatetimeIndex | None,
) -> pd.DataFrame:
    """One-trading-period total return per ticker (see D4 definition)."""
```

Reference implementation (the definition above, literally):

```python
calendar = prices.index if trading_calendar is None else trading_calendar
if trading_frequency == "B":
    calendar = calendar[calendar.dayofweek < 5]          # see "B cadence" below
canonical = prices[[t for t in tickers if t in prices.columns]].reindex(calendar)
closes = canonical.resample(trading_frequency).last()   # last non-NaN per bucket
rows = pd.Series(1, index=calendar).resample(trading_frequency).count()
closes = closes.loc[rows.index[rows > 0]]                # keep real periods only
returns = closes.pct_change(fill_method=None)            # one-period lookback, no fill
```

**B cadence (review #3).** pandas assigns a Saturday or Sunday row to the
PRECEDING Friday's `B` bucket, and Market Data's clean-calendar builder does
not require weekdays, so a canonical weekend row can exist. Without the
filter, a Sunday price of 75 after Thursday 100 and Friday 100 turns Friday's
0% into -25%: a later price retroactively disqualifying Friday's leader. On
`B` trading the canonical weekend rows are therefore dropped before
bucketing, so a business-day label's close is the last canonical weekday
close on or before it. The other supported cadences (`ME`, `W-MON`..`W-FRI`,
`D`) already label a row on or after its date. The legacy score grid's own
`B` behaviour is not changed by this spec.

The arithmetic is a price lookback (`pct_change`). It is unrelated to
Allocation's decision `shift(1)`, which stays the only decision shift.

The result is indexed by the resample labels of the real periods (the same
label convention the score frame uses). It does not depend on
`source_frequency` and needs no unit mapping.

**In `IndicatorLayer.compute`** (`indicators.py:88`), for
`Universe.OFFENSIVE` only, and only when
`model.period_loss_threshold is not None`:

1. Call `compute_period_return(prices.prices, <offensive ticker names>,
   model.trading_frequency, prices.trading_calendar)`.
2. Apply `_apply_availability` (`indicators.py:186`) with the same arguments
   used for `lbp_score` (including `canonical_projection` for membership
   models), so an unavailable (date, ticker) cell is NaN.
3. **Align to the score frame. The offensive `lbp_score` frame's index is
   authoritative**: reindex the return frame to it with NO fill. A score-frame
   label the return frame lacks is NaN (the candidate passes, D6). A
   return-frame label the score frame lacks is dropped. The assembled
   offensive universe frame must have exactly the index it has with the
   screen off.
4. Publish it as a second indicator column per ticker:
   `(ticker, PERIOD_RETURN_COL)` next to `(ticker, "lbp_score")`.

Notes:

- `_build_multiindex_df` (`indicators.py:237`) pairs frames with names
  derived from `model.indicators` and enforces an equal count. Change it to
  take explicitly named frames. `model.indicators` is NOT extended:
  `period_return` is not a user-selectable indicator and `indicators: LBP`
  stays the only config value. The existing selection semantics must survive
  unchanged and stay covered by
  `tests/indicators/test_indicators.py::TestIndicatorSelection`: `LBP` plus
  an unknown indicator still raises, and an unknown-only list still produces
  empty frames.
- Only `prices.prices` (the signal frame, bounded by `end_date`) is read. The
  `next_close` execution tail must never feed this.
- The computation counts `trading_calendar` rows, never the raw outer-joined
  index, in every cadence. D11 makes sure a clean calendar exists where the
  cadence needs one.
- On an open run the terminal row is a period-to-date return, exactly as the
  terminal `lbp_score` is a period-to-date score. No special handling.
- Possession and defensive universe frames are unchanged in every case.
- Existing consumers select `lbp_score` by name
  (`signals.py:113`, `simulation.py:335`, `analytics.py:586`,
  `excel.py:1280`), so the extra column does not disturb them.

### D5 - Signal layer: the full ranking and the returns

The Signal layer still makes the unscreened pick. `by_universe["offensive"]`
keeps its exact current meaning and shape (`next_asset_1..num_assets`), so
the original pick is always on record.

`SignalData` (`contracts.py:596`) gains two optional fields, both `None`
unless `model.period_loss_threshold is not None`:

- `offensive_ranking: pd.DataFrame | None = None` - index identical to the
  offensive signal frame; columns `rank_1..rank_K` where K is the number of
  offensive score columns; each cell a ticker string or `None`. Row t lists
  every candidate with a non-NaN score at t, best first, in the Signal
  layer's existing order (PERF: highest score first; RANK: lowest first;
  ties resolved exactly as `_select_top_n` resolves them today). The screen
  does not re-rank.
- `offensive_period_returns: pd.DataFrame | None = None` - index identical to
  the offensive signal frame; one float column per offensive ticker; the
  `PERIOD_RETURN_COL` level of the offensive indicator frame, passed through
  unchanged (duplicate ticker columns dropped, first kept, as
  `simulation.py:337` does for scores).

Implementation constraints:

- One ranking pass. `_select_top_n` (`signals.py:381`) logs live-period gap
  warnings; calling it twice would duplicate them. When the threshold is set,
  rank once at width `max(num_assets, K)`, take the leading `num_assets`
  columns for `next_asset_*` and the leading K columns for `rank_*`. The
  `next_asset_*` frame must be identical to what today's call produces.
- When the threshold is unset, the offensive path is today's code path
  exactly, and both new fields are `None`.
- Given identical input `PriceData`, turning the screen on must not change
  `by_universe` at all: the possession, offensive and defensive frames are
  identical (values, index and columns) with the threshold set and unset.
  D4's score-index alignment is what guarantees the index part. (On a real
  run the screened warmup can fetch a longer history, D3; that is a
  different input, not a Signal-layer difference.)
- If the threshold is set but the offensive indicator frame has no
  `PERIOD_RETURN_COL` level, raise `ValueError` (contract breach, fail fast).
- The defensive and possession paths are untouched.

`SignalData`'s docstring currently says "Selections only: scores stay in
IndicatorData". Update it: the two new frames are screen inputs carried for
the Decision layer, which by the layer-boundary rule may not read
`IndicatorData` or prices itself.

### D6 - Decision layer: the screen

`DecisionLayer.compute(signals, model)` keeps its signature. When
`model.period_loss_threshold is None`, the code path and outputs are exactly
today's. When it is set:

**Per-row rule.** For row t, let `R` be the row's ranked candidates
(`rank_1..rank_K`, non-null, in order), `N = model.num_assets`, and
`limit = -(model.period_loss_threshold / 100.0)`.

- `fail(c)` is true when candidate c's one-period return at t is
  `<= limit + _PERIOD_LOSS_TOLERANCE`, with the module constant
  `_PERIOD_LOSS_TOLERANCE = 1e-9`. The rule is inclusive ("-10% or
  worse"), and binary floating point breaks a bare `<=`: prices 100 then
  90 give `-0.09999999999999998` in pandas, which a bare comparison with
  `-0.10` would pass. The tolerance is far below any real price move.
- A NaN or missing return is NOT a failure (the candidate passes).
- `E` = candidates in `R` that pass, in rank order. `F` = candidates in `R`
  that fail, in rank order.
- `h = min(N, len(R))`.
- `held = (E + F)[:h]` - eligible candidates first in rank order, then, only
  if fewer than `h` candidates passed, the highest-ranked failed candidates.
- Screened offensive row: `next_asset_1..N` = `held`, padded with `None`.
- `last` = the lowest-ranked member of `held` that is in `E` (if any).
- `screened_out` = members of `F` that are not in `held` and rank above
  `last`, in rank order. Empty when `held` contains no eligible candidate.
- `failed_held` = members of `held` that are in `F`, in rank order.

Worked examples (N = 1 unless stated):

| Ranking (fail marked `x`) | `held` | `screened_out` | `failed_held` |
|---|---|---|---|
| `A B C` | `A` | - | - |
| `Ax Bx C D` | `C` | `A B` | - |
| `Ax Bx Cx` (all fail) | `A` | - | `A` |
| N=2: `Ax B C` | `B C` | `A` | - |
| N=2: `Ax Bx C Dx` (one passes) | `C A` | `B` | `A` |
| N=2: `Ax B` (K=2) | `B A` | - | `A` |

Invariants (tests pin each):

- I1: threshold unset -> no new frames; every existing frame identical.
- I2: a row where no candidate in the Signal layer's top-N fails -> screened
  row equals the Signal row.
- I3: the number of filled slots in a screened row equals the number in the
  Signal row. The screen never empties the offensive selection, so it can
  never trigger the empty-offensive fallback and never changes possession.
- I4: the screened row's SET of assets differs from the Signal row's set if
  and only if `screened_out` is non-empty. (A same-set reorder, as in the
  last example, is not a substitution; slot weights are equal.)

**Indexes.** The screen is evaluated on the offensive Signal frame's own
index (the ranking and returns frames share it, D5). The possession frame
can have a different index when the universes use different LBP units.
Today's alignment rules are kept: the screened offensive frame keeps the
offensive Signal frame's index and columns; `final_assets` assigns only
dates present in the offensive frame (the existing present-date logic in
`_build_final_assets`); and `screened_out` is reindexed to the possession
index (missing -> `""`) before the substitution flag is computed.

**Where the screened frame goes.** The screen is evaluated on every row,
regardless of possession, because the offensive reference sleeve is always
invested (owner decision 3a):

- `DecisionData.universe_assets["offensive"]` carries the screened frame
  (same columns `next_asset_1..num_assets`), not a copy of the Signal frame.
- `final_assets` copies the screened frame on offensive-possession rows.
  Refactor `_build_final_assets` (`decisions.py:274`) to take the offensive
  frame as an argument instead of reading `signals.by_universe["offensive"]`.
- `universe_assets["defensive"]`, the defensive branch of `final_assets`, and
  `final_possession` are untouched.
- `_apply_empty_offensive_fallback` (`decisions.py:236`) is unchanged. By I3
  the screened and Signal frames are empty on exactly the same rows.
- Slot order matters to one consumer. The Offensive hypothetical sleeve
  curve is built from slot 1 only (`simulation.py:1068`). So at
  `num_assets > 1` a same-set reorder such as `Ax B` -> `B A` changes that
  curve even though the model's equal-weight holding and the override
  count do not change, and a screened defensive-possession row changes it
  too. This follows the existing slot-1 contract and is intended: slot 1
  is the highest-ranked eligible candidate.

**Audit in the `decisions` frame.** Its four columns are unchanged. A row is
a substitution when final possession is `"offensive"` AND `screened_out` is
non-empty. For those rows:

| column | value |
|---|---|
| `signal_reason` | `best_asset` |
| `final_reason` | `substitution` (`DecisionReason.SUBSTITUTION.value`) |
| `overridden` | `True` |
| `override_cause` | `period_loss_screen` |

Every other row is exactly as today (warmup NaN, pass-through, or the #199
`punt` fallback). A fallback row has an empty ranking, so it can never also
be a substitution. A row where every candidate failed and the original pick
is held is NOT an override; `failed_held` (D7) is what makes it visible.
Rows where possession is defensive are never flagged, even when the
always-invested sleeve was screened.

**Log line.** When at least one row is a substitution, log ONE aggregated
line at INFO on `tassall.decisions`:

```
Decision substitution: %d period(s) held a lower-ranked offensive asset
(period_loss_threshold=%d), %s to %s.
```

INFO, not WARNING, is a spec-time choice: this is configured, expected
behaviour, sweeps with the screen on would otherwise print a warning per run,
and the Orchestrator's existing INFO summary already reports the override
count (`orchestrator.py:851`). No per-row logging above DEBUG.

**Performance.** With the threshold unset there is zero added work. With it
set, the fail mask and the eligible-first ordering must be computed with
vectorized NumPy over the whole (rows x K) ranking (a stable sort of the
per-row fail class is sufficient), not a Python loop over K per row: sweeps
on 200-ticker universes run thousands of times. A per-row Python loop is
acceptable only for building the two name strings in D7.

### D7 - `DecisionData.offensive_screen`

`DecisionData` (`contracts.py:649`) gains one optional field:

`offensive_screen: pd.DataFrame | None = None` - `None` unless the threshold
is set. Index identical to `final_possession` (the screen's own frames are
reindexed to it; a possession row absent from the offensive frame has
`None` asset cells and `""` strings). Object dtype. Columns:

| column | content |
|---|---|
| `signal_asset_1..N` | the Signal layer's unscreened pick (ticker or `None`) |
| `screened_asset_1..N` | the screened pick (same values as `universe_assets["offensive"]`) |
| `screened_out` | space-joined tickers in rank order; `""` when none |
| `failed_held` | space-joined tickers in rank order; `""` when none |

The frame is filled on every row, including defensive-possession rows and
warmup rows (where the ranking is empty the asset cells are `None` and both
strings are `""`). It describes the offensive sleeve; the `decisions` frame
describes the model's holding. That is why the two are separate frames.

Space-joined ticker strings follow the existing joined-label convention
(#298). They are stored values produced by the Decision layer, not
Presentation formatting.

### D8 - Downstream consumers: no code change

Every downstream reader follows the Decision layer's output by column name,
so the screened pick flows through unchanged code. Verified at spec time:

- Allocation shifts `final_assets` and every `universe_assets` frame
  (`allocation.py:103-106`).
- Simulation builds the Offensive hypothetical sleeve from the shifted
  `next_asset_1` (`simulation.py:1068`). With the screen on this is the
  screened leg on every row, by design.
- Analytics reads the terminal stance and `final_assets`
  (`analytics.py:543-551`) and trades from the allocation's chosen assets.
- Presentation's Offensive Signals tab reads
  `decision_data.universe_assets["offensive"]` (`excel.py:1358`); its winner
  highlight follows the Asset Signal column. Possession Signals and the
  Model tab read `final_assets`.

One end-to-end test pins this on a screened substitution (see Tests).

Known and accepted until #336: on a screened model the Offensive Signals
winner highlight and the Trades tab can name a ticker that is not the top
score, with no explanation in the results workbook. The explanation is in the
debug dump and the INFO log line. Do not add workbook surfacing here.

### D9 - Surfaces in this change

- **Debug dump** (`_collect_debug_sheets`, `orchestrator.py:2063`):
  - `ind_offensive` gains the `TICKER|period_return` columns automatically
    (the existing flattening handles them).
  - New sheet `sig_offensive_ranking` when `signals.offensive_ranking` is
    not `None`.
  - New sheet `dec_offensive_screen` when `decisions.offensive_screen` is
    not `None`.
  - `signals.offensive_period_returns` is NOT dumped (it duplicates
    `ind_offensive`).
  - With the threshold unset the sheet set is exactly today's.
- **Parameters tab** (`excel.py`, the "Decision Parameters" section after
  "Num Defensive Assets"): one row `"Period Loss Threshold"` showing the
  integer, written only when the field is not `None`. No other results
  workbook change.
- **Log**: the D6 INFO line.

### D10 - Wording

- `DecisionReason.SUBSTITUTION` comment (`contracts.py:63`): no longer
  "asset DD threshold triggered, used 2nd asset". Reword to cover an
  eligibility screen substituting a lower-ranked asset.
- `PeriodDecision.override_cause` comment: add `"period_loss_screen"`.
- Docstrings of `IndicatorData`, `SignalData`, `DecisionData`, and the
  module docstring and "What is deferred" list in `decisions.py`.

### D11 - Market Data: the screen can require a clean calendar

Market Data decides whether a missing clean trading calendar is an error with
one predicate, `_has_calendar_dependent_lbp(model)` in
`src/tassall/market_data/market_data.py`: true when any effective LBP uses a
`D` or `W` unit. When it is false and no clean definer or safe benchmark
exists, calendar construction falls back to the full outer-joined index
instead of raising `TradingCalendarError`. The same predicate is the last
element of `_pricedata_key`, so batch cache hits preserve the raise-vs-fallback
choice.

A screened model on `D`, `B` or weekly trading counts canonical rows as
trading periods (D4), so it needs the clean calendar exactly as a configured
`D` / `W` lookback does, but an M-only LBP config hides that from the
predicate. Left alone, such a model would silently count foreign rows as
trading days or weeks.

Change: generalize the predicate (rename it to say what it means, for example
`_requires_clean_calendar`) so it is also true when
`model.period_loss_threshold is not None` and `model.trading_frequency` is
`D`, `B` or `W-MON`..`W-FRI`. It stays the single source for both the raise
and the `_pricedata_key` element. `ME` trading with the screen on adds no
requirement: a month's close is the ticker's last price in the month on
whichever rows the calendar holds, so the full-index fallback is harmless
there, as it is for monthly lookbacks today.

- The threshold VALUE is not part of the PriceData key: thresholds with the
  same calendar requirement and warmup share prices, which is what keeps a
  threshold sweep cheap.
- With the threshold unset the predicate, the key and the calendar are
  exactly as today.
- Reword the `TradingCalendarError` message so it also fits the screen (it
  names "daily- or weekly-unit LBP" today).

### D12 - Repeated offensive tickers are rejected on a screened model

The engine currently accepts the same ticker more than once in
`offensive_tickers`. Review #1 showed the D6 audit is wrong in that case:
with ranking `Ax Ax B` at `num_assets` 2 the screened holding is `B A`, half
the model has moved to B, but `screened_out` is empty because A is still
"held" by name; and with `Ax Ax B B` at `num_assets` 3 the name SET is
unchanged while the allocation moves from 2/3 A to 1/3 A, which breaks I4.

Decision: a screened model must have distinct offensive ticker names. This is
check 5 of `validate_period_loss_threshold` (D2), so it runs at hydration AND
on the final model of every override path, including a ticker-list override
(`--set offensive_tickers=...`) and programmatic `RunSpec` overrides.

- "Name" is the resolved `TickerConfig.ticker`, compared exactly as the
  Signal layer ranks it. Two tokens with the same ticker but different
  sources or backfill chains ARE a repeat (the ranking is keyed by ticker
  name, not source).
- A universe-file member that leaves and re-enters is one ticker with several
  membership windows, not a repeat.
- The same ticker in a different universe of the model (possession,
  defensive) is not a repeat and stays legal.
- Unscreened models are untouched: a repeated offensive name stays legal
  wherever the threshold is unset, and D5's unscreened path is today's code.

With this guard, D5, D6 and D7 are specified for distinct offensive names and
the implementation may assume them: no occurrence tracking, no per-ticker
slot counts.

Relationship to #337: the owner has decided that a ticker repeated within any
universe of ANY model is to be a load-time error. That broader change is
tracked separately as #337 and is NOT a prerequisite for this one (draft v2
made it one; review #2 showed merge order is not an adequate guard while
#337's override and identity questions are open). When #337 lands it
subsumes this check and may remove it. Both catalogs were hydrated at spec
time (82 sections here, 185 in the research workspace) and none repeats a
ticker in any universe.

### Decision log

Architectural change: append a new entry to a NEW shard
`docs/decisions/2026-12.md` (mirror the header shape of
`docs/decisions/2026-09.md`), dated the day the change lands, and add its
line at the bottom of the `docs/DECISIONS.md` index. The entry records: the
first discretionary Decision override; the data path (Indicator computes,
Signal carries, Decision acts) and why Decision does not read `IndicatorData`;
the screened reference sleeve; no depth cap and signal-time information only;
integer-only threshold; fail-fast on non-TAA models. It narratively
supersedes the "[2026-03] Decision Layer - Pass-Through" entry's deferral for
this one slice only. Never edit the old entry.

## Implementation

Suggested commit sequence (one commit is acceptable if cleaner):

1. Contracts + Model Store + Orchestrator seam: the field, the constant,
   INI parsing, `validate_period_loss_threshold`, the screened warmup,
   both call sites, tests.
2. Market Data: the generalized clean-calendar predicate (D11), tests.
3. Indicator: the new `period_return.py` module and the `period_return`
   column, tests.
4. Signal: ranking and returns frames, tests.
5. Decision: the screen, `offensive_screen`, audit values, log line, tests.
6. Surfaces: dump sheets, Parameters row, tests.
7. Docs and decision-log entry.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. Anonymous minimal models stay
local to their test file. Use `np.allclose` for float comparisons.

**Model Store / Orchestrator (`tests/model_store/`, `tests/test_orchestrator.py`)**

- Absent key and blank value both hydrate to `None`; `10` hydrates to `10`.
- Inheritance: a nonblank value in the file's `[DEFAULT]` is inherited by a
  TAA section; an explicit blank value in a section switches the inherited
  value off (`None`).
- `7.5` -> integer `ModelError`. `0`, `-5`, `100` -> range `ModelError`.
- Set on an ASSET model and on a PORTFOLIO model -> the "applies only to TAA
  strategies" `ModelError`, at load.
- Bypass pin (review #3): a programmatic override on a PORTFOLIO model that
  supplies a `taa_config` AND a threshold together still raises that
  `ModelError`.
- Set on a TAA model with an unsupported `trading_frequency` -> the cadence
  `ModelError`.
- Repeated offensive names (D12): a screened model listing a ticker twice
  fails at load; the same list with the threshold unset loads; two tokens
  with the same ticker and different sources count as a repeat; the same
  ticker in the offensive and defensive universes is accepted (use inline
  ticker lists for this case: the existing universe-file role-disjointness
  rule still forbids it for universe-file symbols); a re-entering
  universe-file member is accepted.
- The same failures through the override seam: `--set` of the threshold on
  a model that loads clean, AND a ticker-list override that creates a
  repeat on a model that loaded screened and clean (both via the CLI path
  and via a programmatic override).
- Programmatic flat overrides (bypassing CLI coercion): `7.5`, `"10"` and
  `True` each raise the whole-number `ModelError`, and the type check fires
  before the range check.
- Warmup, growing: a monthly-trading model whose only lookback is `20 D`
  hydrates with `warmup_days == 62` when the threshold is set and with
  today's value when unset. A model with a `12 M` lookback is unchanged by
  the threshold. `--set period_loss_threshold=10` on the short-lookback
  model yields 62. A daily-trading model with a `1 D` lookback yields 7.
  The LBP-override path plus the threshold ends at
  `max(lbp warmup, floor)`.
- Warmup, the three override cases of D3, each asserted equal to a direct
  load of the final configuration where the final screen is set or was
  cleared: (a) screened `ME` model with a `1 D` lookback (62), override
  only `trading_frequency` to `D` -> 7; (b) clear the threshold with a
  programmatic `None` override -> the LBP derivation on the final config;
  (c) a direct programmatic `taa_config` replacement (12 M -> 1 D) on a
  screened model -> derived from the final config, while the same
  replacement on an unscreened model keeps the stored warmup as today.
- `test_taa_scalar_only_preserves_warmup` passes UNCHANGED (unscreened to
  unscreened keeps the hand-built 37).
- Every shipped TAA model's `warmup_days` is unchanged by this branch.
- The stored floor is asserted directly on `model.warmup_days`,
  independently of the fetch window (Market Data already fetches at least
  one month of pre-start history, `market_data.py:253`, so a fetch-based
  check would not exercise the `D` / `B` / weekly floors).
- First usable decision, monthly: on a dated fixture with monthly trading
  and a short daily lookback, the one-period return at the last warmup row
  (the row that drives the first live period) is non-NaN when the screen
  is on.
- Holiday start, `D` and `B` trading (review #3): start Tuesday 2024-05-28
  after the Monday holiday. Assert that Friday 05-24 has a usable return
  (from Thursday), that the Monday 05-27 score-grid label has a NaN return
  after alignment (it is not a period), and that Tuesday's return is
  measured from Friday's close. Do NOT assert that Friday's decision drives
  Tuesday: under today's Allocation contract Tuesday's input is the Monday
  row, and this spec does not change that.
- A `MODEL|` constituent section that sets the threshold loads through
  `load_section` and carries the field.

**Market Data (`tests/market_data/`)**

- One model with M-only lookbacks on `D` (and one on weekly) trading, equal
  warmup, no clean calendar definer and no safe benchmark: unscreened it
  falls back to the full index as today; screened it raises
  `TradingCalendarError`.
- Batch cache: the unscreened and screened variants of that model do NOT
  share a PriceData cache entry (running unscreened first, then screened,
  still raises).
- Threshold reuse, on a separate model that fetches successfully: two
  thresholds on the same model share one PriceData entry.
- `ME` trading with the screen on: the calendar element of the key is
  unchanged. The FULL key differs from the unscreened key exactly when the
  screened warmup (D3) is larger, because `warmup_days` is already a key
  component; assert both a model where it grows and one where it does not.
- Threshold unset: `_pricedata_key` is identical to today's for a
  representative model of each strategy.

**CLI (`tests/presentation/`)**

- `--set period_loss_threshold=10` coerces to `int`.
- `--sweep 'period_loss_threshold={5,10,15}'` parses and projects three
  scalar variants (the #244 path); `--set period_loss_threshold=7.5` fails
  with the int-parse error.

**Period return (`tests/indicators/test_period_return.py`, new)**

Direct unit tests of `compute_period_return`. Every expected value is
computed independently from the fixture prices, never by calling LBP code.

- Clean monthly, weekly (`W-FRI`) and daily fixtures with hand-computed
  returns.
- Daily trading: Monday's return is Monday close over Friday close (the
  weekend is not a period), and the day after a mid-week holiday uses the
  last trading day before it.
- Review #2 fixture A, monthly-native mixed dates: ticker A reports on the
  15th and ticker B at month-end (two joined rows per month). A is 100 in
  January and 80 in February. A's February return is -20%, not 0%.
- Review #2 fixture B, monthly observations among daily rows: a ticker
  observed at true month-ends 2024-01-31, 02-29, 03-31 (a Sunday) and
  04-30 at 100, 110, 88 and 95, with daily reference rows and all four
  dates canonical. Returns: February +10%, March -20%, April 95/88 - 1.
- Review #2 fixture C, a calendar-empty bucket: canonical rows on
  2024-01-05, 01-12, 01-22 and 01-26 with closes 100, 80, 95 and 100,
  weekly `W-FRI`. The week ending 01-12 returns -20%. The week ending
  01-19 has no canonical row, so it is not a period and has no label. The
  week ending 01-26 returns 100/80 - 1 = +25% (the change since the
  previous period's close). It must never return -20%.
- Raw NaN closes (the function's own contract, as in leading history): on a
  frame where a ticker has no price in a period, that period's return is
  NaN AND the next period's return is NaN. Weekly and monthly variants.
- Leading history: a ticker's first priced period has a NaN return.
- An incomplete terminal week and an incomplete terminal month give a
  period-to-date return.
- Review #3 `B` fixture: canonical closes Thursday 2024-06-27 = 100 and
  Friday 06-28 = 100 give Friday 0%. Appending canonical rows Sunday
  06-30 = 75 and Monday 07-01 = 75 leaves Friday at 0% and gives Monday
  -25%.
- Causality property, parametrized over every supported cadence (`ME`, `D`,
  `B` and all five weekly anchors `W-MON`, `W-TUE`, `W-WED`, `W-THU`,
  `W-FRI`), on a fixture whose calendar includes weekend rows: for a series of
  cut dates, the returns computed on the data truncated at the cut equal
  the full-data returns on every completed label before the cut.

**Indicator (`tests/indicators/test_indicators.py`)**

- Threshold unset: the offensive frame has only `lbp_score` columns (I1).
- Threshold set: `(ticker, "period_return")` exists for every offensive
  ticker, shares the `lbp_score` frame's index, and the possession and
  defensive frames are unchanged.
- Equivalence, on a CLEAN business-day fixture only (the two definitions
  coincide there and are not required to elsewhere): with an offensive LBP
  of `1 M`, weight 100, PERF, monthly trading, `period_return` equals
  `lbp_score` for every cell (`np.allclose`, `equal_nan=True`).
- Index authority (review #1), on a fixture whose canonical calendar ends
  Friday 2024-06-28 and whose outer-joined price index also has 06-29 and
  07-01: (a) `W-FRI`, `D` and `B` trading with M-only scores, where the
  score frame keeps an extra terminal date -> that row's `period_return`
  is NaN; (b) `ME` trading with D-unit scores -> the assembled frame has no
  2024-07-31 label. In both, the offensive frame's index equals the
  screen-off index.
- `B` look-ahead through the Indicator layer: with a score fixture whose
  leader is stable, the Friday `period_return` is identical before and
  after appending weekend rows to the price frame and calendar.
- Recovered ticker with Market Data-shaped inputs (review #3): prices
  forward-filled to 100, 100, 80 over three periods and availability False
  in the middle period. Through the Indicator layer the middle
  `period_return` is NaN (masked) and the final one is -20%. Carried through
  Signal and Decision at threshold 10, the recovered ticker is screened out
  in the final period. So that this shows an actual substitution, give the
  recovered ticker the leading LBP score in that period and include a
  second candidate whose return passes: the row must be a `substitution`
  holding the replacement, with the recovered ticker in `screened_out`.
  This pins the owner decision that carried prices count.
- A new universe-file member whose prior-period price was observed outside
  its membership window gets a real (non-NaN) return in its first member
  period.
- `TestIndicatorSelection` passes unchanged (LBP plus an unknown indicator
  raises; an unknown-only list yields empty frames).
- Availability: an unavailable (date, ticker) cell is NaN in `period_return`
  exactly where it is NaN in `lbp_score`'s mask.

**Signal (`tests/signals/test_signals.py`)**

- Threshold unset: `offensive_ranking` and `offensive_period_returns` are
  `None`; `by_universe` frames identical to today.
- Screen on vs off with IDENTICAL input `PriceData`, on the outer-row
  fixture above and on a clean one: all three `by_universe` frames are
  identical (values, index, columns).
- Threshold set: `by_universe["offensive"]` is identical to the unset run;
  `offensive_ranking` lists every non-NaN-score ticker best-first for PERF
  and for RANK, excludes NaN-score tickers, and has K columns.
- `num_assets` greater than K still yields correct `next_asset_*` padding.
- A live-period all-NaN offensive row logs its gap warning exactly once.
- Missing `period_return` level with the threshold set -> `ValueError`.

**Decision (`tests/decisions/test_decisions.py`)**

- Every row of the D6 worked-examples table, as direct unit tests of the
  screen on synthetic `SignalData`.
- Boundary through real prices (review #1), run through Indicator AND
  Decision, not injected literals: prices 100 -> 90 at threshold 10 FAILS
  (pandas yields -0.09999999999999998); prices 100 -> 90.01 PASSES.
- Three distinct "no failure" cases, each its own test: a genuinely NaN
  return for a ranked candidate passes; a candidate missing from the
  returns frame passes; a `None` padding slot in the ranking is never
  treated as a candidate.
- Mixed LBP units across universes (possession and offensive frames with
  different terminal labels): `offensive_screen` is indexed like
  `final_possession`, and a possession row absent from the offensive frame
  has `None` asset cells and blank strings.
- I1 through I4 as explicit tests.
- Defensive-possession row with a failing offensive leader:
  `universe_assets["offensive"]` and `offensive_screen` show the screened
  pick and `screened_out`, `final_assets` shows the defensive pick, and the
  `decisions` row is an ordinary pass-through (not overridden).
- Substitution row audit values exactly as the D6 table; the all-failed row
  is `best_asset` / `overridden=False` with `failed_held` set.
- Membership model: an offensive row with an empty ranking still takes the
  #199 `punt` fallback with the screen on, and is not a substitution.
- Log: exactly one INFO line when substitutions exist, none when there are
  none.
- Threshold unset: `offensive_screen is None` and the three existing outputs
  equal today's (regression pin).

**Contracts (`tests/test_contracts.py`)**

- New optional fields default to `None`; buy-and-hold stubs construct
  unchanged.

**Dump / Presentation**

- `_collect_debug_sheets`: the two new sheets appear only when the frames
  are present. Pin the COMPLETE unscreened sheet-name list (existing tests
  check only selected sheets) so an accidental extra sheet fails.
- Parameters tab: the row is present with the integer value when set and
  absent when unset.

**End to end (`tests/test_integration.py`)**

- One screened substitution on a small synthetic model, followed through
  the pipeline: the Allocation weights for the following period hold the
  replacement; the terminal selection Analytics reports is the replacement
  and its `SignalScoreRow.is_selected` is true (the workbook highlight's
  input) while the screened-out leader's is false; and the Offensive
  hypothetical sleeve return for that period is the replacement's return.
- At `num_assets` 2, a same-set reorder (`Ax B` -> `B A`): model weights and
  the override count are unchanged while the Offensive hypothetical sleeve
  follows slot 1 (B).
- A screened defensive-possession row: the model holds the defensive pick
  and the Offensive hypothetical sleeve follows the screened pick.

**Acceptance (the implementer's verification bar)**

1. Full suite green and the CI gate set clean.
2. Parity: a shipped TAA model (TDM) run with `--excel-dump --excel-results`
   on this branch is identical, on every sheet of both workbooks, in cell
   values AND formulas, to the same run from `main` on the same cache with
   the same explicit closed `end_date` (identical data and as-of dates; run
   IDs differ and affect only filenames). The debug workbook's sheet list is
   identical too.
3. Real CLI run with the screen on:
   `tassall TDM --set period_loss_threshold=5 --excel-dump --excel-results --info`.
   Confirm `ind_offensive` carries `period_return` columns, the two new
   sheets exist, the Parameters row shows 5, and hand-check at least one row
   of `dec_offensive_screen` with a non-blank `screened_out` against
   `ind_offensive`, using the D6 comparator (the screened-out ticker's
   return is `<= -0.05 + 1e-9`, the replacement's is not). TDM's offensive universe is two tickers (SPY, VEU),
   so such rows are infrequent; if there is none at 5, lower the threshold
   for this check and say so in the report.
4. Real CLI sweep:
   `tassall TDM --sweep 'period_loss_threshold={5,10,15}' --excel-summary`
   produces three variants.
5. Failure messages from the CLI: `--set period_loss_threshold=10` on a
   shipped PORTFOLIO model (for example `PV-Growth`),
   `--set period_loss_threshold=7.5` on TDM, and
   `--set period_loss_threshold=10 --set 'offensive_tickers=SPY SPY'` on
   TDM.

External acceptance, run by the maintainer after merge and not part of the
implementer's bar: the research workspace reproduces its replay at threshold
10 (36 swaps through 2025).

## Constraints

- All dataclass and contract changes live in `src/tassall/contracts.py`.
- Layer boundaries: the Decision layer reads only `SignalData` and `Model`.
  It must not import or read `IndicatorData`, `PriceData` or the Indicator
  package.
- No `shift` in the Decision layer; all new frames are unshifted
  end-of-period values. Allocation remains the only shift.
- The one-period return reads the signal frame only, never the execution
  tail.
- `src/tassall/indicators/lbp.py` is not changed. `compute_lbp`,
  `_compute_period_perf` and the frequency matrix keep their exact
  behaviour, including the legacy cases review #2 identified. The hard
  rules on daily, monthly and weekly LBP calendar counting are untouched.
- The one-period return counts `trading_calendar` rows, never the raw
  outer-joined index.
- Presentation does zero computation: the Parameters row prints a field.
- Registry keys untouched. No other deferred override is implemented.
- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10. The
  screen should be built from small helpers (fail mask, ordering, name
  strings, audit merge); `DecisionLayer.compute`, `_parse_core` and
  `_collect_debug_sheets` have little headroom.
- `mypy src/` strict, `ruff format`, `ruff check` clean.
- Plain hyphens only in new prose, comments and log strings (no em-dashes).
- `snake_case` functions, `UPPER_CASE` constants.

## Docs

Update in the same change:

- `docs/layers/decisions.md` - status line, responsibility, the new pipeline
  steps, contracts, a "Period-loss screen (#335)" layer decision, and the
  Deferred list (this slice removed; `SUBSTITUTION` no longer described as
  drawdown-only; the asset drawdown threshold stays deferred).
- `docs/layers/signals.md` - the two new `SignalData` frames and the
  single-ranking-pass rule.
- `docs/layers/indicators.md` - the `period_return` column, its definition
  (period, causal period close, prices as delivered so a carried-forward
  price counts), why it does not reuse the LBP period-performance code, and
  that it is not a `model.indicators` entry.
- `docs/layers/model-store.md` - the field, `validate_period_loss_threshold`
  at both seams (including distinct offensive names), the screened warmup
  and its three override cases.
- `docs/layers/market-data.md` - the generalized clean-calendar requirement
  and its place in the PriceData cache key (D11).
- `docs/layers/presentation.md` - the Parameters row; note that workbook
  surfacing of substitutions is #336.
- `docs/ARCHITECTURE.md` - contracts summary and the "Deferred / Future"
  Decision bullet.
- `docs/MODEL-CONFIG.md` - a field-reference row for
  `period_loss_threshold` (whole percent, unset = off, TAA only, supported
  cadences, not valid in a scope shared with ASSET / PORTFOLIO sections).
- `docs/USAGE.md` - a `--set` and a `--sweep` example, and the two new debug
  sheets.
- `docs/AGENTS.md` - the Decision row in Build Status.
- `CLAUDE.md` - the "Deferred features stay deferred" bullet: record that
  the one-period-loss screen landed via #335 and everything else stays
  deferred.
- `docs/decisions/2026-12.md` (new shard) plus the `docs/DECISIONS.md` index
  line.

## Files

- `src/tassall/contracts.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/orchestrator.py`
- `src/tassall/market_data/market_data.py`
- `src/tassall/indicators/period_return.py` (new)
- `src/tassall/indicators/indicators.py`
- `src/tassall/signals/signals.py`
- `src/tassall/decisions/decisions.py`
- `src/tassall/presentation/excel.py`
- `tests/model_store/`, `tests/test_orchestrator.py`, `tests/presentation/`,
  `tests/market_data/`, `tests/indicators/test_indicators.py`,
  `tests/indicators/test_period_return.py` (new),
  `tests/signals/test_signals.py`,
  `tests/decisions/test_decisions.py`, `tests/test_contracts.py`,
  `tests/test_integration.py`
- The docs listed above.

Not expected to change: `src/tassall/indicators/lbp.py`,
`src/tassall/allocation/`, `src/tassall/simulation/`,
`src/tassall/analytics/`, `src/tassall/presentation/cli.py`, any
`configs/*.ini`.

## Deferred

- Results-workbook surfacing of substitutions - #336, gated on the research
  verdict.
- Fractional thresholds; a sweep grammar for non-integer fields.
- A depth cap on the ranking walk; a configurable loss lookback.
- Every other Decision override (Gate 2, drawdown thresholds, TIMEOUT,
  AUDIBLE / TURNOVER, decision flags, DecisionProfile).
- Screening the defensive universe.
- Rejecting repeated tickers on unscreened models and in other universes -
  #337 (independent of this change; it will subsume D12's check).

## Post-implementation amendments

Changes made after GO v5, from the maintainer's `/code-review` of the branch
(2026-12-01). Where this section differs from the text above, it governs.

- **D3 floors widened to three periods: `ME` 93, weekly 24, `D` / `B` 10
  calendar days** (was 62 / 16 / 7). The decision that drives the first live
  period needs the closes of the two periods before it. When `start_date` is
  itself a period end, the earlier close lies more than two periods back and
  the two-period floor missed it, leaving the first live decision unscreened
  (reproduced: daily lookback, `ME` trading, `start_date` 2024-05-31, the
  2024-04-30 return was NaN). Pinned by a period-end-start case in
  `test_monthly_floor_supplies_return_for_first_live_allocation`.
- The per-run INFO line for offensive indicators counts the `lbp_score`
  columns only, so a screened model no longer reports doubled columns.
- The unscreened baseline of a screened section needs its own section:
  `--set` cannot clear a configured threshold (documented in
  `docs/MODEL-CONFIG.md`; a CLI way to clear it is not part of this change).
- **D4 step 3 changed (owner decision): a score-grid label with no trading
  period of its own repeats the last real period's return** instead of
  being NaN. On such a label (a holiday or weekend label, or a terminal
  label created by a foreign price row) the scores are already a repeat of
  the last real period, so a NaN return passed every candidate and let a
  leader that had just been screened out be picked again, including on a
  terminal "current signal" row. A label that IS a real trading period
  keeps its own return, NaN included. Availability is applied after the
  alignment. The return frame's own labels and values (D4's definition)
  are unchanged. This supersedes the "A score-frame label the return frame
  lacks is NaN" sentence in D4 and the two test bullets that pinned NaN on
  the holiday label and the extra terminal label.
