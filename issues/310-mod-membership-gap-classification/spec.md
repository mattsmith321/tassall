# Universe-aware DATA GAP classification: summarize membership-explained gaps, keep unexplained gaps loud (#310)

**Type:** mod - point-in-time universe runs stop printing one WARNING per
membership-explained trailing / leading data gap; those demote to INFO behind a
single per-run summary WARNING, while every gap the membership window does not
explain keeps its existing per-ticker WARNING
**Files:** `src/tassall/contracts.py`, `src/tassall/market_data/market_data.py`,
`src/tassall/simulation/simulation.py`, `src/tassall/orchestrator.py`, tests,
docs (see Docs)
**Branch:** mod/membership-gap-classification  (this PR closes #310)
**Status:** draft v2 (review #1 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Point-in-time universe runs (#199 `universe_file`, fed by the ND source from
#308) emit a wall of per-ticker `DATA GAP` WARNINGs that are expected by
construction. A delisted stock's price data honestly ends on its delisting day
while its membership runs to the next quarterly snapshot (trailing gap). An IPO
or spinoff enters the universe with data starting after its window opens, or
without a full lookback (leading gap). Norgate-Top100 (90 of 242 symbols
delisted) prints ~80 such lines per run; Norgate-Top500 prints several hundred.

The warnings are accurate, but the wall buries the one warning that should
change behaviour: an open-ended (current) member whose data ends behind the
data frontier, i.e. the ND feed is stale or NDU was not running on signal day.

The producers already have the classification signal:

- Market Data checks trailing coverage per canonical membership segment in
  `_check_membership_coverage()` (market_data.py:1080) and knows from
  `_canonical_membership_segments()` (market_data.py:1018) whether each segment
  is open-ended (`is_open = end is None`).
- Simulation restricts leading shortfalls to each ticker's membership-active
  periods via `_membership_periods()` (simulation.py:376) and already
  distinguishes "some usable data" from "never usable" (`periods` equal to the
  active window length).

This change carries one flag out of each producer, routes the Orchestrator's
two existing logging helpers on that flag, and adds one summary line. It adds
no CLI flag and no log-level workaround: coverage problems stay visible at the
quiet default, and the classifier learns what "expected" means for
universe-sourced tickers. Owner decisions recorded on the #310 body
(2026-09-17):

- Structural classification, no day tolerance.
- Leading shortfalls on membership tickers that ever became usable inside
  their membership are explained.
- A member with zero valid rows in a membership segment is never explained on
  the Market Data (trailing) side; a member that never became usable anywhere
  in its membership is never explained on the Simulation (leading) side
  (review #1 narrowing, owner-approved 2026-09-17; see D3).
- The flag lives on the two contracts, set by the producing layer.
- One summary WARNING per run label, emitted after the strategy run, both
  counts always shown; per-ticker detail for explained gaps at INFO.
- Constituent replay labels summarize independently, no special casing.

## Scope

In scope:

- `membership_explained: bool = False` on `CoverageGap` and
  `AssetLeadingShortfall` in `contracts.py`, with docstring updates.
- Market Data sets the flag on trailing records produced from closed
  membership segments that have at least one valid row.
- Simulation sets the flag on leading shortfalls for membership tickers whose
  shortfall is shorter than their active window.
- Orchestrator: `_log_coverage_gaps` and `_log_leading_asset_shortfalls`
  route explained records to INFO and unexplained records to WARNING with the
  existing message text; a new `_log_membership_gap_summary` emits the one
  summary WARNING; both call sites (`_run_loaded_model` and the cached
  constituent replay in `_constituent_result`) gain the summary call.
- Tests in `tests/test_universe_membership.py`, `tests/simulation/`,
  `tests/test_orchestrator.py`; docs.

Out of scope:

- Gap behaviour for explicitly-listed (membership-free) tickers. Their records
  never carry the flag and their WARNINGs are byte-for-byte unchanged.
- Partial-last-row records (`gap_type == "partial"`) and the `PARTIAL DATA`
  warning. Untouched.
- Any CLI flag, `tassall.toml` key, or log-level override.
- Presentation. The Excel Start-Date / End-Date yellow highlights keep reading
  `leading_asset_shortfalls` and trailing `coverage_gaps` without consulting
  the flag (see Deferred).
- The Simulation DEBUG echo in `_clip_dead_periods` (simulation.py:565).
- Internal-gap `DataCoverageError` behaviour inside membership segments.

## Design

### D1. Contract fields

`contracts.py`:

```python
@dataclass
class CoverageGap:
    ...
    gap_days: int = 0  # internal gaps only: calendar days in gap
    membership_explained: bool = False
    # True only for a trailing record on a CLOSED membership segment that has
    # at least one valid row: the ticker's data ended before its membership
    # window closed (delisting held to the next snapshot). Never set for
    # membership-free tickers, open-ended segments, no-valid-row records,
    # partial records, or internal records.
```

```python
@dataclass(frozen=True)
class AssetLeadingShortfall:
    ticker: str
    role: str | None
    periods: int
    membership_explained: bool = False
    # True only for a membership ticker whose leading shortfall is shorter
    # than its membership-active period count: the member entered with data
    # starting after its window opened or without a full lookback. Never set
    # for membership-free tickers or for a member with no usable period at all.
```

Both fields are defaulted so every existing positional constructor call
(simulation.py:410, :438; ~20 test sites; `_emit_trailing_gaps`,
`_append_partial_last_row_gaps`, and the composite path in Market Data) is
unchanged. The frozen dataclass accepts a defaulted trailing field. Equality
comparisons in existing tests keep passing because they construct
membership-free records, which stay `False`.

A plain bool, not a reason enum: each producer has exactly one explanation
kind, and the gap type already says which. Update the two docstrings
accordingly; the `CoverageGap` docstring's `"leading"` compatibility note is
unchanged.

### D2. Market Data classification (trailing)

`_check_membership_coverage()` (market_data.py:1080) is the only place a
membership trailing record is built. Two branches construct `CoverageGap`:

1. `valid.empty` (segment has no valid rows): keep `membership_explained=False`.
   A universe member with zero rows inside a segment points at a symbol
   mapping or export problem, not a delisting, and stays loud.
2. `_after_window_end(last_valid, freq, horizon)` (data ends behind the
   segment's horizon): set `membership_explained = not is_open`.

`is_open` is the membership fact (`end is None` on the window), independent of
whether the run's `end_date` clips the segment or whether the run is open. A
closed window whose data ends before the window closes is a delisting held to
the next snapshot by construction: snapshot windows only close at a past
snapshot date, and the ND source retains delisted history through the delisting
day. An open window (current member) whose data ends behind its horizon is the
live-safety case and stays `False`. No day tolerance is added; the existing
frequency-aware `_after_window_end` decides "behind" exactly as today.

No signature changes. `_check_membership_coverage` already carries nine
parameters; the flag is a constructor keyword at the two build sites, nothing
more. `_emit_trailing_gaps` (membership-free rows) and
`_append_partial_last_row_gaps` are untouched. The composite seam
(`_composite_coverage_gaps`, market_data.py:1505) already routes membership
models through `_check_coverage` and therefore inherits the flag.

### D3. Simulation classification (leading)

Both shortfall builders already compute `active_index` per ticker via
`_membership_periods`:

- `_taa_leading_asset_shortfalls` (simulation.py:391)
- `_buy_and_hold_leading_asset_shortfalls` (simulation.py:415)

In each, when `periods > 0`, construct the shortfall with

```python
membership_explained = (
    config.membership is not None and periods < len(active_index)
)
```

`periods == len(active_index)` (no usable score / availability anywhere in the
active window, including the "ticker absent from the frame" branch) stays
`False`. Membership-free tickers stay `False`. No change to how `periods` is
counted, to `_effective_universe_members`, or to `_leading_unavailable_periods`.

**Aggregate rule, deliberately not segment-aware (review #1).** The shortfall
is one aggregate count per ticker and role by contract: `_membership_periods`
unions every membership segment into one `active_index`, and
`_leading_unavailable_periods` counts one leading unusable run across that
union. The leading rule is therefore "explained if the member ever became
usable inside its membership; unexplained if it never did". The
zero-valid-segment exclusion applies to Market Data trailing records only
(D2). Consequences, stated so the implementation is unambiguous:

- A re-entry member whose first segment is wholly unusable but whose later
  segment scores is `membership_explained=True` on the leading side. No
  safety signal is lost: a first segment with no price rows at all already
  produces an unflagged (WARNING) trailing record from
  `_check_membership_coverage`, so that case stays loud from the price side.
  A first segment with prices but no scores is the short-stint-without-
  lookback shape the issue already calls expected.
- A single-segment member whose scores are never usable (a stint shorter than
  its lookback with no prior history, or a mapping failure) stays `False` and
  loud; T8 pins it.
- No per-segment helper is added to Simulation.

### D4. Orchestrator routing and summary

`_log_coverage_gaps(prices, label)` (orchestrator.py:737): in the trailing loop,
emit the existing message text via `logger.info` when
`gap.membership_explained` else `logger.warning`. The partial block is
untouched.

`_log_leading_asset_shortfalls(result, label)` (orchestrator.py:762): same
split on `shortfall.membership_explained`, both role branches, existing text.

New helper on `Orchestrator`:

```python
def _log_membership_gap_summary(
    self, prices: PriceData, result: BacktestResult, label: str
) -> None:
    """One WARNING summarizing membership-explained gaps demoted to INFO."""
    trailing = sum(
        1 for gap in prices.coverage_gaps
        if gap.gap_type == "trailing" and gap.membership_explained
    )
    leading = sum(
        1 for shortfall in result.leading_asset_shortfalls
        if shortfall.membership_explained
    )
    if trailing or leading:
        logger.warning(
            "[%s] %d trailing / %d leading universe-member data gaps "
            "(expected for point-in-time universes; run with --info for detail)",
            label, trailing, leading,
        )
```

Rules:

- Emitted when at least one explained record exists; both counts always shown,
  zero included, so the shape is stable and greppable.
- Counted by record. A ticker with two closed segments behind their windows
  contributes two to `trailing`, matching the two INFO lines it replaced. A
  ticker explained in two TAA roles contributes two to `leading`.
- Emitted after the strategy run because leading shortfalls only exist on
  `BacktestResult`. The trailing per-ticker WARNINGs for unexplained gaps keep
  firing immediately after fetch, before `validate_frequency_compatibility`, so
  the "coverage warnings before downstream layers" ordering holds for the loud
  cases. If `strategy.run` raises, no summary is printed; the run has failed
  with its own error.
- Membership-free models never have explained records, so the summary never
  fires for them.

Call sites:

- `_run_loaded_model` (orchestrator.py:625): after
  `self._log_leading_asset_shortfalls(result, label)`, add
  `self._log_membership_gap_summary(prices, result, label)`.
- `_constituent_result` cached replay (orchestrator.py:708-711): after the two
  existing replay calls, add
  `self._log_membership_gap_summary(cached[1].price_data, cached[1], replay_label)`.
  The replay label (`"<label> / <reference>"`) is the summary's label; each
  replay summarizes independently.

The `--info` hint is accurate: `presentation/cli.py:1624` defines `--info`.

### D5. What is unchanged, stated explicitly

- Message text of every existing WARNING and the partial-data block.
- `PriceData.coverage_gaps` ordering, `BacktestResult.leading_asset_shortfalls`
  ordering, and the `PriceData` memo key.
- Excel: `has_leading` / `has_trailing` (excel.py:2061-2062) keep highlighting
  on any record, explained or not.
- The `_clip_dead_periods` DEBUG echo.

### Decision log

Append `## [YYYY-MM-DD] Membership-explained data gaps summarize, unexplained
gaps stay loud (#310)` to `docs/decisions/2026-09.md` plus its
`docs/DECISIONS.md` index line. It refines, and does not supersede, the
2026-09-05 #199 entry's sentence "Diagnostics ignore membership-explained
absence but retain missing data inside active segments": inside-segment
absence is still retained on the contracts and still surfaces, but its log
level now depends on whether the membership window explains it.

## Implementation

Single commit is fine; if split, in this order so each step is green:

1. `contracts.py` fields + docstrings (no behaviour change; suite green).
2. Market Data flag in `_check_membership_coverage` + its tests.
3. Simulation flag in both shortfall builders + its tests.
4. Orchestrator routing, summary helper, two call sites + its tests.
5. Docs.

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions. Existing helpers to reuse:
`_member` / `_coverage_model` in `tests/test_universe_membership.py`,
`_membership_indicators` in the same file, `_make_fake_prices` /
`_make_fake_result` and the `object.__new__(Orchestrator)` +
`caplog.at_level(..., logger="tassall.orchestrator")` pattern in
`tests/test_orchestrator.py`.

Market Data (`tests/test_universe_membership.py`):

- T1 Closed segment, data ends before the segment end -> one trailing record
  with `membership_explained is True`.
- T2 Open segment (`end=None`) on an open run, data ends behind the frontier
  (a second always-current ticker sets the frontier) -> `membership_explained
  is False`.
- T3 Open segment on a closed run, data ends behind `model.end_date` ->
  `False`.
- T4 Closed segment with no valid rows (extend
  `test_all_nan_membership_segment_uses_segment_start_fallback_bounds`) ->
  `False`.
- T5 Two segments, first closed and short, second open and current (extend
  `test_coverage_is_per_membership_segment_and_partial_precedence_is_local`)
  -> exactly one record, `True`.
- T6 Membership-free ticker trailing gap (any existing
  `tests/market_data/test_market_data.py` trailing case) -> `False`. A one-line
  assertion added to an existing test is enough.

Simulation (`tests/test_universe_membership.py` or
`tests/simulation/test_simulation.py`):

- T7 Extend `test_leading_shortfall_counts_only_membership_periods`: the two
  non-empty expectations become
  `AssetLeadingShortfall("A", "offensive", 1, membership_explained=True)`.
  The third parametrized case (January closed segment wholly unusable, April
  open segment usable) is the re-entry regression for the D3 aggregate rule
  and deliberately expects `True`; add a one-line comment naming it as such.
- T8 Membership ticker with all-NaN scores across its whole active window ->
  `periods == len(active_index)` and `membership_explained is False`.
- T9 Membership ticker absent from the score frame -> `False`.
- T10 Buy-and-hold (`_buy_and_hold_leading_asset_shortfalls`) membership
  ticker with late availability -> `True`; membership-free late ticker ->
  `False` (existing `LATE` / `ABSENT` case at test_simulation.py:1256 keeps
  passing unchanged, which is T10's membership-free half).
- T10b Buy-and-hold membership ticker never usable: one case with an all-False
  availability column across its whole active window and one case absent from
  the availability frame -> `periods == len(active_index)` and
  `membership_explained is False` in both. This is the buy-and-hold mirror of
  T8 / T9 so both D3 constructor sites pin the never-usable exclusion.

Orchestrator (`tests/test_orchestrator.py`):

- T11 `_log_coverage_gaps` with one explained and one unexplained trailing
  record: the unexplained line is WARNING with the exact existing text; the
  explained line is INFO with the same text shape; at WARNING level only one
  `DATA GAP (trailing)` record appears.
- T12 `_log_leading_asset_shortfalls`: same split, both the role and no-role
  message shapes.
- T13 `_log_membership_gap_summary`: (a) 2 explained trailing + 1 explained
  leading -> exactly one WARNING equal to
  `"[TEST] 2 trailing / 1 leading universe-member data gaps (expected for point-in-time universes; run with --info for detail)"`;
  (b) explained trailing only -> `"1 trailing / 0 leading"`; (c) no explained
  records (including unexplained ones present) -> no summary line.
- T14 `test_data_gap_warning_is_visible_at_quiet_level` keeps passing
  unchanged (membership-free record, WARNING, exact text).
- T15 End-to-end via `_run_specs` with a membership model or a fake prices /
  result pair carrying explained records: at WARNING level the log holds the
  summary and no per-ticker explained lines; at INFO level the per-ticker
  lines are present.

Acceptance criteria:

- Full suite green.
- Real CLI run of a membership model at the default level shows the summary
  line and no explained per-ticker lines; the same run with `--info` shows the
  per-ticker lines. The committed `configs/` catalog has no ND universe model
  and the ND source needs a Norgate licence, so the acceptance run happens in
  the lab (`../tassall-lab`) against Norgate-Top100. The implementer confirms
  via the test suite and a membership-free CLI run that output is unchanged;
  the owner performs the Norgate-Top100 look as the remaining acceptance.
- Membership-free model CLI output is byte-for-byte unchanged apart from
  timestamps.

## Constraints

- Layer boundaries: Market Data and Simulation set the flag; the Orchestrator
  only reads it. No membership math in the Orchestrator.
- `contracts.py` is the only home for the two fields.
- Message text of existing WARNINGs unchanged; tests pin them.
- xenon gate: max-absolute B, cyclomatic complexity <= 10. The two routed
  helpers each gain one branch; if `_log_coverage_gaps` tips over, extract the
  trailing loop into `_log_trailing_gap(gap, label)` rather than widening the
  method.
- Plain hyphens in all prose, log text, and comments; no em-dashes.
- `ruff format`, `ruff check`, `mypy src/`, `pytest`, `xenon`, `pip-audit`
  clean before reporting done.

## Docs

- `docs/layers/market-data.md`: Coverage Validation -> Trailing gaps bullet
  gains the classification sentence; "Point-in-time membership coverage
  (#199)" section gains a paragraph on `membership_explained` (closed-segment
  rule, no-valid-rows exclusion, Orchestrator INFO/summary routing).
- `docs/layers/simulation.md`: "Membership-aware leading diagnostics (#199)"
  gains the explained-flag rule and the no-usable-period exclusion.
- `docs/ARCHITECTURE.md` orchestrator pseudo-code (lines 335-338): the two
  `# log ...` comments mention INFO for explained records, and a third comment
  after `strategy.run` names the summary.
- `docs/USAGE.md`: one short paragraph near line 289 describing the summary
  line and that `--info` restores per-ticker detail for point-in-time universe
  models.
- `docs/decisions/2026-09.md` entry + `docs/DECISIONS.md` index line (see D4
  Decision log).
- `src/tassall/contracts.py` docstrings (part of D1).

## Files

- `src/tassall/contracts.py`
- `src/tassall/market_data/market_data.py`
- `src/tassall/simulation/simulation.py`
- `src/tassall/orchestrator.py`
- `tests/test_universe_membership.py`
- `tests/simulation/test_simulation.py`
- `tests/test_orchestrator.py`
- `tests/market_data/test_market_data.py` (one assertion, T6)
- `docs/layers/market-data.md`, `docs/layers/simulation.md`,
  `docs/ARCHITECTURE.md`, `docs/USAGE.md`, `docs/decisions/2026-09.md`,
  `docs/DECISIONS.md`

## Deferred

- Excel End Date / Start Date highlights ignoring explained gaps. Today any
  trailing record or shortfall yellows the cell; a membership model will keep
  showing yellow. If that proves noisy in the lab workbooks, file a follow-up
  with `/open-issue`; it is a Presentation-only change reading the same flag.
- Folding the `PARTIAL DATA` warning into any summary. It is a current-signal
  warning by design and stays per-run.
- A reason enum on the flag, should a second explanation kind ever appear.
- Any tolerance window for "behind". Structural classification was chosen
  deliberately; revisit only with evidence of a misclassified case.
