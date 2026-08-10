# Memoize assembled PriceData across a batch run (#160)

**Type:** mod - add an in-memory memo so `MarketData.fetch` reuses an assembled
`PriceData` across runs within a single batch instead of rebuilding it every time.
**Files:** `src/tassall/market_data/market_data.py`, `src/tassall/orchestrator.py`,
`tests/market_data/test_market_data.py`, `docs/layers/market-data.md`,
`docs/ARCHITECTURE.md`, `docs/DECISIONS.md`
**Branch:** mod/pricedata-batch-memo  (this PR closes #160)
**Status:** draft v2 (review #1 folded); awaiting re-review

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
scan, ffills, and recomputes `pct_change` on every run. When the fetch inputs
repeat across runs, the resulting `PriceData` is identical, so it can be assembled
once and reused.

This change memoizes the assembled `PriceData` for the life of a batch so runs
with identical fetch inputs reuse one object. The win applies to sweep dimensions
that do not change the fetch inputs (weights, weighting, possession mode,
thresholds) and to the window collapse on pure length sweeps; sweeps that vary the
ticker set legitimately assemble per distinct set (see Acceptance for concrete
per-benchmark expectations).

## Scope
In scope:
- An in-memory per-result memo of the assembled `PriceData`, held on the
  `MarketData` instance and cleared at each batch boundary.
- A one-line batch-boundary reset in `Orchestrator.run_batch`.
- Recording the read-only-sharing rule as an explicit cross-layer invariant
  (ARCHITECTURE + DECISIONS).

Out of scope:
- Approach (b) "split assembly" (see Deferred).
- Cache eviction / size cap (see Deferred - memory is justified, not bounded).
- The on-disk raw-CSV cache and the Fetcher's `_session_cache` of raw ticker
  frames (both already effective) - unchanged.
- Batch parallelization (tracked in #162).

## Design

### Where the memo lives, and its lifetime
Add a dict field to `MarketData`, populated and read inside `fetch`:

```python
self._pricedata_cache: dict[PriceDataKey, PriceData] = {}
```

`MarketData` is orchestrator-lifetime, not batch-lifetime (it is built once in
`Orchestrator.__init__`, and `run_batch` is independently callable), so the memo
must be **cleared explicitly at each batch boundary**. `MarketData` exposes:

```python
def reset_batch_cache(self) -> None:
    self._pricedata_cache.clear()
```

`Orchestrator.run_batch` calls `self.market_data.reset_batch_cache()` at the top
(before the run loop). This makes the cache genuinely per-batch: two successive
`run_batch` calls on one orchestrator never share entries. (`Orchestrator.run` is
a thin wrapper over `run_batch`, so it is covered too.)

Relationship to `--force-refresh`: that flag governs source freshness at the
Fetcher (bypassing the disk cache on live fetch); it is orthogonal to this memo.
Within one batch the first assembly already reflects whatever the Fetcher
returned, and the per-batch reset prevents any cross-batch staleness, so no
special `--force-refresh` handling is needed.

### The cache key - role-separated, recursively immutable
The key must (a) be hashable and (b) capture every model input that affects
assembly, including ticker **roles** - because `_check_coverage` only checks
universe tickers and the inflation fallback depends on the inflation role, two
models can flatten to the same `all_configs` set yet produce different
`coverage_gaps` or different required-ticker error behavior. Keying on the
flattened set would let a cache hit return the wrong coverage result or suppress a
`DataCoverageError` / required-ticker `FileNotFoundError`.

`TickerConfig` is a plain `@dataclass` (not frozen), so the objects are not
hashable and cannot be placed in a tuple key directly. Build a recursively
immutable **structural** key inside Market Data instead - no change to
`contracts.py`:

```python
PriceDataKey = tuple[object, ...]  # precise alias defined in the module

def _config_key(c: TickerConfig) -> tuple[object, ...]:
    return (
        c.ticker,
        c.source,
        c.valid_from,
        c.valid_to,
        _config_key(c.backfill) if c.backfill is not None else None,
    )

def _pricedata_key(model: Model) -> PriceDataKey:
    role = lambda configs: tuple(_config_key(c) for c in configs)
    return (
        role(model.tickers),
        role(model.possession_tickers),
        role(model.offensive_tickers),
        role(model.defensive_tickers),
        _config_key(model.risk_free_ticker),
        _config_key(model.benchmark_ticker),
        _config_key(model.inflation_ticker),
        model.start_date,
        model.end_date,
        model.warmup_periods,
        model.trading_frequency,
    )
```

- Each element bottoms out in `str` / `date` / `None`, so the whole key is
  hashable; the recursion captures the full backfill chain.
- Roles are kept **separate and ordered per role** (not flattened, not a set), so
  role reassignments that preserve the union still key distinctly, and column
  ordering can never alias. Intra-role duplicates key distinctly too (a harmless
  conservative miss).
- Completeness (verified against current `fetch`): the model-derived inputs to
  assembly are exactly the seven role fields plus `start_date`, `end_date`,
  `warmup_periods` (via `_warmup_start`), and `trading_frequency` (via
  `_warmup_start`'s frequency branch). Source routing is baked into each
  `TickerConfig.source`; the source registry is fixed for the batch and injected
  at construction, so neither is part of the key.

### Read-only sharing is safe (and is a cross-layer invariant)
Verified during review: downstream layers (indicators, simulation) derive new
frames; signals/allocation do not receive `PriceData`; analytics selects derived
objects rather than writing into the source. There are no in-place writes to the
`PriceData` frames or metadata containers. A single memoized `PriceData` can
therefore be shared across runs **without defensive copying**.

Because this obligation binds every consumer, it is recorded as an explicit
**cross-layer invariant** (see Docs), not left implicit: *consumers treat
`PriceData` as read-only; a layer that needs to mutate a fetched frame must copy
it first.* This is load-bearing for the memo and is guarded by a test.

### Control flow in `fetch`
Compute `all_configs` as today, compute `key = _pricedata_key(model)`, and return
`self._pricedata_cache[key]` on a hit. On a miss, run the existing assembly
unchanged; **store into the cache only after the assembly completes successfully**
(the store sits at the end, just before `return`), so an assembly that raises
(`DataCoverageError`, a required-ticker `FileNotFoundError`, etc.) leaves no
partial entry. The existing fetch log line stays on the miss path; a hit may log a
debug-level line.

## Implementation
Single tier - localized:
1. `MarketData.__init__`: add `self._pricedata_cache`.
2. `MarketData`: add `reset_batch_cache()`; add module-level `_config_key`,
   `_pricedata_key`, and the `PriceDataKey` alias.
3. `MarketData.fetch`: after `all_configs = self._collect_configs(model)`, build
   the key, return on hit, else assemble and store on success.
4. `Orchestrator.run_batch`: call `self.market_data.reset_batch_cache()` at the
   top, before the loop.
5. No changes to the Fetcher, CacheUtil, sources, or any contract.

## Tests
Add to `tests/market_data/test_market_data.py` (shared fixtures in
`tests/conftest.py`; named model constants from `tests/fixtures.py`; inject NaN by
label; `np.allclose(..., equal_nan=True)` for float frames).

- **Hit reuses the object, assembles once:** two `fetch` calls with the same model
  return the same `PriceData` (identity `is`), and an assembly step (spy/patch on
  `_build_price_matrix` or the Fetcher's `fetch`) runs only on the first call.
- **Key sensitivity - miss on each determinant:** one focused test per determinant
  changes `start_date`, `end_date`, `warmup_periods`, `trading_frequency`, a
  universe-ticker membership, a `valid_from`, a `backfill`, and each of
  `risk_free` / `benchmark` / `inflation` - each yields a distinct object and
  re-assembles.
- **Role-collision regression (#2):** two models whose flattened `all_configs`
  are identical but whose role assignments differ (e.g. universe `[A,B]` + refs
  `(C,D,C)` vs universe `[A]` + refs `(B,C,D)`) key distinctly and produce their
  own (different) `coverage_gaps`; a hit from one never serves the other.
- **Full-contract output equivalence (#5):** a memoized second `fetch` yields a
  `PriceData` equal to one freshly assembled from an uncached `MarketData` across
  **all** fields - `prices`, `returns`, `availability`, `source_tickers` (float
  frames via `allclose(equal_nan=True)`), and `tickers`, `date_range`,
  `source_frequencies`, `observation_bounds`, `coverage_gaps` (exact equality).
- **Read-only invariant guard (#4):** run a full **TAA** pipeline **plus
  analytics** (not just `strategy.run`, which stops at simulation; a TAA model
  also exercises indicators/signals/allocation that a buy-and-hold path skips).
  Snapshot every `PriceData` frame and every mutable metadata container
  (`prices`, `returns`, `availability`, `source_tickers`, `coverage_gaps`,
  `source_frequencies`, `observation_bounds`, `tickers`) before and after; assert
  all unchanged. Presentation is included when enabled.
- **Error / fallback cache criteria (#6):** an assembly that raises
  `DataCoverageError` inserts no entry (a subsequent `fetch` re-assembles); a
  required-ticker `FileNotFoundError` inserts no entry; an optional missing
  inflation ticker (nonfatal) caches and hits on repeat; toggling whether the
  inflation ticker is independently required (present in another role vs not)
  produces a miss.

Acceptance criteria:
- Full suite green (`python -m pytest tests/ -v`), ruff format + ruff check clean,
  mypy strict clean, xenon within gate.
- **Assembly-count acceptance (measurable):**
  - `tassall adm --set "start_date=1975-01-01" --set "end_date=2026-07-31" --sweep "lbp_lengths=EV([1-12] [1-12] [1-12])"`
    - 220 runs; pure length sweep, so keys differ only by `warmup_periods =
      max(lengths)`, which takes 10 distinct values (3..12) -> **10 assemblies**,
      210 cache hits.
  - `tassall tdm --set "start_date=1970-01-01" --set "end_date=2026-07-31" --sweep "possession_tickers={,SPY}" --sweep "defensive_tickers=EV(BND RISKFREE)" --sweep "lbp_lengths=EV([1-12])"`
    - 72 runs; varies possession/defensive **ticker roles** as well as length, so
      every combination is a distinct key -> **~72 assemblies, ~0 memo benefit**.
      This sweep is a ticker/length sweep and is really a demonstrator for #161 /
      #162, not this change. Recorded here for honesty, not as a speedup target.
- Wall-clock is retained only as an informal observation; the assembly counts
  above are the objective check (assert via an assembly-step call counter).

## Constraints
- Market-Data-centric; the only cross-layer touch is the one-line reset in
  `Orchestrator.run_batch` and the documented read-only invariant. No contract
  changes (`contracts.py` untouched); `TickerConfig` stays a plain dataclass.
- The Orchestrator ordering `market_data.fetch()` -> `_log_coverage_gaps()` ->
  `validate_frequency_compatibility()` is unchanged. (Validation runs after
  coverage logging, not literally immediately after `fetch`; do not move it.)
- xenon complexity gate: `max-absolute B`, cyclomatic complexity <= 10. Keep
  `fetch` under the gate by extracting key construction into `_pricedata_key` /
  `_config_key` (module-level helpers).
- ruff format + ruff check clean; mypy strict clean (define the `PriceDataKey`
  alias precisely).

## Docs
- `docs/layers/market-data.md`: document the per-batch `PriceData` memo, the
  role-separated structural key, the batch-boundary reset, the store-on-success
  rule, and the read-only-sharing invariant.
- `docs/ARCHITECTURE.md` -> Cross-Layer Invariants: add "consumers treat
  `PriceData` as read-only; a layer that must mutate a fetched frame copies it
  first."
- `docs/DECISIONS.md`: add a dated addendum recording the memo and the read-only
  invariant it relies on (append; never edit prior entries).

## Files
- `src/tassall/market_data/market_data.py` - cache field, `reset_batch_cache`,
  `_config_key` / `_pricedata_key` / `PriceDataKey`, `fetch` memo.
- `src/tassall/orchestrator.py` - `run_batch` batch-boundary reset.
- `tests/market_data/test_market_data.py` - hit/miss, role-collision, full
  equivalence, read-only guard, error/fallback.
- `docs/layers/market-data.md`, `docs/ARCHITECTURE.md`, `docs/DECISIONS.md`.

## Deferred
- **Approach (b), split assembly:** separate the window-invariant expensive work
  (backfill splice + full price-matrix build - the 5.7s and 3s hotspots) from the
  cheap per-window work (slice + `pct_change`), caching the invariant panel once
  per batch so the splice/build run once regardless of warmup. More effective but
  restructures `fetch`'s windowing. Revisit only if profiling after this change
  still shows fetch as a hotspot.
- **Cache eviction / size cap:** the per-batch cache holds
  (distinct role-sets x distinct windows) `PriceData` objects, each up to ~4
  DataFrames plus metadata sized [dates x tickers]. For monthly-decade x handful-
  of-tickers sweeps this is KB-scale; for daily x many-tickers x decades it is
  MB-scale; a pathological wide multi-ticker EV x multi-window sweep could reach
  many hundreds of entries. This is acceptable for current workloads, so no
  eviction is built now. A simple size cap / LRU is the deferred safety valve if a
  real memory problem appears.
