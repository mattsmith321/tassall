# Memoize assembled PriceData across a batch run (#160)

**Type:** mod - add an in-memory memo so `MarketData.fetch` reuses an assembled
`PriceData` across runs in a batch instead of rebuilding it every time.
**Files:** `src/tassall/market_data/market_data.py`,
`tests/market_data/test_market_data.py`, `docs/layers/market-data.md`
**Branch:** mod/pricedata-batch-memo  (this PR closes #160)
**Status:** draft v1 (pre-Codex-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal
Large batch sweeps (now 20-30K combinations, up from 2-3K) are bottlenecked on
per-run cost (~180 runs/min). Profiling a 100-run TDM sweep shows
`MarketData.fetch` is ~15% of per-run time and is re-run on every model run even
though the raw ticker DataFrames are already served from the Fetcher's in-memory
`_session_cache`.

The redundant work is the *assembly*, not the raw fetch: `MarketData.fetch`
rebuilds the price matrix, runs the backfill splice (including
`snap_month_end_to_business_day`, a ~2% self-time hotspot that regenerates a
business-day calendar per call), builds the availability mask, runs the coverage
scan, ffills, and recomputes `pct_change` on every run. For a sweep the resulting
`PriceData` is usually identical across thousands of runs because the swept
parameters (weights, weighting, possession mode, thresholds) do not touch the
fetch inputs at all.

This change memoizes the assembled `PriceData` for the life of a batch so those
runs reuse one object. Expected effect:
- Non-window sweeps (weights, weighting, possession mode, thresholds) collapse to
  a single fetch for the whole batch.
- Pure length sweeps collapse to the number of distinct warmup values (e.g. the
  ADM 220-combo `lbp_lengths` sweep, where `warmup = max(lengths)` takes ~10
  distinct values, goes from 220 assemblies to ~10).

## Scope
In scope:
- An in-memory per-result memo of the assembled `PriceData`, held on the
  `MarketData` instance, for the duration of a batch run.

Out of scope:
- Approach (b) "split assembly" (see Deferred).
- The on-disk raw-CSV cache (already effective) and the Fetcher's
  `_session_cache` of raw ticker frames (already effective) - both unchanged.
- Batch parallelization (tracked in #162).
- `--force-refresh` semantics: it already forces fresh source reads at the
  Fetcher; the memo sits above that and is populated by whatever the assembly
  produced this batch, so no special handling is required (see Design).

## Design

### Where the memo lives
Add a dict field to `MarketData`, populated and read inside `fetch`:

```python
self._pricedata_cache: dict[PriceDataKey, PriceData] = {}
```

The Orchestrator builds exactly one `MarketData` per batch (`Orchestrator.__init__`
-> `self.market_data = MarketData(...)`, used across every `run_batch` iteration),
so the instance lifetime equals the batch lifetime. No separate lifetime,
clearing, or eviction machinery is added.

### The cache key
`PriceDataKey` is a tuple of exactly the inputs `MarketData.fetch` reads to
assemble a `PriceData`:

```python
key = (
    tuple(all_configs),        # deduped _collect_configs() output, in order
    model.start_date,          # date
    model.end_date,            # date
    model.warmup_periods,      # int
    model.trading_frequency,   # str
)
```

- `all_configs` is the existing `self._collect_configs(model)` result (deduped by
  `(ticker, source)`, first-seen order preserved). `TickerConfig` is
  `@dataclass(frozen=True)`, so each element is natively hashable, and its
  recursive `backfill: TickerConfig | None` field is part of its hash/eq - so
  `valid_from`, `valid_to`, `source`, and the full backfill chain are captured
  for free. No custom hashing or serialization.
- A **tuple in `_collect_configs` order** is used deliberately, not a `frozenset`:
  it preserves the exact column ordering of the assembled `PriceData` and can
  never alias two different collection orders onto one cached object. For a sweep
  of one base model the collection order is stable, so hit rate is unaffected; a
  ticker-set sweep changes the configs and correctly misses.

Key completeness (verified against current `fetch`): the only model-derived
inputs to assembly are the collected `TickerConfig`s (all universes + risk_free +
benchmark + inflation), `start_date`, `end_date`, `warmup_periods` (via
`_warmup_start`), and `trading_frequency` (via `_warmup_start`'s frequency
branch). The source registry is fixed for the batch and injected at construction,
so it is not part of the key.

### Read-only sharing is safe
Verified during review: downstream layers (indicators, signals, allocation,
simulation, analytics) treat the `PriceData` frames as read-only - there are no
in-place writes to `prices` / `returns` / `availability` (no `.loc[...] =`, no
`inplace=`, no `ffill`/`fillna` on those attributes). A single memoized
`PriceData` can therefore be shared across runs **without defensive copying**.
This invariant is load-bearing for the change and is asserted by a test (see
Tests). If a future layer needs to mutate a fetched frame, it must copy first;
this is called out in the layer doc.

### Control flow in `fetch`
Compute `all_configs` (already the first step), build `key`, return
`self._pricedata_cache[key]` on hit; otherwise run the existing assembly
unchanged, store the result under `key`, and return it. The logging line that
announces the fetch stays on the miss path so a cache hit is quiet (or logs a
debug-level hit line).

## Implementation
Single tier - the change is localized to `MarketData.fetch` / `__init__`:
1. Add `self._pricedata_cache` in `MarketData.__init__`.
2. In `fetch`, after `all_configs = self._collect_configs(model)`, build `key`,
   check the cache, and either return the hit or fall through to the existing
   assembly and store the result.
3. No changes to the Fetcher, CacheUtil, sources, or any contract.

## Tests
Add to `tests/market_data/test_market_data.py` (shared fixtures in
`tests/conftest.py`; named model constants from `tests/fixtures.py`):
- **Cache hit reuses the object:** two `fetch` calls with the same model return
  the same `PriceData` (identity: `is`), and the underlying assembly runs once
  (assert via a spy/patch on an assembly step, e.g. the Fetcher's `fetch` or
  `_build_price_matrix`, called only on the first `fetch`).
- **Key sensitivity - miss on each determinant:** changing `start_date`,
  `end_date`, `warmup_periods`, `trading_frequency`, or the ticker set
  (add/remove a universe ticker, or change a `valid_from` / `backfill`) produces
  a distinct object and re-runs assembly. One focused test per determinant.
- **Output equivalence:** a memoized second `fetch` yields a `PriceData` equal to
  a freshly assembled one from an uncached `MarketData` (same `prices`,
  `returns`, `availability`, `tickers`, `date_range`); use `np.allclose()` for
  the float frames per testing conventions.
- **Read-only invariant guard:** after `fetch`, the assembled frames are not
  mutated by a downstream `strategy.run` - a regression sentinel that fails if a
  future layer writes in place (snapshot `prices`/`returns` values before and
  after a full run and assert unchanged).

Acceptance criteria:
- Full suite green (`python -m pytest tests/ -v`).
- The two benchmark commands in the issue run correctly and materially faster
  (end-to-end wall-clock is the informal check; not a CI assertion).

## Constraints
- Contained to the Market Data layer; no cross-layer boundary changes, no
  contract changes (`contracts.py` untouched).
- `validate_frequency_compatibility` stays immediately after `market_data.fetch()`
  in the Orchestrator - unaffected by this change.
- xenon complexity gate: `max-absolute B`, cyclomatic complexity <= 10. Keep
  `fetch` under the gate - extract the key construction into a small helper
  (e.g. `_pricedata_key(model, all_configs)`) if adding the branch pushes `fetch`
  over.
- ruff format + ruff check clean; mypy strict clean (the cache dict needs a
  precise key type alias, e.g. a module-level `PriceDataKey`).

## Docs
- Update `docs/layers/market-data.md`: document the per-batch `PriceData` memo,
  its key, the instance-lifetime scope, and the read-only-sharing invariant
  (downstream must copy before mutating a fetched frame).
- No `docs/DECISIONS.md` entry required - this is a contained performance change,
  not an architectural decision. (If Codex judges the read-only-sharing invariant
  worth an ADR, add one rather than editing an existing entry.)

## Files
- `src/tassall/market_data/market_data.py` - cache field + `fetch` memo + key
  helper/type alias.
- `tests/market_data/test_market_data.py` - cache hit/miss, output equivalence,
  read-only guard.
- `docs/layers/market-data.md` - memo behavior + invariant.

## Deferred
- **Approach (b), split assembly:** separate the window-invariant expensive work
  (backfill splice + full price-matrix build - the 5.7s and 3s hotspots) from the
  cheap per-window work (slice + `pct_change`), caching the invariant panel once
  per batch so the splice/build run once regardless of warmup. More effective on
  paper but restructures `fetch`'s windowing (currently entangled inside the
  matrix build). Revisit only if profiling after this change still shows fetch as
  a hotspot.
