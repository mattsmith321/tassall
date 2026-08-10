# Vectorize the per-row selection loops in signals and decisions (#161)

**Type:** refactor - replace two Python row-by-row loops with vectorized numpy /
pandas operations, preserving output.
**Files:** `src/tassall/signals/signals.py`, `src/tassall/decisions/decisions.py`,
`tests/signals/test_signals.py`, `tests/decisions/test_decisions.py`,
`docs/layers/signals.md`, `docs/layers/decisions.md`
**Branch:** refactor/vectorize-selection-loops  (this PR closes #161)
**Status:** draft v1 (pre-Codex-review)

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
  (`asset_scores.iterrows()`), but NOT a profiled hotspot (the profile shows
  `_compute_possession_signal` at ~0.4% for the TDM model). Left as a possible
  future item (see Deferred).
- Other pipeline layers (simulation, analytics, indicators); batch
  parallelization (#162). No cross-layer or contract changes.

## Design

### Correctness contract (applies to both functions)
Output must be **bit-for-bit identical** to the current implementation on all
realistic (distinct-score) inputs. Exact-tie *ordering* is explicitly **not** a
guaranteed contract: the current `_select_top_n` uses `pandas.Series.sort_values`,
whose default quicksort is not stable, so at a genuine exact tie the slot order is
already arbitrary today. At an exact tie the selected *set* must match; the slot
order need not. The new code uses a deterministic stable sort, which is an
acceptable (and stronger) tie behavior.

### `signals._select_top_n`
Current (signals.py ~331-395): for each row of `scores` (date x ticker, may
contain NaN), drop NaN, `sort_values(ascending=...)`, take the top-n ticker
names, pad the remaining slots with `None`; all-NaN rows produce an all-`None`
row and are bucketed into warmup vs live gaps (by `ts.date() < start_date`) for
debug/warning logging. Returns `list[list[str | None]]`.

Direction: `ascending = (weighting == RANK)` - RANK ranks lowest-score-best
(ascending), PERF ranks highest-score-best (descending). Unchanged.

Vectorized formulation:
- `cols = scores.columns.to_numpy()`; `arr = scores.to_numpy(dtype=float)` shape
  `(T, K)`.
- `signed = arr if ascending else -arr`. `order = np.argsort(signed, axis=1,
  kind="stable")` - a stable sort that places NaN at the end regardless of
  direction (NumPy sorts NaN as greater than every value), so non-NaN tickers
  come first in best-to-worst order, NaN-trailing columns last.
- `valid_counts = (~np.isnan(arr)).sum(axis=1)` shape `(T,)`.
- `top_idx = order[:, :n]` shape `(T, n)`; `valid_slot = np.arange(n)[None, :] <
  valid_counts[:, None]` shape `(T, n)`.
- `names = cols[top_idx]` (object) shape `(T, n)`; `selected = np.where(valid_slot,
  names, None)`. The garbage indices in NaN-trailing slots are overwritten by
  `None` via `valid_slot`, so they never surface.
- Return `selected.tolist()` to preserve the caller contract
  (`_compute_asset_signal` wraps it in `pd.DataFrame(selected, columns=slot_cols,
  index=scores.index)`).
- Logging: `all_nan = valid_counts == 0`; `gap_dates = scores.index[all_nan]`;
  split into warmup (`< start_date`) and live (`>= start_date`) by the same date
  comparison, and emit the same debug (warmup) / warning (live) lines with the
  first..last range, reconstructed from the masked index rather than loop
  accumulation.

Guard: if `K == 0` (no ticker columns), return `n`-wide all-`None` rows for every
date (matches the current all-NaN behavior); do not index into an empty `cols`.

### `decisions._build_final_assets`
Current (decisions.py ~185-249): for each date in `possession_series`, branch on
possession - NaN -> all-`None` row; `offensive` -> `off_df.loc[date, slot_cols]`
if the date is in `off_df.index` else all-`None`; `defensive` -> the `def_df`
equivalent; any other value -> a per-date warning and an all-`None` row. Returns a
`date x final_asset_1..N` DataFrame, `dtype=object`.

Vectorized formulation:
- `index = possession_series.index`; `poss = possession_series.to_numpy()`.
- `off_mask = poss == _POSSESSION_OFFENSIVE`; `def_mask = poss ==
  _POSSESSION_DEFENSIVE` (booleans over `index`).
- `result = pd.DataFrame(None, index=index, columns=output_cols, dtype=object)`.
- `result.loc[off_mask] = off_df.reindex(index).loc[off_mask, slot_cols].to_numpy()`
- `result.loc[def_mask] = def_df.reindex(index).loc[def_mask, slot_cols].to_numpy()`
- `result = result.where(result.notna(), None)` - **load-bearing:** `reindex` on a
  date absent from `off_df` / `def_df` yields `NaN`, but the current loop emits
  `None` there; this coercion makes the object frame match exactly (`None`, not
  `NaN`). Genuine `None` slots from `_select_top_n` are already `None` and are
  preserved.
- Unexpected possession values (non-NaN, not offensive/defensive) fall through to
  the `None` default; log them once from `unexpected = ~off_mask & ~def_mask &
  possession_series.notna().to_numpy()`, emitting one warning listing the offending
  dates (an acceptable aggregation of the current per-date warning - logs are not
  golden-tested).

`_POSSESSION_OFFENSIVE` / `_POSSESSION_DEFENSIVE` are the existing module
constants; `slot_cols` = `next_asset_1..N`, `output_cols` = `final_asset_1..N`,
`N = model.num_assets`, all unchanged.

## Implementation
Two independent function rewrites; may land as one commit or two. No signature or
return-type changes:
1. `_select_top_n` in `signals.py` - keep the `(scores, weighting, n,
   universe_label, start_date)` signature and `list[list[str | None]]` return.
2. `_build_final_assets` in `decisions.py` - keep its signature and DataFrame
   return.
3. Remove the stale "iterrows overhead is negligible" comment in
   `_build_final_assets`.

## Tests

### Differential equivalence tests (the primary guard)
The PV golden-value tests are end-to-end and do not specifically exercise
selection edges, so add targeted old-vs-new differential tests. Capture the
current behavior as reference expectations (hardcode expected outputs computed
from the pre-change implementation) and assert the vectorized output matches.

`tests/signals/test_signals.py` - `_select_top_n`:
- PERF (descending) and RANK (ascending) ordering on a distinct-score matrix.
- Rows with some NaN tickers -> NaN excluded, correct top-n, `None` padding.
- All-NaN warmup row (`< start_date`) and all-NaN live row (`>= start_date`) ->
  all-`None`, and the correct debug vs warning log (assert via `caplog`).
- Fewer-than-n available tickers -> trailing slots `None`.
- Exact-tie case: assert the selected *set* matches; do not assert slot order.
- Empty-columns guard (`K == 0`).

`tests/decisions/test_decisions.py` - `_build_final_assets`:
- Offensive / defensive / NaN possession rows map to the right slot values /
  all-`None`.
- A possession date absent from `off_df` / `def_df` -> all-`None` row (verifies
  the NaN->None coercion; assert cells are `None`, not `NaN`).
- Genuine `None` slots (fewer-than-n from signals) survive as `None`.
- Unexpected possession value -> `None` row and a logged warning (`caplog`).
- Output `dtype` is `object`.

### Acceptance criteria
- Full suite green (`python -m pytest tests/ -v`), including the PV golden-value
  tests in `tests/analytics/test_analytics.py::TestPVVerification` unchanged (no
  re-baseline - output is preserved).
- ruff format + ruff check clean; mypy strict clean; xenon within gate.
- Informal performance check via the benchmark commands below: both should be
  measurably faster (these functions run on every run, so wall-clock before/after
  is meaningful here, unlike #160).

Benchmark commands:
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
  intermediates so strict mypy passes - `np.argsort` / `np.where` results and the
  object array).

## Docs
- `docs/layers/signals.md`: note `_select_top_n` is vectorized (stable argsort;
  NaN-trailing; deterministic tie order that is not a slot-order contract).
- `docs/layers/decisions.md`: note `_build_final_assets` is vectorized (mask
  assignment + NaN->None coercion); drop any "row-by-row" phrasing.
- No `docs/DECISIONS.md` entry - behavior-preserving refactor, not an
  architectural decision. (If Codex judges the tie-order clarification worth
  recording, add a dated entry rather than editing an existing one.)

## Files
- `src/tassall/signals/signals.py` - vectorize `_select_top_n`.
- `src/tassall/decisions/decisions.py` - vectorize `_build_final_assets`, drop the
  stale comment.
- `tests/signals/test_signals.py`, `tests/decisions/test_decisions.py` -
  differential equivalence tests.
- `docs/layers/signals.md`, `docs/layers/decisions.md`.

## Deferred
- `signals._possession_breadth_comparison` vectorization - the same iterrows
  pattern, but not a profiled hotspot. Revisit only if a BREADTH-heavy model
  shows it in a profile.
