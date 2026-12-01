# One-period-loss eligibility screen with substitution down the ranking (#335)

**Type:** feat - opt-in Decision-layer override: an offensive candidate that
lost `period_loss_threshold` percent or more over the trading period just
ended is ineligible; the model holds the highest-ranked eligible candidate(s)
**Files:** `src/tassall/contracts.py`, `src/tassall/model_store/model_store.py`,
`src/tassall/orchestrator.py`, `src/tassall/indicators/indicators.py`,
`src/tassall/signals/signals.py`, `src/tassall/decisions/decisions.py`,
`src/tassall/presentation/excel.py`, tests, docs (see Docs)
**Branch:** feat/period-loss-screen  (this PR closes #335)
**Status:** draft v1 (pre-Codex-review)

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
  validation at load and after overrides, and a warmup floor (D1-D3).
- A one-period return per offensive ticker in the Indicator layer (D4).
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

### D2 - Validation: one function, both seams

Add a module-level function in `model_store.py`:

```python
def finalize_period_loss_threshold(model: Model) -> Model:
    """Validate period_loss_threshold and apply its warmup floor."""
```

Behaviour:

- `model.period_loss_threshold is None`: return `model` unchanged.
- Value outside `1..99`: `ModelError`
  `"Model '<name>': period_loss_threshold must be a whole number from 1 to 99 (got <v>)"`.
- `model.taa_config is None` (ASSET, PORTFOLIO): `ModelError`
  `"Model '<name>': period_loss_threshold applies only to TAA strategies; set it on the constituent sections"`.
  This is deliberate fail-fast. A PORTFOLIO of `MODEL|` sleeves that carried
  the parameter would otherwise run unscreened and read as "the screen made
  no difference".
- `model.trading_frequency` not one of `ME`, `W-MON`..`W-FRI`, `D`, `B`:
  `ModelError`
  `"Model '<name>': period_loss_threshold supports trading_frequency ME, W-MON..W-FRI, D or B (got <f>)"`.
  "One trading period" has no defined lookback on any other cadence.
- Otherwise return the model with the D3 warmup floor applied.

Call sites (both required):

1. `_finish_hydration` (`model_store.py`), next to
   `validate_universe_role_disjointness(model)`. `_finish_hydration` must
   return the finalized model. This covers `load()`, `load_section()` (and so
   `MODEL|` constituents) and universe-file models.
2. `_validate_model_overrides` (`orchestrator.py:1399`), so `--set`, `--sweep`
   and batch workers are covered after every override. It must return the
   finalized model.

Accepted consequence (owner decision): the parameter cannot sit in a
file-level `[DEFAULT]` or in `defaults.ini` when that scope also contains an
ASSET or PORTFOLIO section, because the section inherits it and fails. The
loader cannot tell an inherited value from one written in the section.

### D3 - Warmup floor

`_derive_warmup_days` (`model_store.py:1281`) derives warmup from LBP
lookbacks only. The one-period return needs one trading period of history
before the first decision. A model whose longest lookback is shorter than its
own trading period (for example monthly trading with nothing longer than a
20-day lookback) would have no one-period return at its first decision, and a
missing return passes (D6), so the screen would be silently off there.

When the threshold is set, `finalize_period_loss_threshold` returns the model
with

```python
warmup_days = max(model.warmup_days, <one-period span>)
```

where the one-period span reuses the existing per-term conversions from
`_derive_warmup_days` with length 1: `ME` -> `(1 + 1) * 31 = 62`,
weekly -> `(1 + 1) * 8 = 16`, `D` / `B` -> `(1 + 1) * 2 = 4`. Factor the
per-term conversion into a small shared helper so the two callers cannot
drift.

- `max` is idempotent, so applying it at load and again after overrides is
  safe, including on the LBP-override path where the orchestrator recomputes
  `warmup_days` from the new LBP config (`orchestrator.py:1791`) before
  `_validate_model_overrides` runs.
- With the threshold unset, `warmup_days` is exactly as today.
- `warmup_days` stays non-overridable by the user; this is the engine
  deriving it, as it already does.

### D4 - Indicator layer: the one-period return

The one-period return is a single one-period lookback computed through the
existing LBP machinery, so it inherits every calendar rule (#203, #222, #223,
#232) with no new arithmetic.

In `IndicatorLayer.compute` (`indicators.py:88`), for
`Universe.OFFENSIVE` only, and only when
`model.period_loss_threshold is not None`:

1. Map the trading frequency to a lookback unit: `ME` -> `"M"`,
   `W-MON`..`W-FRI` -> `"W"`, `D` / `B` -> `"D"`. (D2 guarantees no other
   value reaches here; raise `ValueError` as a backstop.)
2. Call `compute_lbp` (`lbp.py:154`) with the same `prices.prices`,
   `source_frequency`, `trading_frequency` and `trading_calendar` arguments
   used for the offensive `lbp_score`, and a synthetic
   `LbpConfig(lengths=[1], units=[<unit>], weights=[100], weighting="PERF")`.
   In PERF mode a single 100%-weight term returns the raw `pct_change` of
   that term, which is the one-period total return, already resampled to the
   trading frequency and restricted to the offensive tickers.
3. Apply `_apply_availability` (`indicators.py:186`) with the same arguments
   used for `lbp_score` (including `canonical_projection` for membership
   models), so an unavailable (date, ticker) cell is NaN.
4. Publish it in the offensive universe frame as a second indicator column
   per ticker: `(ticker, PERIOD_RETURN_COL)` next to `(ticker, "lbp_score")`.

Notes:

- `_build_multiindex_df` (`indicators.py:237`) pairs frames with names
  derived from `model.indicators` and enforces an equal count. Change it to
  take explicitly named frames. `model.indicators` is NOT extended:
  `period_return` is not a user-selectable indicator and `indicators: LBP`
  stays the only config value.
- Only `prices.prices` (the signal frame, bounded by `end_date`) is read. The
  `next_close` execution tail must never feed this.
- The result has the same index as the offensive `lbp_score` frame. A test
  pins this.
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
  `<= limit`. A NaN or missing return is NOT a failure (the candidate
  passes).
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
is set. Index identical to `final_possession`. Object dtype. Columns:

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
   INI parsing, `finalize_period_loss_threshold`, the warmup floor, both
   call sites, tests.
2. Indicator: the `period_return` column, tests.
3. Signal: ranking and returns frames, tests.
4. Decision: the screen, `offensive_screen`, audit values, log line, tests.
5. Surfaces: dump sheets, Parameters row, tests.
6. Docs and decision-log entry.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. Anonymous minimal models stay
local to their test file. Use `np.allclose` for float comparisons.

**Model Store / Orchestrator (`tests/model_store/`, `tests/test_orchestrator.py`)**

- Absent key and blank value both hydrate to `None`; `10` hydrates to `10`.
- `7.5` -> integer `ModelError`. `0`, `-5`, `100` -> range `ModelError`.
- Set on an ASSET model and on a PORTFOLIO model -> the "applies only to TAA
  strategies" `ModelError`, at load.
- Set on a TAA model with an unsupported `trading_frequency` -> the cadence
  `ModelError`.
- The same three failures through the override seam (`--set` on a model that
  loads clean).
- Warmup floor: a monthly-trading model whose only lookback is `20 D`
  hydrates with `warmup_days == 62` when the threshold is set and with
  today's value when unset. A model with a `12 M` lookback is unchanged by
  the threshold. `--set period_loss_threshold=10` on the short-lookback model
  yields the floored value. The LBP-override path plus the threshold still
  ends at `max(lbp warmup, floor)`.
- A `MODEL|` constituent section that sets the threshold loads through
  `load_section` and carries the field.

**CLI (`tests/presentation/`)**

- `--set period_loss_threshold=10` coerces to `int`.
- `--sweep 'period_loss_threshold={5,10,15}'` parses and projects three
  scalar variants (the #244 path); `--set period_loss_threshold=7.5` fails
  with the int-parse error.

**Indicator (`tests/indicators/test_indicators.py`)**

- Threshold unset: the offensive frame has only `lbp_score` columns (I1).
- Threshold set: `(ticker, "period_return")` exists for every offensive
  ticker, shares the `lbp_score` frame's index, and the possession and
  defensive frames are unchanged.
- Equivalence: on a model whose offensive LBP is `1 M`, weight 100, PERF,
  monthly trading, `period_return` equals `lbp_score` for every cell
  (`np.allclose`, `equal_nan=True`).
- Hand-computed values on a small synthetic price frame for monthly, weekly
  (`W-FRI`) and daily trading.
- Availability: an unavailable (date, ticker) cell is NaN in `period_return`
  exactly where it is NaN in `lbp_score`'s mask.

**Signal (`tests/signals/test_signals.py`)**

- Threshold unset: `offensive_ranking` and `offensive_period_returns` are
  `None`; `by_universe` frames identical to today.
- Threshold set: `by_universe["offensive"]` is identical to the unset run;
  `offensive_ranking` lists every non-NaN-score ticker best-first for PERF
  and for RANK, excludes NaN-score tickers, and has K columns.
- `num_assets` greater than K still yields correct `next_asset_*` padding.
- A live-period all-NaN offensive row logs its gap warning exactly once.
- Missing `period_return` level with the threshold set -> `ValueError`.

**Decision (`tests/decisions/test_decisions.py`)**

- Every row of the D6 worked-examples table, as direct unit tests of the
  screen on synthetic `SignalData`.
- Boundary: a return exactly equal to `-T/100` fails; one just above passes.
- NaN one-period return passes.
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
  are present; the sheet set is unchanged otherwise.
- Parameters tab: the row is present with the integer value when set and
  absent when unset.

**Acceptance (the implementer's verification bar)**

1. Full suite green and the CI gate set clean.
2. Parity: a shipped TAA model (TDM) run with `--excel-dump --excel-results`
   on this branch is cell-identical, on every sheet of both workbooks, to the
   same run from `main` on the same cache.
3. Real CLI run with the screen on:
   `tassall TDM --set period_loss_threshold=5 --excel-dump --excel-results --info`.
   Confirm `ind_offensive` carries `period_return` columns, the two new
   sheets exist, the Parameters row shows 5, and hand-check at least one row
   of `dec_offensive_screen` with a non-blank `screened_out` against
   `ind_offensive` (the screened-out ticker's return is `<= -0.05`, the
   replacement's is not). TDM's offensive universe is two tickers (SPY, VEU),
   so such rows are infrequent; if there is none at 5, lower the threshold
   for this check and say so in the report.
4. Real CLI sweep:
   `tassall TDM --sweep 'period_loss_threshold={5,10,15}' --excel-summary`
   produces three variants.
5. Failure messages from the CLI: `--set period_loss_threshold=10` on a
   shipped PORTFOLIO model (for example `PV-Growth`), and
   `--set period_loss_threshold=7.5` on TDM.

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
- `docs/layers/indicators.md` - the `period_return` column, its unit
  mapping, and that it is not a `model.indicators` entry.
- `docs/layers/model-store.md` - the field, `finalize_period_loss_threshold`
  at both seams, the warmup floor.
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
- `src/tassall/indicators/indicators.py`
- `src/tassall/signals/signals.py`
- `src/tassall/decisions/decisions.py`
- `src/tassall/presentation/excel.py`
- `tests/model_store/`, `tests/test_orchestrator.py`, `tests/presentation/`,
  `tests/indicators/test_indicators.py`, `tests/signals/test_signals.py`,
  `tests/decisions/test_decisions.py`, `tests/test_contracts.py`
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
