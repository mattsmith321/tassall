# Vectorize next_close execution-price sampling (#243)

**Type:** fix - remove the per-(ticker, boundary) hot loop that makes every
next_close run ~20-30x more expensive than signal_close
**Files:** `src/tassall/simulation/simulation.py`,
`tests/simulation/test_simulation.py`, `docs/layers/simulation.md`
**Branch:** fix/next-close-sampling-hot-loop  (this PR closes #243)
**Status:** GO v3 (approved for implementation; re-review #2 clean, editorial
count fix folded)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

Models with `trade_execution: next_close` cost ~3.0s of Simulation-layer time
per run vs ~0.1s under `signal_close`, which makes big sweeps impractical (a
17,160-run sweep runs ~3 hours instead of ~10-15 minutes). cProfile of 3 serial
next_close runs puts 20.6s of 23.5s total (~87%) in
`_compute_execution_period_prices` (`simulation.py:679`): it loops
boundaries x tickers (~21,700 calls per run) into
`_execution_price_for_boundary` (`simulation.py:653`), and every call rebuilds
`native[native.index <= signal_end]` (a boolean-mask slice of the ticker's full
native series, identical for every boundary of that ticker) plus a listlike
`native.index.get_indexer([anchor])`. The cost is per-run pandas call overhead,
not the underlying lookups, and it recurs on every run even with PriceData
fully cached.

This change vectorizes the sampling per ticker. It is a behavior-preserving
optimization: the sampled execution-price frame must be identical before and
after, including all edge statuses and the open-run fallback.

Alternative considered and rejected on the issue (do not relitigate): sampling
by shifting one row forward on the canonical `trading_calendar`. That changes
semantics - on sessions a ticker's native data misses, the execution frame only
holds an ffilled value, and shift-one-row would execute at a stale price. The
per-ticker native step exists to refuse exactly that, and #205 keeps execution
on its own native-observation surface.

## Scope

In scope:
- `_compute_execution_period_prices` and `_execution_price_for_boundary` in
  `src/tassall/simulation/simulation.py` only.
- New unit tests for currently untested edges of the sampler.
- A temporary (not committed) A/B equivalence scaffold, result recorded on the
  PR.
- A brief mechanics note in `docs/layers/simulation.md`.

Out of scope:
- Any change to sampled values, statuses, tail-clipping, or any other behavior.
- Any other next_close-path optimization (re-profile first; a remaining gap is
  a follow-up issue, per #243 Direction).
- `contracts.py`, Market Data, execution-surface assembly, validation.
- #189/#240 progress indicator (exonerated during diagnosis).

## Design

### Current semantics (must be preserved exactly)

For each ticker column of `prices.execution_prices` and each boundary of the
signal period index (`prices.prices.resample(model.trading_frequency).last()`):

1. `native` is `prices.native_observations[ticker]`; if `None` or empty, the
   column stays all-NaN.
2. Anchor = the last native index <= boundary, considering only native indices
   <= `signal_end` (`prices.prices.index.max()`). No such index -> NO_ANCHOR.
3. Execution session = the native index at (anchor position in full native
   series) + 1. Past the end of the native series -> NO_SUCCESSOR.
4. The execution session must exist in `execution_prices.index` and the value
   `execution_prices.at[execution_date, ticker]` must be non-NaN, else
   MISSING_PRICE.
5. All three statuses leave NaN in the sampled frame, EXCEPT: when
   `model.open_run` and the boundary is the last boundary and the status is
   exactly NO_SUCCESSOR, the sample falls back to
   `float(signal_period_prices.at[boundary, ticker])` (#215). NO_ANCHOR and
   MISSING_PRICE never receive this fallback.
6. Result frame: index = signal period boundaries, columns =
   `execution_prices.columns`, dtype float.

### Vectorized formulation

Replace `_execution_price_for_boundary` with a per-ticker helper (suggested
name `_execution_prices_for_ticker`) that computes all boundaries for one
ticker in vectorized ops; `_compute_execution_period_prices` keeps its exact
signature and loops only over tickers. The `_ExecutionPriceStatus` enum is
replaced by boolean masks; the NO_SUCCESSOR distinction survives as the mask
consulted by the open-run fallback.

Per ticker:

- `n_signal = native.index.searchsorted(signal_end, side="right")` - the count
  of native rows in the signal window, computed once. No sliced copy.
- `anchor_pos = native.index.searchsorted(boundaries, side="right") - 1`,
  then `anchor_pos = np.minimum(anchor_pos, n_signal - 1)`. This is equivalent
  to anchoring within the `<= signal_end` prefix because the prefix is an
  initial segment of the full native index, so a position in the prefix IS the
  position in the full series (this is also why the current scalar code's
  `get_indexer([anchor])` round-trip is redundant). NO_ANCHOR mask:
  `anchor_pos < 0` (covers `n_signal == 0`).
- `execution_pos = anchor_pos + 1`. NO_SUCCESSOR mask:
  `execution_pos >= len(native)`.
- For positions valid so far: `execution_dates = native.index.take(...)`;
  one `execution_prices.index.get_indexer(execution_dates)` per ticker;
  MISSING_PRICE mask: indexer `== -1` or the gathered value is NaN.
- `take` and all value gathering MUST be restricted to positions that are
  neither NO_ANCHOR nor NO_SUCCESSOR; in particular a `-1` from `get_indexer`
  marks MISSING_PRICE and must never be used as a gather position.
- Fill a float result array (NaN default) from the gathered values; apply the
  open-run fallback to the last boundary iff its NO_SUCCESSOR mask bit is set.
- The caller-level `None`/empty guard on `native_observations.get(ticker)` in
  `_compute_execution_period_prices` is retained as-is, so the helper never
  receives a `None` or empty series and absent/empty tickers keep their
  all-NaN columns unchanged.
- Empty boundaries: when the signal period index is empty, the helper returns
  an empty float result without touching the last-boundary fallback logic
  (the scalar path currently returns an empty sampled frame; preserve that).
  A design constraint, not a test - empty signal frames are outside validated
  runtime inputs.

Assumption this rests on (true today, assembled by Market Data): each
`native_observations` series has a sorted, unique `DatetimeIndex`, and
`execution_prices.index` is sorted and unique. State this in the helper
docstring.

No `docs/DECISIONS.md` entry: mechanics only, behavior unchanged; the rejected
calendar-shift alternative is recorded on #243.

## Tests

Existing tests are the equivalence anchor: `TestNextCloseSampling`
(`tests/simulation/test_simulation.py`) currently holds 14 test methods (16
collected cases) spanning the sampler and its downstream clipping, with ME,
W-FRI, D, and B period labels represented. EVERY pre-existing test in the
class MUST remain unmodified and pass. Do not edit them.

Add to `TestNextCloseSampling`, synthetic fixtures in the existing house
style:

1. **NO_ANCHOR stays NaN and is excluded from the open-run fallback.** A
   ticker whose first native observation is after an early boundary: that
   boundary samples NaN; and with `open_run=True`, a last boundary whose
   status is NO_ANCHOR (not NO_SUCCESSOR) does NOT receive the
   signal-price fallback.
2. **Missing execution index stays NaN and is excluded from the open-run
   fallback.** A ticker whose genuine native successor date is absent from
   `execution_prices.index` (the `get_indexer == -1` branch, distinct from
   the existing present-row-NaN-value case): the boundary samples NaN; and
   with `open_run=True`, that condition as the final boundary does NOT
   receive the NO_SUCCESSOR signal-price fallback. Without this case an
   implementation could gather position `-1` or misclassify the missing row
   and still pass the suite.
3. **Multi-ticker independence on mixed calendars.** Tickers with different
   native calendars (one missing a session the other has) in one frame,
   plus one ticker absent from `native_observations` and one with an empty
   series: each populated column's samples match the single-ticker
   expectation, the absent/empty tickers keep all-NaN columns, and one
   ticker's masks must not bleed into another's columns.

Acceptance criteria:

- Full suite green; every pre-existing `TestNextCloseSampling` test
  unmodified.
- Temporary A/B scaffold (deleted before merge, result recorded on the PR):
  build `PriceData` + `Model` for a real next_close config (`TDM` in
  `configs/tdm.ini` is next_close and public), run old and new sampler
  implementations side by side, and `pd.testing.assert_frame_equal` the
  results (exact).
- Perf, verified by re-profile of 3 serial next_close runs (same shape as the
  #243 measurement): `_compute_execution_period_prices` cumulative time drops
  from ~87% of run time to under 5%.

## Constraints

- Behavior-preserving: sampled frames byte-identical for identical inputs.
- Hard rules in CLAUDE.md untouched: no contracts.py changes, no layer-boundary
  moves; the execution tail stays a separate Market Data surface; signal frames
  unbounded by this change.
- xenon gate: max-absolute rank B, CC <= 10. Current radon baseline:
  `_compute_execution_period_prices` is B (CC 10) - already AT the ceiling -
  and `_execution_price_for_boundary` is A (CC 5). Every modified or new
  helper must stay at CC <= 10; extract mask steps into small helpers as
  needed rather than growing the outer function.
- Plain hyphens in prose/comments/log strings, no em-dashes.

## Docs

- `docs/layers/simulation.md`: the "Execution prices" step already describes
  the anchor/successor semantics; adjust the mechanics wording to say sampling
  is vectorized per ticker (semantics unchanged), one or two sentences.
- No `docs/DECISIONS.md` entry (see Design).

## Files

- `src/tassall/simulation/simulation.py` - replace
  `_execution_price_for_boundary` (:653) with the per-ticker vectorized
  helper; rework the inner loop of `_compute_execution_period_prices` (:679);
  remove `_ExecutionPriceStatus` if nothing else references it.
- `tests/simulation/test_simulation.py` - three new tests in
  `TestNextCloseSampling`.
- `docs/layers/simulation.md` - mechanics wording.

## Deferred

- Any further next_close-path optimization beyond this loop (needs post-fix
  profile evidence; new issue).
- Docs guidance steering exploration sweeps to signal_close (expected moot;
  revisit only with post-fix numbers).
- Execution-calendar == trading-calendar as a modeling assertion (separate
  behavior-change issue if ever wanted).
