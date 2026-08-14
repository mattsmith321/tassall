# Leading data-gap check must account for warm-up shortfalls (#178)

**Type:** fix - the leading-gap guard under-fires; it misses assets that have data at `start_date` but not enough history to warm up their indicator.
**Files:** `src/tassall/market_data/market_data.py`, `src/tassall/contracts.py`, `src/tassall/orchestrator.py`, `tests/market_data/test_coverage.py`, `tests/test_orchestrator.py`, `docs/layers/market-data.md`, `docs/DECISIONS.md`
**Branch:** fix/leading-gap-warmup-shortfall  (this PR closes #178)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

The leading data-coverage guard exists to notify the user of any coverage gap on
a model-universe ticker. Today it fires only when an asset's data starts strictly
*after* `start_date`. It misses the case where an asset has data at `start_date`
but not enough history *before* it to warm up its indicator, so the asset
silently cannot be selected until its lookback fills.

Concrete example (TDM, VEU data begins 1970-01-30, 12-month LBP):

- `start_date=1969-01-01` -> today warns `... VEU data starts 1970-01-30 ... (12 month(s) late)`. Fires, but the number understates the gap.
- `start_date=1970-01-01` -> today emits **no warning**, even though VEU has no
  valid 12-month score until 1971 and cannot be selected for ~12 months.

This is an alerting fix only. Simulation already handles the degraded universe
correctly (the asset is simply not selectable until its score is valid). The
defect is the silent gap, which contradicts the guard's stated purpose.

The fix moves the leading-gap threshold from `start_date` to the
warm-up-extended window start (`start_date - warmup_periods` bars), unifies the
two situations into one warning, and carries a frequency-correct severity count
on the `CoverageGap`.

## Scope

In scope:

- Leading-gap detection extended to account for the warm-up window.
- A single unified leading warning for both "data starts after `start_date`" and
  "data present at `start_date` but short on warm-up".
- A severity count (`periods_short`) in trading-frequency periods, computed in
  the market_data layer and carried on `CoverageGap`.
- A shortened, frequency-neutral orchestrator warning message.

Out of scope:

- Any change to simulation or allocation results (this is transparency only).
- Trailing-gap behavior. There is no warm-up analog on the trailing edge; the
  trailing branch keeps its existing (ME-only) month arithmetic. See Deferred.
- The "no valid rows in window" both-edges branch (delisted/warmup-only tickers)
  keeps its current behavior unchanged.

## Design

### The threshold and why it is `warmup_periods`, not `warmup_periods + 1`

The momentum indicator is `pct_change(L)` at trading frequency, where
`L = warmup_periods = max(lbp_lengths)`. At `start_date` (bar `t`) the score
reads `price[t]` and `price[t - L bars]`. So an asset is fully warmed up at
`start_date` iff its data reaches back to **exactly** `start_date - L bars`.

Threshold (freq-aware, computed at the same granularity as the existing
`_before_window_start` comparison):

```
threshold = start_date shifted back warmup_periods bars
  ME  -> start_date - relativedelta(months=warmup_periods)   # compare (year, month)
  W-* -> start_date - timedelta(weeks=warmup_periods)        # compare ISO (year, week)
  D/B -> start_date - timedelta(days=warmup_periods)         # compare exact date
```

Leading gap exists iff the asset's first available data date is **after** the
threshold (same freq-aware "after" test the code already uses).

Boundary behavior (ME, `warmup=12`, `start_date=1970-01` -> threshold month `1969-01`):

| asset's first data | vs threshold 1969-01 | result |
|---|---|---|
| 1968-12 or earlier (fully covered, clipped to frame floor) | before | no gap |
| 1969-01 (exactly `L` back) | equal | no gap - has the `t-12` point |
| 1969-02 (one bar short) | after | gap, `periods_short = 1` |
| 1970-01 (VEU) | after | gap, `periods_short = 12` |

The fetch window already reaches `start_date - (warmup_periods + 1)` bars
(`_warmup_start()`, `market_data.py:284`). That `+1` is a fetch cushion only: it
puts a fully-covered asset's clipped first row one bar *before* the threshold, so
it reads as no-gap. The **threshold** uses `warmup_periods` (no `+1`) so that
"exactly `L` bars of history" is correctly clean and the VEU/`start_date=1970`
case yields exactly `12`. TDM (`warmup=12`) and TDM-Best (`warmup=11`) are the
same shape shifted by one month.

### The severity number (`periods_short`)

`periods_short` = number of trading-frequency periods the asset's first data date
falls short of the threshold. Equivalently: the number of periods after
`start_date` until the asset is first selectable. Same honest number either way.

```
ME  -> (data_first.year - threshold.year) * 12 + (data_first.month - threshold.month)
W-* -> round((data_first - threshold).days / 7)
D/B -> (data_first - threshold).days
```

`periods_short >= 1` whenever a leading gap is emitted; it is `0` for
trailing/internal gaps and for the "no valid rows in window" both-edges case.

Deliberate, owner-approved consequence: for an asset whose data starts *after*
`start_date` (the case that already warned), the number now measures periods
short of the warm-up-extended start, so it is **larger** than today's value.
TDM VEU at `start_date=1969-01`: today `12`, after `24` (data starts 1970-01 and
needs 12 more months to warm up -> not selectable until 1971-01 = 24 periods past
the 1969 start). This is the intended unification and is strictly more honest.

### `data_first` is computed on the full (warm-up-extended) frame

The frame handed to `_check_coverage()` spans
`[start_date - (warmup_periods + 1) bars, end_date]` (`market_data.py:193-197`),
so it already contains the warm-up region. The current code clips each series to
`[start_date, end_date]` before taking the first valid row, which is exactly why
the warm-up history is invisible to the check.

New logic (only in the non-empty branch - an asset with at least one valid row in
`[start_date, end_date]`):

- `data_first = series.dropna().index[0].date()` over the **unclipped** series.
- Compare `data_first` against `threshold` (freq-aware). If after -> leading gap.
- `CoverageGap.data_start` carries `data_first` (the asset's true first data
  date). For a warm-up-short asset this may fall in the warm-up region, i.e.
  before `start_date`. That is the honest display value and matches the message.

Trailing detection and internal-gap scanning continue to operate on the
`[start_date, end_date]`-clipped series, unchanged. The "no valid rows in window"
branch (`market_data.py:688`) is keyed on window emptiness and is left untouched;
it must not route through the new threshold logic.

`CoverageGap.window_start` stays `model.start_date` (its documented meaning is not
overloaded). The orchestrator no longer derives a month count from it for leading
gaps; it prints `periods_short` directly.

### The message

Orchestrator `_log_coverage_gaps()` leading branch drops its own calendar-month
arithmetic (`orchestrator.py:412-416`, ME-only and wrong for W/D) and the
`model start_date ...` echo. New warning:

```
[%s] DATA GAP (leading): %s data starts %s (%d period(s) late)
      label       ticker           data_start       periods_short
```

Example: `[TDM] DATA GAP (leading): VEU data starts 1970-01-30 (12 period(s) late)`

The `(leading)` tag and the `late` label are retained: trailing gaps still share
the log path so the tag still distinguishes them, and `late` reads correctly for
a warm-up shortfall. The unit word is the literal `period(s)` (matching the house
`month(s)`/`year(s)` style), because the count is in trading-frequency bars, not
always months.

This does not supersede an existing `docs/DECISIONS.md` entry; it refines the
leading-data-gap / flagged-but-kept design. A new dated addendum records the
threshold move, the `data_start`-may-precede-`start_date` semantics, and the
number change.

## Implementation

Single tier.

1. `src/tassall/contracts.py` - add `periods_short: int = 0` to `CoverageGap`.
   Update the docstring: document `periods_short` (leading gaps only; trading-
   frequency periods short of the warm-up-extended window start) and note that
   for a leading gap `data_start` is the asset's first available date within the
   warm-up-extended frame and may precede `window_start`.

2. `src/tassall/market_data/market_data.py`:
   - Add a module-level freq-aware helper that, given `data_first`, `freq`,
     `start_date`, and `warmup_periods`, returns `periods_short` (0 when
     `data_first` is not after the threshold). Keep it under the xenon gate
     (CC <= 10) - the freq branching is ~3-4 arms.
   - In the non-empty branch of `_check_coverage()`, compute `data_first` from
     the unclipped series, replace the `_before_window_start(first_valid, ...)`
     leading test with the threshold test, and populate `data_start=data_first`
     and `periods_short` on the emitted `CoverageGap`.
   - Leave trailing detection, internal-gap scanning, and the empty-window branch
     unchanged.

3. `src/tassall/orchestrator.py` - rewrite the leading branch of
   `_log_coverage_gaps()` to use the new message and `gap.periods_short`; drop
   the local month calculation. Trailing branch unchanged.

## Tests

Per `docs/AGENTS.md` -> Testing Conventions. All synthetic, no network/disk.

New / updated `tests/market_data/test_coverage.py` (frames must span the warm-up
region, i.e. index starts at `start_date - (warmup + 1)` months, so a
fully-covered co-asset is present across the whole span):

- **Warm-up-short leading gap** - `warmup=12`, VEU-like asset whose data starts at
  `start_date` (threshold `start - 12`); assert one leading gap,
  `periods_short == 12`, `data_start` = the asset's first data date.
- **Boundary: exactly enough** - asset with data back to exactly the threshold
  (`start - warmup`) -> **no** leading gap.
- **Boundary: one period short** - `data_first = threshold + 1 bar` ->
  `periods_short == 1`.
- **Fully-covered co-asset in the same frame** -> no spurious leading gap
  (regression guard against over-firing on a clean warm-up-extended frame).
- **Data starts after `start_date`, number reflects warm-up** - the 12 -> 24 case:
  `warmup=12`, `start=1969-01`, data 1970-01 -> `periods_short == 24`,
  `data_start == 1970-01`.
- **Parametrize `warmup in {11, 12}`** (TDM-Best / TDM) across the exactly-enough
  and one-short boundaries.
- **Non-monthly** - a weekly (`W-FRI`) model with `warmup > 0`; assert
  `periods_short` counts weeks, not days.
- **warmup=0 regression** - confirm the threshold collapses to `start_date`, i.e.
  behavior is identical to today (the existing `_model` helper defaults
  `warmup_periods=0`, so the existing leading/trailing/internal tests must remain
  green unchanged).

Existing `test_coverage.py` audit: the `_model` helper leaves `warmup_periods=0`,
so every current test keeps passing. Do not change them except where a new test
supersedes one. Any test that raises `warmup_periods > 0` while feeding a frame
that begins at `start_date` (no warm-up rows) would now newly flag a leading gap -
audit for this across `tests/market_data/` and `tests/test_orchestrator.py` and
fix the fixture to include the warm-up region (this is the primary regression
risk; see Constraints).

New `tests/test_orchestrator.py` - capture the leading warning (mirror the
trailing capture at `test_orchestrator.py:2137`) and assert the new string,
including `period(s)` and the `periods_short` value.

Acceptance criteria:

- Full suite green (`python -m pytest tests/ -v`).
- A real CLI run confirms the runtime surface: `tassall TDM` (or a start date that
  puts a universe asset in warm-up shortfall) logs the unified
  `DATA GAP (leading): ... (N period(s) late)` warning, and emits **no** spurious
  leading gap for fully-covered assets. Verified at review time.
- The local CI gate set passes (see Constraints).

## Constraints

- xenon complexity gate: max-absolute B, cyclomatic complexity <= 10 on touched
  code. The new helper and the modified `_check_coverage()` branch must stay
  within budget - factor the freq-aware count into its own helper rather than
  inflating `_check_coverage()`.
- `contracts.py` is the single home for all dataclasses - add the field there,
  never split.
- Layer boundaries respected: detection/severity in market_data, presentation in
  the orchestrator. No simulation/allocation changes.
- No em-dashes in prose, comments, or log strings; plain hyphens only.
- `snake_case` functions, `PascalCase` dataclasses.
- Run the full CI gate set locally before the PR (per repo cheatsheet).

## Docs

Update on close:

- `docs/layers/market-data.md` -> "Coverage Validation": the leading threshold is
  the warm-up-extended window start (not `start_date`); the unified warning; the
  `periods_short` field; `data_start` may precede `start_date` for a leading gap.
- `docs/DECISIONS.md` -> dated addendum (newest-first, no Status field): the
  threshold move, the `data_start`/`periods_short` semantics, and the deliberate
  number change for the data-starts-after-`start_date` case. Do not edit prior
  entries.
- `CoverageGap` docstring in `src/tassall/contracts.py` (done in Implementation).

## Files

- `src/tassall/contracts.py` - `CoverageGap.periods_short` + docstring.
- `src/tassall/market_data/market_data.py` - threshold logic + freq-aware count
  helper.
- `src/tassall/orchestrator.py` - unified leading message.
- `tests/market_data/test_coverage.py` - new warm-up-aware + boundary tests.
- `tests/test_orchestrator.py` - leading-message assertion.
- `docs/layers/market-data.md`, `docs/DECISIONS.md` - on close.

## Deferred

- Trailing-gap severity remains computed in the orchestrator with ME-only month
  arithmetic (wrong for W/D). No warm-up analog exists on the trailing edge;
  making the trailing count frequency-correct is a separate, out-of-scope change.
- Business-day (`B`) `periods_short` uses the calendar-day convention already used
  by `_warmup_start()` (weekends counted); exact business-day counting is not
  worth the complexity for a warning severity number.
