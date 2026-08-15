# Parallelize the batch run loop across CPU cores (#162)

**Type:** feat - execute the batch run loop across worker processes instead of serially.
**Files:** `src/tassall/orchestrator.py`, `src/tassall/config.py`, `src/tassall/contracts.py`, `src/tassall/presentation/cli.py`, `src/tassall/market_data/cache.py`, `src/tassall/market_data/market_data.py`, new `src/tassall/logging_setup.py`, plus tests and docs (see Files).
**Branch:** feat/parallel-batch-loop  (this PR closes #162)
**Status:** draft v4 (review #3 folded; awaiting re-review)

Read `docs/AGENTS.md` before touching any code.

---

## Goal

`Orchestrator.run_batch` executes `RunSpec` objects serially at ~180 runs/min.
Each spec is independent and the work is CPU-bound pandas, so the loop is
embarrassingly parallel. Distributing runs across CPU cores gives a near-linear
speedup (roughly 4-8x on a typical machine) on the large sweeps (20-30K
combinations) this project is heading toward. This is the last big performance
lever after #160 (PriceData memoization) and #161 (per-run vectorization), both
landed.

The change is confined to orchestration and the shared cache's write safety. No
pipeline layer's computation is touched, no layer boundary is crossed, and
`validate_frequency_compatibility` stays exactly where it is (inside the per-run
body). Serial and parallel execution must produce equal results (defined
precisely in Acceptance).

---

## Scope

**In**
- Process-based parallel execution of the batch run loop, on a pinned `spawn`
  multiprocessing context.
- A true **cache-only** Fetcher mode driven by a prewarm **outcome manifest**
  (serves `OK` keys, re-raises `FileNotFoundError` for optional-absent keys,
  raises `CacheMissError` otherwise; never fetches/saves), making "workers never
  call a source, never write" a hard, testable invariant that also preserves the
  optional-inflation semantics.
- A parent **prewarm** pass that warms raw cache entries and builds the manifest
  before dispatch, so cache-only workers behave identically to serial.
- Atomic cache writes (`CacheUtil.save`) as defense-in-depth.
- Injecting a single resolved `today` into every worker so open-ended models
  resolve identically.
- A `--workers N` CLI flag and a `[batch] workers` `tassall.toml` key with an
  auto default and a platform-aware cap.
- Extracting the per-`RunSpec` loop body into one reusable unit shared by the
  serial and parallel paths.
- A `run_id` uniqueness fix (submission-index suffix) so per-model workbooks in a
  multi-run batch never collide.

**Out**
- The single-run pipeline itself and the per-run optimizations in #160/#161.
- Parallelizing the `--verify` path (`run_verify` stays serial; `--workers` with
  `--verify` is rejected).
- Parent-side pre-assembly of a shared *PriceData* object seeded into workers
  (distinct from the disk prewarm below; still deferred - see Deferred).
- Queue-based worker log serialization (see Deferred).
- Any automated wall-clock/perf assertion in the test suite.

---

## Design

### The parallelizable region

The current `run_batch` loop body (orchestrator.py ~211-275) does, per spec:
load the model, resolve the source override, apply post-load overrides, execute
via `_execute_loaded_run`, and either append a success `RunSummaryRecord` or a
`_build_failure_record`. Everything **after** the loop -
`compute_batch_scores(summary_records)` (a rank across the whole population),
zipping scores back onto records, and `_finalize_excel_outputs` - stays in the
parent and is untouched. So the parallel unit is exactly the per-`RunSpec` ->
`RunSummaryRecord` mapping.

### Cache process-safety: cache-only workers + parent prewarm + atomic write

The disk cache is not process-safe as written: `Fetcher._get_or_fetch`
(fetcher.py:118-142) is check-then-write - on a miss or a stale entry (with
`force_refresh` off) it still does a live `source.fetch()` + `CacheUtil.save()`
(fetcher.py:135-140) - and `CacheUtil.save` (cache.py:106-127) does
`df.to_csv(cache_path)` straight to the final path. So `force_refresh=False` does
**not** make a worker read-only: concurrent workers on a cold/stale cache could
each live-fetch (different snapshots), partial-read, or clobber the same ticker
CSV - breaking determinism and failure isolation. Three coordinated pieces:

1. **Cache-only Fetcher mode driven by a prewarm outcome manifest (the hard
   invariant).** Add `cache_only: bool` and an `accepted: Mapping[(source,ticker)
   -> Outcome] | None` to `Fetcher` (default `False`/`None`). A bare existence
   check is **not** enough: a stale on-disk file left behind by a *failed* refresh
   would otherwise be accepted, so a parallel run would succeed on stale data
   where serial re-fetches and fails (review #2 finding 1 / review #3 finding 1).
   Instead the parent hands workers an explicit manifest of what prewarm actually
   accepted, keyed by `(source_key, ticker)` with an `Outcome` enum:
   - `OK` - prewarm fetched a fresh entry; `_get_or_fetch` loads and returns the
     disk file **regardless of staleness** (manifest membership is
     time-independent, so an entry that crosses the staleness threshold *during* a
     long sweep is still served - no spurious mid-sweep failure).
   - `FILE_NOT_FOUND` - prewarm's fetch raised `FileNotFoundError`; `_get_or_fetch`
     re-raises `FileNotFoundError`, so `MarketData.fetch`'s existing optional-
     inflation tolerance (market_data.py:175-190) behaves exactly as today
     (tolerated for the inflation reference; fatal for a required ticker).
   - `FAILED` (any other prewarm error) or a **key not in the manifest** -
     `_get_or_fetch` raises `CacheMissError`. `CacheMissError` deliberately does
     **not** subclass `FileNotFoundError`, so it is never swallowed by the
     optional-inflation branch - a failing FRED/other inflation source stays fatal
     exactly as today (review #3 finding 2).

   A worker with `cache_only=True` never calls a source and never writes the
   cache - guaranteed unconditionally, independent of prewarm completeness. This
   replaces the weak `force_refresh=False` guarantee from v2.
2. **Parent prewarm (parallel path only) builds the manifest.** Before dispatch,
   for each spec the **Orchestrator** hydrates the fully effective, post-override
   model via `_load_effective_model` (an Orchestrator helper - the same
   load/override path the worker uses, so enumerated tickers cannot drift) and
   calls `MarketData.prewarm(model, manifest)`. That Market Data method collects
   the model's `TickerConfig`s (reusing `_collect_configs`: traded/universe
   tickers plus risk_free, benchmark, inflation references, with `Fetcher.fetch`
   following backfill chains recursively) and, for each `(source,ticker)` **not
   already in the manifest**, calls the parent's normal (writable) `Fetcher.fetch`
   once, honoring `--force-refresh` exactly once, and records the `Outcome`
   (`OK` / `FILE_NOT_FOUND` / `FAILED`). It warms **raw Fetcher entries only** - it
   does not run the windowing / matrix / mask / returns / coverage assembly of
   `MarketData.fetch(model)`, which would be wasteful across 30K specs (review #3
   finding 4). Deduping via manifest membership bounds live-source calls to one
   attempt per unique key, so even a 30K sweep prewarms a small ticker union once.
   The per-spec hydration (INI load + override apply) is cheap relative to the
   backtest it enables; deduping hydration by ticker-signature is a future
   optimization (Deferred).
   - **Prewarm owns no run-result semantics; the worker is the single
     authoritative record producer.** A spec whose model fails to load/override
     fails identically in the worker (`_run_one_spec` -> failure record). A spec
     whose required data prewarm could not fetch gets `CacheMissError` in the
     cache-only worker (-> failure record) - matching serial, which would also
     fail that run. A spec whose only missing datum is the optional inflation
     reference proceeds without it (via `FILE_NOT_FOUND` -> `FileNotFoundError` ->
     the existing tolerance) - also matching serial. Failure isolation and the
     record taxonomy are therefore unchanged from today, and no worker is ever
     pushed into a live fetch.
3. **Atomic writes (defense-in-depth).** `CacheUtil.save` writes to a
   **uniquely-named** temp file in the destination directory
   (`tempfile.mkstemp(dir=cache_path.parent)`, or
   `f"{cache_path}.{os.getpid()}.{uuid4().hex}.tmp"`), flushes, then
   `os.replace`s it onto the final path (atomic on the same filesystem, Windows
   and POSIX). A `finally` removes the temp file on any failure, so a crashed
   write leaves neither a partial final file nor a stray temp artifact. The
   unique name means two writers never share a temp path. This hardens the
   parent's own prewarm writes and any future writer; cache-only workers never
   reach it.

Serial mode is unchanged: no prewarm, no cache-only mode, `force_refresh` passed
through as today.

### Shared effective-model hydration

Extract the load + override sequence currently inline in the loop body
(`_source_override` -> `ModelStore.load` -> `_post_load_overrides` ->
`_apply_overrides`, orchestrator.py ~222-248) into one helper
`_load_effective_model(spec, config_dir) -> Model`. Both `_run_one_spec` (inside
its try/except, so a hydration error becomes a failure record) and the parent
prewarm call it, so the tickers prewarm enumerates are exactly the tickers the
worker will request - they cannot drift.

**Layer ownership.** `_load_effective_model` is an **Orchestrator** helper (it uses
`ModelStore` + the override helpers - an orchestration concern). `MarketData.prewarm`
accepts an already-effective `Model` (never a `RunSpec`) and calls no
orchestration/model-loading helper; it only warms raw `Fetcher` entries and
records outcomes. The Orchestrator drives the prewarm loop and owns the manifest.

### Worker reconstruction (the picklable boundary) + shared `today`

`Orchestrator.__init__` takes paths and flags, all picklable, but rebuilding a
worker Orchestrator from them alone is **not** sufficient: `ModelStore.__init__`
captures `date.today()` (model_store.py:141) and uses it for open-ended
`end_date` defaults (model_store.py:583). Independent workers (or a worker vs the
parent) could resolve a different "today" across midnight, changing open-ended
models. Fix: resolve `today` once and inject it.

- `Orchestrator.__init__` gains `today: date | None = None`; it stores
  `self._today = today or date.today()` and passes `today=self._today` into its
  `ModelStore`.
- Add a frozen dataclass **`OrchestratorConfig`** to `contracts.py` (per the hard
  rule that all dataclasses live there) carrying the eight construction args,
  `today`, and `cache_only`. It is the typed, picklable carrier across the process
  boundary - avoiding a `dict[str, object]` + `**kwargs` expansion that fails
  strict mypy.
- `Orchestrator.__init__` gains `cache_only: bool = False`, threaded into
  `build_fetcher` -> `Fetcher(cache_only=...)`.
- `Orchestrator` gains `_worker_config() -> OrchestratorConfig` (build the carrier
  from `self`, setting `cache_only=True` for workers) and a `classmethod
  from_config(cfg, *, accepted=None) -> Orchestrator` that constructs explicitly
  (keyword-by-keyword, mypy-clean) and, when `accepted` is given, applies the
  prewarm manifest to the worker's cache-only `Fetcher`. The pool initializer
  calls `Orchestrator.from_config(cfg, accepted=accepted)`; the parent's own
  Orchestrator keeps `cache_only=False` and no manifest.

The worker-local Orchestrator is built once in the initializer and reused for
every task that worker handles, so its `MarketData._pricedata_cache` persists
across tasks - the per-worker memoization from the issue Direction.

Per task across the boundary: `(RunSpec, config_dir, excel_dump, excel_results,
output_dir, run_index, total_runs)` in; `(RunSummaryRecord, list[Path])` out.

### RunSpec picklability contract

`RunSpec.overrides` is `dict[str, Any]` (contracts.py:150). All in-repo producers
are boundary-safe: CLI `--sweep`/`--set` expansion yields strings, ints, floats,
dates, and primitive lists; `run()` yields empty overrides; `run_verify()` yields
dates/floats - no parsed `TickerConfig` leaks (ticker parsing happens inside the
worker via `ModelStore`). The parallel boundary **requires** picklable `RunSpec`s;
this is stated as a documented precondition. A programmatic caller passing a
non-picklable override value would fail at task serialization in the parent (an
infrastructure error that aborts the batch with a clear message; see below) -
acceptable, as it is caller misuse, not a per-run failure. A picklability test
covers representative CLI-built specs; no runtime override validation is added.

### Extracted per-run body

Extract the loop body into:

```
def _run_one_spec(
    self, spec, config_dir, excel_dump, excel_results, output_dir,
    run_index, total_runs,
) -> tuple[RunSummaryRecord, list[Path]]:
```

It owns the existing try/except: it hydrates via `_load_effective_model` then
executes; on success returns `(_build_summary_record(...), written_paths)`; on
**any** per-run `Exception` (model load, override, `CacheMissError` from the
cache-only Fetcher, pipeline, Excel) logs at debug and returns
`(_build_failure_record(config, summary_name, variant, str(e)), written_paths)`.
It never raises for a per-run failure. This is the single source of truth for
per-run execution, called by both paths, and gives failure isolation for free -
including under `executor.map`, which only raises on true process death, not on a
returned failure record. `written_paths` is a local list returned by the method
(no shared mutation). Console rendering moves to the callers (see below).

### run_id uniqueness

`run_id` is `f"{config.name}_Results_{timestamp}"` at second resolution; in a
single-model sweep many runs share `config.name`, so `--excel-dump` /
`--excel-results` workbooks already risk overwriting within a second serially, and
parallelism makes collisions certain. Build it with the 1-based submission index:

```
width = len(str(total_runs))
run_id = f"{config.name}_Results_{timestamp}_{run_index:0{width}d}"
```

`run_id` is a filename/log label only (not a stable external identifier;
`RunContext` documents it and Presentation uses it as the per-run filename stem),
so the suffix is safe. Its docstring/layer-doc contract is updated (see Docs).

### Dispatch: serial vs parallel

`run_batch` gains `workers: int = 1`.

- `workers == 1` -> **serial path** (`_run_batch_serial`): the existing loop
  calling `_run_one_spec`; behaviourally the current code and the deliberate
  force-serial escape hatch. No prewarm.
- `workers > 1` -> **parallel path** (`_run_batch_parallel`): run the prewarm
  pass (building the outcome manifest `accepted`), then a
  `ProcessPoolExecutor(max_workers=workers,
  mp_context=multiprocessing.get_context("spawn"), initializer=_init_worker,
  initargs=(worker_config, log_level, accepted))`, dispatching via
  `executor.map(_run_spec_in_worker, tasks, chunksize=_resolve_chunksize(...))`.
  `Outcome` values and the manifest are small and picklable.

Pinning the **spawn** context makes behaviour identical on Windows and Linux
(both spawn) and means no fork-only assumption is relied on - and it lets Linux CI
exercise the same import-safety Windows requires.

`executor.map` returns results **in submission order**, satisfying deterministic
reassembly directly: `summary_records[i]` corresponds to `specs[i]`, and
`compute_batch_scores` runs over the ordered population unchanged.

`_resolve_chunksize`: `max(1, ceil(len(runs) / (workers * 4)))`. This groups
contiguous specs onto the same worker; because sweeps emit specs in structured
order (universe fixed, `lbp_lengths` varying), contiguous specs usually share a
universe, giving the per-worker cache locality that makes memoization pay off,
while `* 4` keeps load balanced.

### Console rendering (serial and parallel, unified)

Both paths render from the returned record, in the caller:
`print(f"[{k:>width}/{total}] {label}")` per completed run, and `print(f"ERROR
[{label}]: {record.error_msg}")` when `record.failed`. `label` is rebuilt from the
record (`record.model_name` + optional `[record.variant]`).

This is a small, intentional, and now fully-enumerated change to **serial**
console output (accepted by the owner in review #1, extent clarified in review
#2):
- **Timing:** today the progress line prints immediately after load and *before*
  pipeline execution; unified rendering prints it on *completion*. So the line no
  longer previews the currently-running model - it reports the just-finished one.
- **Failed-load line:** today a run whose *load* fails prints `ERROR ...` and
  skips the progress line; unified rendering prints a progress line for every run
  and orders the ERROR line after completion.
- **Label source:** today the progress label uses the hydrated `config.name`;
  unified rendering uses `record.model_name`, which for ambiguous resolved names
  (multi-file expansion / `--all`) is the disambiguated `display_name`
  (e.g. `NAME (file.ini)`). This is a slightly more informative label, not a
  regression.

Records, scores, and order are unaffected. The change is accepted for one uniform
code path (the alternative - printing from inside the per-run body - would
interleave progress lines from inside workers in parallel mode, and would require
threading extra label state back out). A test pins the new unified serial output,
including the ambiguous-name label case.

### Worker-side logging

Under spawn, `main()`'s `basicConfig` does not carry into workers, so per-run
warnings would vanish. The parent captures the effective root level
(`logging.getLogger().getEffectiveLevel()`) and passes it to the initializer,
which calls `configure_logging(level)` in each worker. `log_level` for
`_run_batch_parallel` is this captured value (not a new `run_batch` parameter).

Attribution is best-effort and honestly bounded: Orchestrator-level warnings
(coverage gaps, leading-asset shortfalls) carry `[label]`, but warnings emitted
deeper (Signal, Allocation, Market Data, Analytics, splice code) do not, so
interleaved worker output is not always attributable to a run. This is documented,
not claimed away. A queue-based serializer is deferred.

Shared format without a circular import (orchestrator must not import cli): new
`src/tassall/logging_setup.py`:

```
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s - %(message)s"
LOG_DATEFMT = "%H:%M:%S"
def configure_logging(level) -> None:
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=LOG_DATEFMT)
```

`main()` calls `configure_logging(_resolve_log_level(...))` in place of its inline
`basicConfig` (plain hyphen separator kept; no em-dash).

### Failure and abort taxonomy

- **Per-run failures** (any `Exception` inside `_run_one_spec`, including
  `CacheMissError`): caught, returned as a failure record, never abort the batch -
  matching today's per-model behaviour, in both serial and parallel.
- **Prewarm failures** (per-spec, in the parent): swallowed (logged at debug),
  never abort and never produce a record; the worker is the authoritative
  record producer (see the cache-safety section). They are therefore *not* in
  the abort set.
- **Infrastructure failures** abort the whole batch (they are not per-model and
  cannot become a meaningful record):
  - **Task/result (de)serialization errors** - e.g. a caller submitting a
    non-picklable `RunSpec` (a lambda or local function in `overrides`). The
    pickling error surfaces while **iterating** the lazy `executor.map` result,
    so the guard wraps that iteration and catches
    `(pickle.PicklingError, AttributeError, TypeError)` - Python 3.12 raises
    `AttributeError` for local functions and `PicklingError` for lambdas, not only
    `PicklingError`/`TypeError` - re-raising a clear `RuntimeError` naming the
    picklability precondition. Acceptance test: a `RunSpec` carrying a real lambda
    / local-function override aborts with that message (not a specially crafted
    `PicklingError`-raising object).
  - **Worker startup / unexpected termination** - an initializer exception or a
    worker dying (OOM, segfault) both surface as `BrokenProcessPool`.
    `_run_batch_parallel` catches it and re-raises a `RuntimeError` worded to
    cover *both* causes ("a worker failed to start or terminated unexpectedly -
    possibly resource exhaustion; try a lower --workers"), not asserting resource
    exhaustion specifically. Acceptance test: a worker forced to die (`os._exit`)
    surfaces the translated error, not a raw `BrokenProcessPool`.
  - **Parent-side finalization / executor-construction errors** propagate as-is.
  No serial-fallback retry.

### Config and CLI wiring

**`config.py` / `AppConfig`:**
- `AppConfig` gains `batch_workers: int | None` (`None` = auto); `_DEFAULTS`
  sets `None`.
- `_KNOWN_KEYS`: add `"batch": frozenset({"workers"})`.
- Parsing matches the **existing** convention (correcting the earlier draft):
  a wrong *type* (non-int) raises `AppConfigError`, exactly as other typed keys
  do; a valid int that is out of range (`<= 0`) warns and falls back to `None`
  (auto), mirroring `cache.max_age_hours`. An explicit `1` is valid (force
  serial). Extract this into a `_batch_workers(...)` helper (like `_path_value`)
  so `load_app_config` stays under the CC 10 gate (it is already CC 9).

**`cli.py`:**
- Add `--workers` (`type=int`, `default=None`, `dest="workers"`; help: "Worker
  processes for the batch loop. 1 = serial. Default: CPU count - 1, capped at
  the platform limit.").
- `--workers` combined with `--verify` is rejected via `parser.error` (verify
  runs serial; the flag would have no effect). Add to `_validate_main_args`.
- `_resolve_workers(cli_workers, cfg_workers) -> int` returns `>= 1` with
  precedence CLI > `tassall.toml` > auto (`max(1, (os.cpu_count() or 1) - 1)`),
  then caps at the platform maximum: on Windows `ProcessPoolExecutor` allows at
  most 61 workers, so cap at `min(resolved, 61)` on Windows (an explicit request
  above the cap, or auto on a >62-CPU machine, is capped, not an error). It
  raises `ValueError` on `cli_workers < 1`; the caller maps that to
  `parser.error`, matching existing edge-mapping.
- Pass `workers=_resolve_workers(...)` into `run_batch`; `run_verify` keeps the
  default (`workers=1`).

### Worker-process module functions (spawn-safe)

Module-level in orchestrator.py (importable in a spawned child; never
closures/methods):

```
_WORKER_ORCHESTRATOR: Orchestrator | None = None
def _init_worker(worker_config, log_level, accepted) -> None:
    global _WORKER_ORCHESTRATOR
    configure_logging(log_level)
    # worker_config carries cache_only=True; `accepted` is the prewarm manifest
    _WORKER_ORCHESTRATOR = Orchestrator.from_config(worker_config, accepted=accepted)
def _run_spec_in_worker(task):
    assert _WORKER_ORCHESTRATOR is not None  # set by _init_worker; narrows Optional
    spec, config_dir, excel_dump, excel_results, output_dir, idx, total = task
    return _WORKER_ORCHESTRATOR._run_one_spec(
        spec, config_dir, excel_dump, excel_results, output_dir, idx, total)
```

The `assert` both narrows the `Optional[Orchestrator]` for strict mypy and guards
the (should-be-impossible) case of a task running before the initializer set the
global. Import-safe under spawn (no import-time side effects; CLI entry guarded by
`if __name__ == "__main__"`).

---

## Implementation

Single PR, in this order:

1. `logging_setup.py`; refactor `main()` onto it.
2. Atomic `CacheUtil.save` (unique temp + `os.replace` + `finally` cleanup).
3. `Fetcher` `cache_only` mode + `accepted` manifest + `CacheMissError` (not a
   `FileNotFoundError` subclass): `OK`->read ignoring staleness;
   `FILE_NOT_FOUND`->raise `FileNotFoundError`; `FAILED`/unknown->`CacheMissError`;
   never fetch/save. `Outcome` enum.
4. `OrchestratorConfig` (with `today`, `cache_only`) in contracts.py; `Orchestrator`
   `today` + `cache_only` + `_worker_config` + `from_config`; thread `today` into
   `ModelStore` and `cache_only` into `build_fetcher`.
5. `AppConfig.batch_workers` + `_batch_workers` parse helper.
6. Extract `_load_effective_model`; extract `_run_one_spec` (run_id suffix, no
   shared mutation); `_run_batch_serial` with unified console rendering; verify
   serial parity.
7. `MarketData.prewarm(model, manifest)` (warm raw entries, record outcomes);
   Orchestrator prewarm loop (`_load_effective_model` per spec, accumulate the
   manifest); `_init_worker` (applies `cache_only` + manifest to the worker
   Fetcher) / `_run_spec_in_worker` / `_resolve_chunksize` / `_run_batch_parallel`
   (spawn context, prewarm, cache-only workers, abort taxonomy translation);
   branch `run_batch` on `workers`.
8. `--workers` + `_resolve_workers` (+ platform cap) + `--verify` rejection;
   thread into `run_batch`.
9. Tests, then docs.

---

## Tests

Per `docs/AGENTS.md` -> Testing Conventions (shared fixtures in `conftest.py`;
`configs/test/` models via `tests/fixtures.py`; `np.allclose` for float arrays).

- **`config.py`:** `[batch].workers` valid int -> set; absent -> `None`; non-int
  -> `AppConfigError`; `<= 0` -> warn + `None`; unknown key under `[batch]`
  warned; `[batch]` section recognised.
- **`_resolve_workers`:** precedence CLI > toml > auto; `< 1` -> `ValueError` ->
  `parser.error`; platform cap applied (assert Windows path caps at 61 by
  parametrizing/monkeypatching the platform check); auto floors at 1.
- **`--workers` + `--verify`:** rejected by `parser.error`.
- **Atomic save:** on a simulated mid-write failure, an existing destination is
  left intact, no `.tmp` artifact remains, and a successful save replaces the
  destination via `os.replace`; two concurrent-style saves use distinct temp
  names (no shared `.tmp` path).
- **Cache-only mode (manifest-driven):** a `Fetcher(cache_only=True, accepted=...)`
  (a) serves an `OK` entry even when the on-disk file is **stale** (no re-fetch);
  (b) on a `FILE_NOT_FOUND` key raises `FileNotFoundError`; (c) on a `FAILED` key
  and on a key **absent from the manifest** raises `CacheMissError` (which is
  **not** a `FileNotFoundError`); (d) never calls the source or `CacheUtil.save`
  in any case (assert via a source spy / patched `save`).
- **Stale-after-failed-refresh (review #3 finding 1):** a stale on-disk entry
  whose prewarm refresh **fails** is recorded `FAILED`, so the cache-only worker
  raises `CacheMissError` and the run **fails** - matching serial, which
  re-fetches and fails - rather than silently succeeding on stale data.
- **Optional-inflation semantics (review #3 finding 2):** with inflation the only
  missing datum, (a) an **absent optional CUSTOM inflation file** ->
  `FILE_NOT_FOUND` -> `FileNotFoundError` -> the run proceeds without inflation
  (real metrics unavailable), exactly as serial; (b) a **failing inflation source**
  (non-`FileNotFoundError`) -> `FAILED` -> `CacheMissError` -> the run **fails**,
  exactly as serial.
- **Prewarm coverage:** with a source spy, a prewarm pass over specs carrying a
  **source override** and **ticker overrides** warms the effective universe plus
  **risk-free, benchmark, inflation, and recursive backfill** tickers (raw entries
  only, no assembly), records the manifest, and dedupes to one source call per key;
  a cache-only worker over the same specs then makes **zero** source/`save` calls.
- **Prewarm failure isolation:** a spec whose load/override fails, and a spec whose
  required data cannot be prewarmed (-> worker `CacheMissError`), each still yield a
  failure record and do not abort the batch, under `workers=2`.
- **Non-picklable task:** a `RunSpec` carrying a real **lambda / local-function**
  override submitted to the parallel path aborts with the clear
  picklability-precondition `RuntimeError` (raised while iterating `executor.map`).
- **`today` injection:** two Orchestrators built `from_config` with a fixed
  `today` resolve an open-ended model's `end_date` to that date, independent of
  the wall clock.
- **Serial parity (regression):** `run_batch(workers=1)` yields the same records,
  scores, and order as before the refactor; the unified serial console output is
  asserted (progress line per run; `ERROR` on failed record).
- **Parallel == serial (key acceptance):** see Acceptance below. A single real
  `ProcessPoolExecutor` run on an explicit **spawn** context over 2-3
  self-contained models, asserting field-wise NaN-aware record equality, equal
  scores, equal order vs `workers=1`.
- **Failure isolation:** a batch with one failing spec yields a failure record and
  completes, under `workers=1` and `workers=2`.
- **BrokenProcessPool translation:** a worker forced to die (`os._exit`) surfaces
  the clear `RuntimeError`, not a raw `BrokenProcessPool`.
- **run_id uniqueness:** two same-model runs with `excel_results` write two
  distinct workbook paths.
- **Picklability:** `pickle.dumps` round-trips a representative task tuple, a
  sweep-built `RunSpec`, and an `OrchestratorConfig`.
- **Extracted body unit:** `_run_one_spec` returns `(record, paths)` for a success
  and a caught failure without raising (direct on an Orchestrator, no pool).
- **Worker logging:** with the pool initializer at a WARNING level, a run that
  emits a coverage-gap warning produces worker log output (captured via a spawn
  run writing to a file/stream), confirming warnings survive spawn.

**Self-contained test data (spawn/CI):** the real-pool and worker-logging tests
use a committed test model backed by **CUSTOM** committed data (no PV/gitignored
data, no credential-dependent default source), so they run on clean Linux CI.
Add the model INI under `configs/test/` and its constant to `tests/fixtures.py`
per conventions. Tests construct `ProcessPoolExecutor` with
`mp_context=get_context("spawn")` so Linux exercises Windows-style import safety.
Keep real-pool tests minimal (spawn is slow).

No automated wall-clock assertion; before/after speedup is measured manually with
the issue's two benchmark sweeps.

## Acceptance

Under identical immutable input data (same disk cache snapshot, same injected
`today`), a parallel run (`workers=2`) and a serial run (`workers=1`) over the
same specs produce:
- the same **ordering** of `summary_records` (submission order);
- **field-wise, NaN-aware equality** of each `RunSummaryRecord`, excluding
  inherently run-scoped fields that legitimately differ (the timestamp embedded in
  `run_id` / `RunContext` and any XLSX file bytes are out of scope of the equality
  claim);
- equal composite `score` values.

"Byte-identical outputs" is explicitly **not** the bar (wall-clock-stamped
`run_id`/`RunContext` and non-deterministic XLSX bytes differ by construction).

---

## Constraints

- Xenon gate: max-absolute **B**, cyclomatic complexity **<= 10**. Keep
  `load_app_config` under budget by extracting `_batch_workers`; keep `run_batch`
  and each of `_run_batch_serial` / `_run_batch_parallel` / `_run_one_spec` within
  B.
- No layer boundary crossed; `validate_frequency_compatibility` stays inside the
  per-run body, unchanged. The only Market Data changes are cache write atomicity,
  a `cache_only` read mode + `CacheMissError`, and a disk-prewarm helper - no
  computation moves.
- Cache-only workers are the hard read-only invariant (never call a source, never
  write); prewarm completeness only affects whether runs succeed, not write
  safety.
- Worker entry points (`_init_worker`, `_run_spec_in_worker`) stay module-level
  and import-safe for spawn - never methods or closures; `_run_spec_in_worker`
  asserts the initialized global. Product code pins the `spawn` mp-context.
- Nothing large crosses the boundary: `OrchestratorConfig` (paths/flags/`today`/
  `cache_only`) + the small prewarm manifest via `initargs`, and `RunSpec` per
  task in; `(RunSummaryRecord, list[Path])` out. `RunSpec`s must be picklable
  (documented precondition).
- Parallel and serial results equal per Acceptance.
- Run the full local CI gate set before pushing (`docs/AGENTS.md`).
- Plain hyphens, no em-dashes, in code/logs/docs.

---

## Docs

Update on close:
- **`docs/DECISIONS.md`** - new dated entry: process-based batch parallelism on a
  pinned spawn context; per-worker Orchestrator via pool initializer with
  persistent `_pricedata_cache`; parent disk-prewarm + read-only workers + atomic
  cache write for process-safety; single injected `today`; `executor.map`
  submission-order determinism; infrastructure-vs-per-run abort taxonomy;
  `run_id` submission-index suffix.
- **`docs/ARCHITECTURE.md`** - orchestration section: serial vs parallel batch
  execution and the worker boundary.
- **`docs/layers/market-data.md`** - atomic cache write, the `cache_only` read
  mode + prewarm outcome manifest (`OK` / `FILE_NOT_FOUND` / `FAILED`) +
  `CacheMissError` semantics (and why it is not a `FileNotFoundError`), and the
  disk-prewarm contract.
- **`docs/layers/presentation.md`** - `run_id` filename-stem contract now carries
  the submission-index suffix (presentation.md:86).
- **`src/tassall/contracts.py`** - `RunContext` docstring: `run_id` format now
  includes the submission-index suffix.
- **`docs/USAGE.md`** - `--workers`, `[batch].workers`, `--workers 1` as force
  serial, and the `--workers` + `--verify` rejection.
- Guardrail refresh if a new always-true invariant emerges (spawn-safety of
  worker entry points; workers are read-only against the disk cache).

---

## Files

- `src/tassall/logging_setup.py` (new).
- `src/tassall/config.py` - `[batch].workers` + `_batch_workers` helper.
- `src/tassall/contracts.py` - `AppConfig.batch_workers`; `OrchestratorConfig`
  (with `today`, `cache_only`); `RunContext` docstring.
- `src/tassall/market_data/cache.py` - atomic `save` (unique temp + `os.replace`
  + cleanup).
- `src/tassall/market_data/fetcher.py` - `cache_only` mode + `accepted` manifest;
  `Outcome` enum; `CacheMissError` (not a `FileNotFoundError` subclass; location
  per the layer's error conventions).
- `src/tassall/market_data/market_data.py` - `prewarm(model, manifest)` (warm raw
  entries, record outcomes; reuse `_collect_configs`).
- `src/tassall/orchestrator.py` - `today` + `cache_only`, `OrchestratorConfig`
  carrier (`_worker_config` / `from_config`), `_load_effective_model`,
  `_run_one_spec`, `_run_batch_serial`, `_run_batch_parallel`, `_init_worker`,
  `_run_spec_in_worker`, `_resolve_chunksize`, `run_batch(workers=...)`, run_id
  suffix, unified console rendering.
- `src/tassall/presentation/cli.py` - `--workers`, `_resolve_workers`,
  `--verify` rejection, `configure_logging`, thread `workers`.
- `configs/test/` + `tests/fixtures.py` - self-contained CUSTOM-data test model.
- `tests/` - config, CLI, cache-atomicity, today-injection, orchestrator
  serial/parallel/failure/BrokenProcessPool/determinism/run_id/picklability/
  worker-logging tests.
- `docs/DECISIONS.md`, `docs/ARCHITECTURE.md`, `docs/layers/market-data.md`,
  `docs/layers/presentation.md`, `docs/USAGE.md`.

---

## Deferred

- Parent-side pre-assembly of a shared *PriceData* object seeded into workers via
  `initializer` (issue Q6): pursue only if the benchmark sweeps show disk reads
  dominate even after prewarm.
- Deduping prewarm's per-spec model hydration by ticker-signature (only hydrate
  once per distinct ticker-affecting override set), if the 30K-load prewarm cost
  ever shows up against the backtest work.
- Queue-based worker log serialization (QueueHandler -> QueueListener) to remove
  interleaving and make every warning attributable.
- Parallelizing the `--verify` path (small, determinism-sensitive batches).
