# Vectorize the per-row selection loops in signals and decisions (#161)

**Type:** refactor - replace two Python row-by-row loops with vectorized numpy /
pandas operations, preserving output.
**Files:** `src/tassall/signals/signals.py`, `src/tassall/decisions/decisions.py`,
`tests/signals/test_signals.py`, `tests/decisions/test_decisions.py`,
`docs/layers/signals.md`, `docs/layers/decisions.md`
**Branch:** refactor/vectorize-selection-loops  (this PR closes #161)
**Status:** GO v5 (approved for implementation; tie contract finalized after review #4, per owner direction to proceed)

Read `docs/AGENTS.md` before touching any code.

---

## Goal
Batch sweeps are growing to 20-30K combinations, making per-run compute the
constraint. With #160 merged (the PriceData memo took throughput ~175 -> ~215
runs/min), the next-largest lever is per-run compute. Profiling a 100-run TDM
sweep shows the two single most expensive functions are both Python row-by-row
loops, together ~47% of per-run runtime, and - unlike the memo - they run on
every model run, including ticker-varying sweeps the memo does not help:

- `signals._select_top_n` (~23%) - `scores.iterrows()` with a per-row `dropna()`
  and `sort_values()`.
- `decisions._build_final_assets` (~24%) - `possession_series.items()` with a
  per-row `off_df.loc[date, slot_cols]` / `def_df.loc[date, slot_cols]` label
  lookup (the label lookups, not the iteration, are the cost).

Both are pure per-run compute that cannot be cached, so they are made faster in
place by removing per-row pandas indexing.

## Scope
In scope:
- Vectorize `signals._select_top_n` and `decisions._build_final_assets`.

Out of scope:
- `signals._possession_breadth_comparison` - a structurally similar per-row loop
  (`asset_scores.iterrows()`). It is **unprofiled**: the 100-run profile used a
  TDM model in ABSOLUTE possession mode, which does not exercise the BREADTH
  helper, so its cost is unknown, not demonstrated-small. Deferred pending a
  BREADTH-model profile (see Deferred).
- Other pipeline layers (simulation, analytics, indicators); batch
  parallelization (#162). No cross-layer or contract changes.

## Design

### Correctness contract (applies to both functions)
The current `_select_top_n` uses `pandas.Series.sort_values`, whose default
quicksort is not stable, so tie order is not a contract. For each row let `V` be
the count of non-NaN (valid) tickers; the row's selected slots are the best
`min(n, V)` valid tickers, any remaining slots `None`. A **cutoff tie** exists
only when `V > n` and the n-th selected score equals one or more *unselected*
valid tickers' scores (so an absent boundary - `V <= n`, all valid tickers
selected - is never a cutoff tie). Every row falls into exactly one tier:

- **Fully unambiguous selection** - no two selected tickers share a score, and no
  cutoff tie (so the selected set, its slot order, and the `None` padding are
  uniquely determined): output is **bit-for-bit identical**.
- **In-range tie only** - no cutoff tie, but two or more selected tickers share a
  score: the selected *set* (membership) and the `None`-pad count must match; slot
  order among the tied members need not. Bit-for-bit is NOT promised. Underfilled
  rows (`V <= n`) with a tie among their valid tickers land here.
- **Cutoff tie** (`V > n` only): even set-equality is not achievable, because
  unstable quicksort and stable NumPy sort can admit different members of the
  boundary group. The contract is: every ticker strictly better than the boundary
  score is selected, and the remaining slots are filled with the correct *count*
  of members drawn from the boundary tie group - *which* specific tied members are
  admitted is unspecified (arbitrary in the current code too). The `n = 1`
  shared-best case is a cutoff tie.

These three tiers are mutually exclusive and exhaustive over all rows (including
all-NaN rows, `V = 0`, which are trivially fully unambiguous - all slots `None`).
The new code uses a deterministic stable sort, an acceptable and stronger tie
behavior within these bounds.

### `signals._select_top_n`
Current (signals.py ~331-395): for each row of `scores` (date x ticker, may
contain NaN), drop NaN, `sort_values(ascending=...)`, take the top-n ticker
names, pad the remaining slots with `None`; all-NaN rows produce an all-`None`
row and are bucketed into warmup vs live gaps (by `ts.date() < start_date`) for
debug/warning logging. Returns `list[list[str | None]]`.

Direction: `ascending = (weighting == RANK)` - RANK ranks lowest-score-best
(ascending), PERF ranks highest-score-best (descending). Unchanged.

Vectorized formulation (shape-safe for `n > K`):
- `cols = scores.columns.to_numpy()`; `arr = scores.to_numpy(dtype=float)` shape
  `(T, K)`; `T, K = arr.shape`.
- `signed = arr if ascending else -arr`; `order = np.argsort(signed, axis=1,
  kind="stable")` - stable, and places NaN at the end regardless of direction
  (NumPy orders NaN greater than every value), so non-NaN tickers come first
  best-to-worst, NaN-trailing columns last.
- `valid_counts = (~np.isnan(arr)).sum(axis=1)` shape `(T,)`.
- **Allocate the output at full width independent of `K`:** `selected =
  np.full((T, n), None, dtype=object)`. `take = min(n, K)`. If `take > 0`:
  `top_idx = order[:, :take]`; `names = cols[top_idx]` shape `(T, take)`;
  `valid_slot = np.arange(take)[None, :] < valid_counts[:, None]`;
  `selected[:, :take] = np.where(valid_slot, names, None)`. Slots beyond `take`
  (when `n > K`) stay `None`; this reproduces
  `test_num_assets_larger_than_universe_size`.
- Return `selected.tolist()` to preserve the caller contract
  (`_compute_asset_signal` wraps it in `pd.DataFrame(selected, columns=slot_cols,
  index=scores.index)`).
- `K == 0` needs no special guard: `take = 0`, `selected` stays all-`None`, and
  the gap logging below still runs.
- Logging: `all_nan = valid_counts == 0`; `gap_dates = scores.index[all_nan]`;
  split into warmup (`< start_date`) and live (`>= start_date`) and emit the same
  debug (warmup) / warning (live) lines with the first..last range, reconstructed
  from the masked index rather than loop accumulation.

### `decisions._build_final_assets`
Current (decisions.py ~185-249): for each date in `possession_series`, branch on
possession - NaN -> all-`None` row; `offensive` -> `off_df.loc[date, slot_cols]`
if the date is in `off_df.index` else all-`None`; `defensive` -> the `def_df`
equivalent; any other value -> a per-date warning and an all-`None` row. Source
slot values (which may be `None` or `NaN`) are copied **verbatim** via `.tolist()`.
Returns a `date x final_asset_1..N` DataFrame, `dtype=object`.

Vectorized formulation (preserves source cells; defaults only absent/NaN rows):
- `index = possession_series.index`.
- **pd.NA-safe masks** (the raw `poss == "offensive"` on object data can raise
  `TypeError: boolean value of NA is ambiguous`): use pandas equality with a
  `False` fill:
  `off_mask = possession_series.eq(_POSSESSION_OFFENSIVE).fillna(False).to_numpy(dtype=bool)`
  and the `_POSSESSION_DEFENSIVE` equivalent. `fillna(False)` maps NaN / None /
  pd.NA to `False`.
- Initialize the result from an object array pre-filled with **actual `None`** -
  `result = pd.DataFrame(np.full((len(index), len(output_cols)), None,
  dtype=object), index=index, columns=output_cols)`. **Do NOT** use
  `pd.DataFrame(None, ..., dtype=object)`: scalar-`None` construction fills object
  cells with float `NaN`, not `None`, which would fail the `is None` acceptance
  for default rows. The `None` default covers NaN-possession rows, unexpected-value
  rows, and dates absent from the source frame, matching the current `[None] * n`.
- Assign **only present-date, matching-possession rows**, copying source verbatim
  (no coercion):
  - `off_present = off_mask & index.isin(off_df.index)`;
    `result.loc[off_present] = off_df.loc[index[off_present], slot_cols].to_numpy()`
  - `def_present = def_mask & index.isin(def_df.index)`;
    `result.loc[def_present] = def_df.loc[index[def_present], slot_cols].to_numpy()`
  Because absent-date rows are never assigned, they keep the `None` default -
  matching the current `[None] * n`; and present-date rows copy whatever the
  source holds (`None` or `NaN`), matching `.tolist()`. **No global
  `.where(notna(), None)`** (that would wrongly rewrite source `NaN`/`pd.NA` to
  `None`, contradicting the SignalData "ticker string | NaN" contract).
- Unexpected possession values (non-NaN, not offensive/defensive):
  `unexpected = possession_series.notna().to_numpy() & ~off_mask & ~def_mask`.
  They keep the `None` default and are logged once, **preserving `(date, value)`
  pairs** (the existing test asserts the offending value `"sideways"` appears in
  the log). Use a plain hyphen in the message, not an em-dash.

`_POSSESSION_OFFENSIVE` / `_POSSESSION_DEFENSIVE` are the existing module
constants; `slot_cols` = `next_asset_1..N`, `output_cols` = `final_asset_1..N`,
`N = model.num_assets`, all unchanged.

## Implementation
Two independent function rewrites; may land as one commit or two. No signature or
return-type changes:
1. `_select_top_n` in `signals.py` - keep the `(scores, weighting, n,
   universe_label, start_date)` signature and `list[list[str | None]]` return.
2. `_build_final_assets` in `decisions.py` - keep its signature and DataFrame
   return; drop the stale "iterrows overhead is negligible" comment and replace
   the em-dash in the unexpected-possession warning with a hyphen.

## Tests

### Differential equivalence tests (the primary guard)
The PV golden-value tests are end-to-end and do not specifically exercise
selection edges, so add targeted tests capturing the current behavior as
reference expectations and asserting the vectorized output matches.

`tests/signals/test_signals.py` - `_select_top_n`:
- PERF (descending) and RANK (ascending) ordering on a distinct-score matrix.
- Rows with some NaN tickers -> NaN excluded, correct top-n, `None` padding.
- All-NaN warmup row (`< start_date`) and all-NaN live row (`>= start_date`) ->
  all-`None`, with the correct debug vs warning log (`caplog`).
- **Insufficient non-NaN with `K >= n`**: enough columns but fewer non-NaN values
  than `n` -> trailing slots `None`.
- **`n > K` (fewer columns than slots)**: trailing slots `None`
  (`test_num_assets_larger_than_universe_size` must still pass).
- **`K == 0`**: all-`None` rows of width `n` AND the warmup/live gap logging still
  fires.
- **In-range tie**: a tie fully inside the top-n, with the boundary (n-th) score
  strictly better than every unselected ticker -> selected *set* and `None`-pad
  count match (do not assert slot order).
- **Underfilled with a tie** (`V <= n`, a tie among the available tickers) ->
  membership is all available tickers plus `None` padding; classified in-range,
  not cutoff.
- **Cutoff tie** (`V > n`, incl. the `n = 1` shared-best case): a tied group
  straddling the boundary -> assert all strictly-better tickers are selected and
  the count of boundary-group members admitted is correct; do NOT assert equality
  with one arbitrary legacy set.

`tests/decisions/test_decisions.py` - `_build_final_assets`:
- Offensive / defensive / NaN possession rows map to the right slot values /
  all-`None`.
- A possession date absent from `off_df` / `def_df` -> all-`None` row (assert
  cells are `None`).
- **Source-NaN preservation**: a present offensive/defensive date whose source
  slot is `NaN` is copied verbatim, NOT coerced to `None`. Because `NaN != NaN`,
  assert the output cell is *missing* AND explicitly not `None`
  (`pd.isna(cell) and cell is not None`) - this distinguishes a preserved source
  `NaN` from an incorrectly coerced `None`. (Contrast with an absent-date row,
  whose cell must be `None`.)
- Possession missing expressed as float `NaN`, `None`, and `pd.NA` are all treated
  as missing -> all-`None` row, no raise.
- Unexpected possession value -> `None` row and a logged warning that includes the
  offending value (`caplog` contains `"sideways"`).
- Output `dtype` is `object`.

### Acceptance criteria
- Full suite green (`python -m pytest tests/ -v`), including the PV golden-value
  tests in `tests/analytics/test_analytics.py::TestPVVerification` unchanged (no
  re-baseline - output is preserved).
- ruff format + ruff check clean; mypy strict clean; xenon within gate.
- **Focused micro-benchmark** (objective; whole-sweep wall time is too noisy and
  does not isolate either helper): time each helper on a representative input
  (e.g. a `~700 x 20` score matrix for `_select_top_n`; a matching possession
  series + signal frames for `_build_final_assets`) over `R` repetitions
  (e.g. `R = 50`) and assert the vectorized **median** is faster than the legacy
  loop median. Whole-sweep wall-clock via the benchmark commands below is retained
  only as an informal cross-check.

Benchmark commands (informal):
```
tassall tdm --set "start_date=1970-01-01" --set "end_date=2026-07-31" --sweep "possession_tickers={,SPY}" --sweep "defensive_tickers=EV(BND RISKFREE)" --sweep "lbp_lengths=EV([1-12])"
tassall adm --set "start_date=1975-01-01" --set "end_date=2026-07-31" --sweep "lbp_lengths=EV([1-12] [1-12] [1-12])"
```

## Constraints
- Contained to the two named functions; no cross-layer or contract changes
  (`contracts.py` untouched). `shift(1)` / warmup / resampling ownership
  unchanged.
- Output preserved per the correctness contract; the PV goldens must not need
  re-baselining.
- xenon complexity gate: `max-absolute B`, cyclomatic complexity <= 10. The
  vectorized forms should be flatter than the loops; keep each helper under the
  gate.
- ruff format + ruff check clean; mypy strict clean (annotate the numpy
  intermediates - `np.argsort` / `np.where` results and the object array).

## Docs
- `docs/layers/signals.md`: note `_select_top_n` is vectorized (stable argsort;
  NaN-trailing; full-width `None`-padded output; deterministic tie order that is
  not a slot-order contract, with the cutoff-tie caveat).
- `docs/layers/decisions.md`: note `_build_final_assets` is vectorized
  (present-date mask assignment preserving source cells; pd.NA-safe masks); drop
  any "row-by-row" phrasing.
- No `docs/DECISIONS.md` entry - behavior-preserving refactor, not an
  architectural decision. (If Codex judges the tie-order clarification worth
  recording, add a dated entry rather than editing an existing one.)

## Files
- `src/tassall/signals/signals.py` - vectorize `_select_top_n`.
- `src/tassall/decisions/decisions.py` - vectorize `_build_final_assets`, drop the
  stale comment, de-em-dash the warning.
- `tests/signals/test_signals.py`, `tests/decisions/test_decisions.py` -
  differential equivalence tests.
- `docs/layers/signals.md`, `docs/layers/decisions.md`.

## Deferred
- `signals._possession_breadth_comparison` vectorization - the same iterrows
  pattern, but unprofiled (the cited profile used ABSOLUTE possession and never
  ran the BREADTH helper). Revisit after profiling a BREADTH-heavy model; only
  vectorize if it shows up as a hotspot there.
