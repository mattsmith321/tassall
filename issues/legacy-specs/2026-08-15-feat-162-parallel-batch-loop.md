# Parallelize the batch run loop across CPU cores (#162)

**Type:** feat - execute the batch run loop across worker processes instead of serially.
**Files:** `src/tassall/orchestrator.py`, `src/tassall/config.py`, `src/tassall/contracts.py`, `src/tassall/presentation/cli.py`, `src/tassall/market_data/cache.py`, `src/tassall/market_data/fetcher.py`, `src/tassall/market_data/market_data.py`, new `src/tassall/logging_setup.py`, plus tests and docs (see Files).
**Branch:** feat/parallel-batch-loop  (this PR closes #162)
**Status:** GO v9 (approved for implementation; review #8 clean)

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

The change is confined to orchestration and the shared cache's concurrency
safety. No pipeline layer's computation is touched, no layer boundary is crossed,
and `validate_frequency_compatibility` stays exactly where it is (inside the
per-run body). Serial and parallel execution must produce equal results (defined
precisely in Acceptance).

---

## Scope

**In**
- Process-based parallel execution of the batch run loop, on a pinned `spawn`
  multiprocessing context.
- A **cross-process write lock** (single-flight) that makes the shared disk cache
  safe under concurrent workers: workers run the normal fetch path, but the
  cold/stale fetch-and-save critical section is serialized and double-checked, so
  each `(source, ticker)` is populated in the cache at most once per batch (a fetch
  whose save fails records no successful population and may be retried).
- **Atomic cache writes** (`CacheUtil.save`) so lock-free reads never see a
  partial file.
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
  (still deferred - see Deferred).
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

### Cache concurrency-safety: cross-process write lock + atomic writes

The disk cache is not process-safe as written: `Fetcher._fetch_one`
(fetcher.py:100-142) is check-then-write - on a miss or a stale entry (with
`force_refresh` off) it does a live `source.fetch()` + `CacheUtil.save()`
(fetcher.py:135-140) - and `CacheUtil.save` (cache.py:106-127) does
`df.to_csv(cache_path)` straight to the final path. Concurrent workers on a
cold/stale cache could each live-fetch, partial-read, or clobber the same ticker
CSV.

The chosen fix keeps workers on the **normal, writable fetch path** (identical to
serial) and makes concurrent writes safe with a **single-flight write lock** plus
atomic writes. Because workers run the same code as serial, every fetch-layer
semantic - backfill-chain recursion, real source exceptions and their messages,
`source.frequency_for`, the optional-inflation tolerance in `MarketData.fetch`
(market_data.py:175-190) - behaves exactly as serial, with no shadow state to
mirror it. (This supersedes the cache-only / prewarm-manifest design of spec v2-v4,
which was replaced because it accreted state to mirror serial semantics across the
boundary and could not fully decouple workers from sources anyway - `frequency_for`
reads the underlying CUSTOM file even on a disk-cache hit, custom_source.py:84-98.)

Three pieces:

1. **Cross-process write lock (single-flight).** `Fetcher` gains an optional
   `write_lock` (a `Manager`-backed lock - the cross-process analogue of an
   in-process mutex; a single-process `threading.Lock` would not coordinate
   separate worker processes). A raw `mp_context.Lock()` could also be passed
   through `ProcessPoolExecutor` `initargs` under spawn, but a single `Manager` is
   used to own both the lock and the `force_refresh` dict (below) uniformly, rather
   than mixing a raw lock with a Manager dict. The guarding is added to the existing
   `_fetch_one` (the method that holds the session -> disk -> live-fetch logic;
   `fetch` stays the recursive backfill wrapper above it). The **read** fast path is
   unchanged and lock-free: session cache, then a fresh disk entry, are returned
   without acquiring the lock (atomic writes, below, guarantee a reader sees either
   the complete old file or the complete new file, never a torn one). Only the
   **write** path (cold, stale, or `force_refresh`) acquires the lock, and inside it
   **re-checks** the cache (double-checked locking): if another worker populated the
   entry in the meantime, this worker reads it instead of re-fetching. So the first
   worker to need a cold `(source, ticker)` populates it under the lock and every
   other worker reuses the written entry - one shared snapshot, matching serial. On
   a warm cache (the common case for repeated sweeps) no worker takes the lock at
   all.
   - **Single-flight is over successful cache *population*, not source attempts.**
     The guarantee is "at most one successful fetch-and-save per key per batch." A
     `source.fetch()` failure, **or a successful fetch whose `CacheUtil.save()`
     then fails**, records no successful replacement/population and no refreshed-key
     marker (a prior stale/force-refresh file may remain on disk), so a later run
     that needs the same key re-attempts (and may successfully fetch again) -
     exactly serial's per-run retry behaviour. Source attempts, and even successful source returns whose
     save fails, may repeat; only a completed cache population is single-flight.
   - **Infrastructure-error wrapping is narrowly scoped.** `source.fetch()` and
     `CacheUtil.save()` run *while the lock is held*, but their exceptions must
     stay ordinary per-run failures (a Tiingo network blip is not a batch abort).
     So only the **`Manager` coordination operations** are wrapped into
     `BatchInfrastructureError`: `write_lock.acquire()` / `.release()` and the
     `refreshed_keys` proxy reads/writes. Concretely, those calls are wrapped to
     catch `(OSError, EOFError, multiprocessing.managers.RemoteError)` and re-raise
     `BatchInfrastructureError`. `OSError` (not just `ConnectionError`) is required
     because a proxy reconnecting to a dead manager can raise `FileNotFoundError`
     (a missing Unix socket / Windows named pipe) or other `OSError` -
     `ConnectionError`/`BrokenPipeError` are `OSError` subclasses and thus covered.
     This also matters because an unwrapped `FileNotFoundError` bubbling up could be
     mistaken by `MarketData.fetch` for optional-missing inflation data. Because the
     wrapper is scoped to the coordination ops only, catching broad `OSError` there
     is safe; the `source.fetch()` / `save()` calls are **not** inside that wrapper,
     so a source-raised exception stays on the **ordinary data path** - normally a
     per-run failure record, or, for an optional-inflation `FileNotFoundError`, the
     existing tolerance in `MarketData.fetch` (market_data.py:175-190) - never a
     batch abort. `BatchInfrastructureError` is defined in the `market_data`
     package (a `fetcher.py` or sibling exceptions module) and re-exported;
     `orchestrator` imports it (cycle-free, since orchestrator already imports from
     `tassall.market_data`).
2. **`force_refresh` single-flight.** `force_refresh` bypasses the disk check, so
   without coordination every worker would re-fetch every key (hammering the data
   source - the exact anti-pattern this avoids). `Fetcher` gains an optional
   `refreshed_keys` shared **dict used as a set** (`Manager().dict()`, keyed by
   `(source, ticker)` -> `True`; Python 3.12's `SyncManager` exposes `dict`/`list`
   but **not** `set`, so a dict-backed set is used, typed as
   `MutableMapping[tuple[str, str], bool]`), engaged only when `force_refresh` is
   on. Inside the write lock: if the key is already present, the worker reads the
   just-written fresh entry instead of re-fetching; otherwise it fetches, saves,
   and records the key. This reproduces serial `force_refresh`, which fetches each
   key once (via the persistent session cache) then reuses it - one refresh per key
   per batch, one snapshot.
3. **Atomic writes (enables lock-free reads).** `CacheUtil.save` writes to a
   **uniquely-named** temp file in the destination directory
   (`tempfile.mkstemp(dir=cache_path.parent)`, or
   `f"{cache_path}.{os.getpid()}.{uuid4().hex}.tmp"`), flushes, then `os.replace`s
   it onto the final path (atomic on the same filesystem, Windows and POSIX). A
   `finally` removes the temp file on any failure, so a crashed write leaves
   neither a partial final file nor a stray temp artifact, and the unique name
   means two writers never share a temp path. This is what makes the read fast
   path safe without the lock.

Serial mode is unchanged: no lock, no shared set (`write_lock=None`,
`refreshed_keys=None`), `force_refresh` passed through as today.

**Contract scope: one batch invocation.** The single-flight and parity guarantees
are scoped to a **single `run_batch()` call** - which is the CLI reality (one
batch per process invocation). A subtlety across *repeated* batches on a *reused*
Orchestrator: serial reuses one `Fetcher`, whose `_session_cache` persists across
`run_batch()` calls (`reset_batch_cache()` clears only assembled `PriceData`), so
a second serial batch does not re-fetch; parallel spins up fresh workers and a
fresh shared set per batch, so a second parallel batch *does* re-fetch. This only
diverges for programmatic multi-batch reuse of one Orchestrator with
`force_refresh`; it never arises via the CLI. The equality contract therefore
covers a single batch; the caveat is documented and not engineered away (changing
serial's cross-batch session-cache lifetime is out of scope).

**One documented, out-of-contract edge.** In a batch running longer than
`cache_max_age_hours`, a key can be re-fetched once **per staleness crossing** (not
necessarily only once for the whole batch) - each time its disk entry ages past
the threshold and a worker that has not itself fetched it encounters it - while
workers that already hold the key in their own `_session_cache` keep the older
snapshot. Serial, using its persistent session cache, does not re-check staleness
mid-batch. This mutable-source divergence is outside the equality contract (which
stipulates identical immutable input data) and, if the source data changed, simply
uses newer data. It is documented rather than engineered away, to avoid per-read
shared state on the hot path.

### Worker reconstruction (the picklable boundary) + shared `today`

`Orchestrator.__init__` takes paths and flags, all picklable, but rebuilding a
worker Orchestrator from them alone is **not** sufficient: `ModelStore.__init__`
captures `date.today()` (model_store.py:141) and uses it for open-ended
`end_date` defaults (model_store.py:583). Independent workers (or a worker vs the
parent) could resolve a different "today" across midnight, changing open-ended
models. Resolve `today` once and inject it.

- `Orchestrator.__init__` gains `today: date | None = None`; it stores
  `self._today = today or date.today()` and passes `today=self._today` into its
  `ModelStore`.
- Add a frozen dataclass **`OrchestratorConfig`** to `contracts.py` (per the hard
  rule that all dataclasses live there) carrying the eight construction args plus
  `today`. It is the typed, picklable carrier across the process boundary -
  avoiding a `dict[str, object]` + `**kwargs` expansion that fails strict mypy.
- `Orchestrator` gains `_worker_config() -> OrchestratorConfig` (build the carrier
  from `self`) and a `classmethod from_config(cfg) -> Orchestrator` that
  constructs explicitly (keyword-by-keyword, mypy-clean). The pool initializer
  calls `Orchestrator.from_config(cfg)`.
- The batch-runtime write-coordination objects (the lock and, when
  `force_refresh` is on, the shared set) are **not** part of the static
  `OrchestratorConfig`. The initializer injects them into the worker's Fetcher via
  a typed passthrough `MarketData.set_write_coordination(write_lock,
  refreshed_keys)` -> `Fetcher.set_write_coordination(...)` (a public setter, not
  a private reach-through into `MarketData._fetcher`).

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
this is a documented precondition. A programmatic caller passing a non-picklable
override value fails at task serialization in the parent (an infrastructure error
that aborts the batch with a clear message; see below). A picklability test covers
representative CLI-built specs; no runtime override validation is added.

### Extracted per-run body

Extract the loop body into:

```
def _run_one_spec(
    self, spec, config_dir, excel_dump, excel_results, output_dir,
    run_index, total_runs,
) -> tuple[RunSummaryRecord, list[Path]]:
```

It owns the existing try/except (load, override, execute): on success returns
`(_build_summary_record(...), written_paths)`; on a per-run `Exception`
(model load, override, data fetch, pipeline, Excel) logs at debug and returns
`(_build_failure_record(config, summary_name, variant, str(e)), written_paths)`.
It never raises for a per-run failure. **Exception:** a
`BatchInfrastructureError` (see the abort taxonomy) is **re-raised, not converted
to a record** - so a `Manager` lock/dict proxy failure (the manager process dying
or the proxy connection dropping, which would otherwise be swallowed here as a
misleading model failure on every subsequent run) aborts the batch instead.
`_run_one_spec` catches `Exception` but re-raises that one type. Precise scoping
lives in the Fetcher (see the cache section): only the `Manager` coordination
operations are wrapped into `BatchInfrastructureError` - an ordinary
`source.fetch()`/`CacheUtil.save()` failure, even one raising `ConnectionError`,
stays a per-run failure record. This is the single source of truth for
per-run execution, called by both paths, and gives failure isolation for free -
including under `executor.map`, which only raises on true process death, not on a
returned failure record. Because workers run the real fetch path, a genuine data
failure raises the **real source exception**, so the failure record's `error_msg`
matches serial (this is what lets failed runs satisfy the equality contract).
`written_paths` is a local list returned by the method (no shared mutation).
Console rendering moves to the callers (see below).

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

`run_batch` gains `workers: int = 1`. It first floors the count to the task
count: `effective_workers = min(workers, len(runs))` - never spawn more workers
than tasks, so a single-run batch (the most common `tassall MODEL` invocation)
stays serial and skips the multi-second spawn + Manager + re-import cost of a pool
for one task. (This is the degenerate-case guard, not a size-based serial
threshold - the deliberate no-threshold decision still stands.)

- `effective_workers <= 1` -> **serial path** (`_run_batch_serial`): the existing
  loop calling `_run_one_spec`; behaviourally the current code and the deliberate
  force-serial escape hatch. No lock.
- `effective_workers > 1` -> **parallel path** (`_run_batch_parallel`): create a
  `multiprocessing`/`Manager` context, a write lock, and (only if `force_refresh`)
  a shared `refreshed_keys` set; then a `ProcessPoolExecutor(max_workers=workers,
  mp_context=multiprocessing.get_context("spawn"), initializer=_init_worker,
  initargs=(worker_config, log_level, write_lock, refreshed_keys))`, dispatching
  via `executor.map(_run_spec_in_worker, tasks,
  chunksize=_resolve_chunksize(...))`. The parent holds the Manager alive for the
  batch. No prewarm pass.

Pinning the **spawn** context makes behaviour identical on Windows and Linux
(both spawn) and lets Linux CI exercise the same import-safety Windows requires.

`executor.map` returns results **in submission order**, satisfying deterministic
reassembly directly: `summary_records[i]` corresponds to `specs[i]`, and
`compute_batch_scores` runs over the ordered population unchanged.

`_resolve_chunksize`: `max(1, min(ceil(len(runs) / (workers * 4)), 8))`. The chunk
size is **capped small** because `executor.map` surfaces results (and prints the
progress line) only per *completed chunk* - a large chunk stalls the progress
display for minutes on a big batch, then dumps a burst of lines. The cap keeps
feedback live. Chunking does **not** affect per-worker memoization: a worker keeps
its `_pricedata_cache` for its whole lifetime, across every chunk it handles, so
small chunks cost nothing there while improving progress cadence and load balance.
(Corrected from the earlier draft, which scaled chunk size *up* with batch size on
a mistaken "cache locality needs big chunks" rationale - discovered running a
38,760-permutation sweep.)

### Console rendering (serial and parallel, unified)

Both paths render from the returned record, in the caller:
`print(f"[{k:>width}/{total}] {label}")` per completed run, and `print(f"ERROR
[{label}]: {record.error_msg}")` when `record.failed`. `label` is rebuilt from the
record (`record.model_name` + optional `[record.variant]`).

This is a small, intentional, fully-enumerated change to **serial** console
output (accepted by the owner):
- **Timing:** today the progress line prints immediately after load and *before*
  pipeline execution; unified rendering prints it on *completion*.
- **Failed-load line:** today a run whose *load* fails prints `ERROR ...` and
  skips the progress line; unified rendering prints a progress line for every run
  and orders the ERROR line after completion.
- **Label source:** today the progress label uses the hydrated `config.name`;
  unified rendering uses `record.model_name`, which for ambiguous resolved names
  (multi-file expansion / `--all`) is the disambiguated `display_name` (a slightly
  more informative label, not a regression).

Records, scores, and order are unaffected. The change buys one uniform code path
(the alternative - printing from inside the per-run body - would interleave
progress lines from inside workers in parallel mode). A test pins the new unified
serial output, including the ambiguous-name label case.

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

- **Per-run failures** (any `Exception` inside `_run_one_spec`, including a real
  data-source failure): caught, returned as a failure record with the real
  exception message, never abort the batch - matching today's per-model behaviour,
  in both serial and parallel.
- **Infrastructure failures** abort the whole batch (they are not per-model and
  cannot become a meaningful record):
  - **Task/result (de)serialization errors** - e.g. a caller submitting a
    non-picklable `RunSpec` (a lambda or local function in `overrides`). The
    pickling error surfaces while **iterating** the lazy `executor.map` result, so
    the guard wraps that iteration and catches
    `(pickle.PicklingError, AttributeError, TypeError)` - Python 3.12 raises
    `AttributeError` for local functions and `PicklingError` for lambdas - and
    re-raises a clear `RuntimeError` naming the picklability precondition.
    Acceptance test: a `RunSpec` carrying a real lambda / local-function override
    aborts with that message.
  - **Worker startup / unexpected termination** - an initializer exception or a
    worker dying (OOM, segfault) both surface as `BrokenProcessPool`.
    `_run_batch_parallel` catches it and re-raises a `RuntimeError` worded to cover
    *both* causes ("a worker failed to start or terminated unexpectedly - possibly
    resource exhaustion; try a lower --workers"), not asserting resource
    exhaustion specifically. Acceptance test: a worker forced to die (`os._exit`)
    surfaces the translated error, not a raw `BrokenProcessPool`.
  - **`Manager` lock/dict proxy failures** - the manager process dying or a proxy
    connection dropping. The Fetcher wraps **only** its coordination operations
    (`write_lock` acquire/release, `refreshed_keys` proxy access) into
    `BatchInfrastructureError` (catching `(OSError, EOFError,
    multiprocessing.managers.RemoteError)` - `OSError` covers a dead-manager
    `FileNotFoundError`/`ConnectionError`/`BrokenPipeError`); `_run_one_spec`
    re-raises it and `_run_batch_parallel` translates it to a clear `RuntimeError`.
    A `source.fetch()`/`save()` failure under the lock is **not** wrapped and stays
    a per-run failure record. Acceptance tests: a proxy-raised failure (including a
    `FileNotFoundError` from the coordination op) aborts the batch (no cascade of
    per-run records); a source-raised `ConnectionError` produces a single per-run
    failure record and the batch continues.
  - **Parent-side finalization / executor-construction errors** propagate as-is.
  No serial-fallback retry.

### Config and CLI wiring

**`config.py` / `AppConfig`:**
- `AppConfig` gains `batch_workers: int | None` (`None` = auto); `_DEFAULTS`
  sets `None`.
- `_KNOWN_KEYS`: add `"batch": frozenset({"workers"})`.
- Parsing matches the **existing** convention: a wrong *type* (non-int) raises
  `AppConfigError`, exactly as other typed keys do; a valid int that is out of
  range (`<= 0`) warns and falls back to `None` (auto), mirroring
  `cache.max_age_hours`. An explicit `1` is valid (force serial). Extract this into
  a `_batch_workers(...)` helper (like `_path_value`) so `load_app_config` stays
  under the CC 10 gate (already CC 9).

**`cli.py`:**
- Add `--workers` (`type=int`, `default=None`, `dest="workers"`; help: "Worker
  processes for the batch loop. 1 = serial. Default: half the CPU count (min 1),
  capped at the platform limit.").
- `--workers` combined with `--verify` is rejected via `parser.error` (verify runs
  serial; the flag would have no effect). Add to `_validate_main_args`.
- `_resolve_workers(cli_workers, cfg_workers) -> int` returns `>= 1` with
  precedence CLI > `tassall.toml` > auto (`max(1, (os.cpu_count() or 1) // 2)` -
  half the logical cores, which lands near the physical-core sweet spot for
  CPU-bound work and leaves the machine usable; benchmarked 2026-08-16),
  then caps at the platform maximum: on Windows `ProcessPoolExecutor` allows at
  most 61 workers, so cap at `min(resolved, 61)` on Windows (an explicit request
  above the cap, or auto on a >62-CPU machine, is capped, not an error). It raises
  `ValueError` on `cli_workers < 1`; the caller maps that to `parser.error`,
  matching existing edge-mapping.
- Pass `workers=_resolve_workers(...)` into `run_batch`; `run_verify` keeps the
  default (`workers=1`).

### Worker-process module functions (spawn-safe)

Module-level in orchestrator.py (importable in a spawned child; never
closures/methods):

```
_WORKER_ORCHESTRATOR: Orchestrator | None = None
def _init_worker(worker_config, log_level, write_lock, refreshed_keys) -> None:
    global _WORKER_ORCHESTRATOR
    configure_logging(log_level)
    orch = Orchestrator.from_config(worker_config)
    orch.market_data.set_write_coordination(write_lock, refreshed_keys)
    _WORKER_ORCHESTRATOR = orch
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
3. `Fetcher` write coordination: `write_lock` + `refreshed_keys`
   (`Manager().dict()` as a set) + `set_write_coordination`; double-checked-lock
   write path in `_fetch_one` (read fast path unchanged); `force_refresh`
   single-flight via `refreshed_keys`; `BatchInfrastructureError` (in the
   `market_data` package) wrapping Manager proxy/connection errors.
   `MarketData.set_write_coordination` passthrough.
4. `OrchestratorConfig` (with `today`) in contracts.py; `Orchestrator` `today` +
   `_worker_config` + `from_config`; thread `today` into `ModelStore`.
5. `AppConfig.batch_workers` + `_batch_workers` parse helper.
6. Extract `_run_one_spec` (run_id suffix, no shared mutation); `_run_batch_serial`
   with unified console rendering; verify serial parity.
7. `_init_worker` / `_run_spec_in_worker` / `_resolve_chunksize` /
   `_run_batch_parallel` (spawn context, Manager lock + optional refreshed set,
   abort taxonomy translation); branch `run_batch` on `workers`.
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
  `parser.error`; platform cap applied (parametrize/monkeypatch the platform check
  so the Windows path caps at 61); auto floors at 1.
- **`--workers` + `--verify`:** rejected by `parser.error`.
- **Atomic save:** on a simulated mid-write failure, an existing destination is
  left intact, no `.tmp` artifact remains, and a successful save replaces the
  destination via `os.replace`; two concurrent-style saves use distinct temp names.
- **Single-flight write lock (genuinely cross-process, deterministic):** a real
  spawned pool over self-contained models on an empty cache, using a **module-level
  test initializer** (`_test_init_worker`, importable under spawn) that calls the
  product `_init_worker` and installs a source spy (parent monkeypatches do not
  survive spawn, so the seam must be module-level + Manager-shared). Determinism:
  a module-level task wrapper waits on a `Barrier(2)` (from the same mp-context)
  before the contended fetch, so **two workers are provably live and contend on the
  cold key concurrently** - not merely detected after the fact. The source spy
  **appends to a `Manager().list()` call log** (append is atomic; a shared int
  `+= 1` could lose an increment and falsely report one), and records worker PIDs
  in a `Manager().dict()` used as a set (no `Manager` set on 3.12). Asserts (a) the
  cold key appears in the call log **exactly once** (saves succeeding), and (b) the
  PID set has **>= 2** entries. Also assert (unit-level) a warm entry is read
  without acquiring the lock.
- **`force_refresh` single-flight (genuinely cross-process, deterministic):** the
  same barrier + `Manager().list()` call log + PID-set seam under `--force-refresh`
  asserts a key (including one with a pre-existing fresh disk entry) is fetched
  **exactly once** across two contending workers, matching serial.
- **Save-failure retry:** when `source.fetch()` succeeds but `CacheUtil.save()`
  fails, no successful population and no `refreshed_keys` marker is recorded (any
  prior file may remain), so a later run re-attempts the fetch - confirming
  single-flight is over *successful population*, not source attempts.
- **Backfill under parallel:** a model with a recursive backfill chain runs under
  `workers=2` and produces the same records as serial (the real fetch path handles
  the chain; no special-casing needed).
- **Optional inflation under parallel:** a model whose optional CUSTOM inflation
  file is absent proceeds without inflation under `workers=2` (real metrics
  unavailable), exactly as serial; a fatal inflation-source failure fails that run
  in both modes.
- **`today` injection:** two Orchestrators built `from_config` with a fixed
  `today` resolve an open-ended model's `end_date` to that date, independent of the
  wall clock.
- **Serial parity (regression):** `run_batch(workers=1)` yields the same records,
  scores, and order as before the refactor; the unified serial console output is
  asserted (progress line per run; `ERROR` on failed record; ambiguous-name label).
- **Parallel == serial (key acceptance):** see Acceptance. A single real
  `ProcessPoolExecutor` run on an explicit **spawn** context over 2-3
  self-contained models, asserting field-wise NaN-aware record equality, equal
  scores, equal order vs `workers=1` - including a **failing** spec, to confirm
  `error_msg` matches (real exception in both modes).
- **Failure isolation:** a batch with one failing spec yields a failure record and
  completes, under `workers=1` and `workers=2`.
- **BrokenProcessPool translation:** a worker forced to die (`os._exit`) surfaces
  the clear `RuntimeError`, not a raw `BrokenProcessPool`.
- **Manager/proxy failure vs source failure (error-scope boundary):** a simulated
  proxy failure raised from a **coordination** operation (`write_lock` acquire /
  `refreshed_keys` access) aborts the batch via `BatchInfrastructureError` ->
  translated `RuntimeError`; but a `ConnectionError` raised from **`source.fetch()`**
  under the lock produces a single per-run failure record and the batch continues.
  This pins the narrow wrapping scope.
- **Non-picklable task:** a `RunSpec` carrying a real lambda / local-function
  override aborts with the clear picklability-precondition `RuntimeError` (raised
  while iterating `executor.map`).
- **run_id uniqueness:** two same-model runs with `excel_results` write two
  distinct workbook paths.
- **Picklability:** `pickle.dumps` round-trips a representative task tuple, a
  sweep-built `RunSpec`, and an `OrchestratorConfig`.
- **Extracted body unit:** `_run_one_spec` returns `(record, paths)` for a success
  and a caught failure without raising (direct on an Orchestrator, no pool).
- **Worker logging:** with the initializer at WARNING level, a run that emits a
  coverage-gap warning produces worker log output (captured via a spawn run),
  confirming warnings survive spawn.

**Self-contained test data (spawn/CI):** the real-pool, single-flight, and
worker-logging tests use a committed test model backed by **CUSTOM** committed data
(no PV/gitignored data, no credential-dependent default source), so they run on
clean Linux CI. Add the model INI under `configs/test/` and its constant to
`tests/fixtures.py`. Tests construct `ProcessPoolExecutor` with
`mp_context=get_context("spawn")` so Linux exercises Windows-style import safety.
Keep real-pool tests minimal (spawn is slow).

No automated wall-clock assertion; before/after speedup is measured manually with
the issue's two benchmark sweeps.

## Acceptance

Under identical immutable input data (same disk cache snapshot, same injected
`today`), a parallel run (`workers=2`) and a serial run (`workers=1`) over the
same specs produce:
- the same **ordering** of `summary_records` (submission order);
- **field-wise, NaN-aware equality** of each `RunSummaryRecord` - including
  `error_msg` for failed runs (workers run the real fetch path, so a failure
  raises the same exception text as serial) - excluding inherently run-scoped
  fields that legitimately differ (the timestamp embedded in `run_id` /
  `RunContext`, and any XLSX file bytes);
- equal composite `score` values.

"Byte-identical outputs" is explicitly **not** the bar (wall-clock-stamped
`run_id`/`RunContext` and non-deterministic XLSX bytes differ by construction).

---

## Constraints

- Xenon gate: max-absolute **B**, cyclomatic complexity **<= 10**. Keep
  `load_app_config` under budget by extracting `_batch_workers`; keep `run_batch`
  and each of `_run_batch_serial` / `_run_batch_parallel` / `_run_one_spec` /
  the guarded `_fetch_one` within B.
- No layer boundary crossed; `validate_frequency_compatibility` stays inside the
  per-run body, unchanged. The only Market Data changes are cache write atomicity
  and the optional write-coordination (`write_lock` / `refreshed_keys` /
  `set_write_coordination`) - no computation moves.
- Workers run the same fetch path as serial; correctness comes from that identity
  plus the single-flight lock, not from mirrored state.
- Worker entry points (`_init_worker`, `_run_spec_in_worker`) stay module-level
  and import-safe for spawn - never methods or closures; `_run_spec_in_worker`
  asserts the initialized global. Product code pins the `spawn` mp-context.
- Nothing large crosses the boundary: `OrchestratorConfig` (paths/flags/`today`)
  + the lock/shared-set proxies via `initargs`, and `RunSpec` per task in;
  `(RunSummaryRecord, list[Path])` out. `RunSpec`s must be picklable (documented
  precondition).
- Parallel and serial results equal per Acceptance.
- Run the full local CI gate set before pushing (`docs/AGENTS.md`).
- Plain hyphens, no em-dashes, in code/logs/docs.

---

## Docs

Update on close:
- **`docs/DECISIONS.md`** - new dated entry: process-based batch parallelism on a
  pinned spawn context; per-worker Orchestrator via pool initializer with
  persistent `_pricedata_cache`; cross-process single-flight write lock + atomic
  cache writes for concurrency-safety (and why workers run the real fetch path
  rather than a cache-only shadow); single injected `today`; `executor.map`
  submission-order determinism; infrastructure-vs-per-run abort taxonomy; `run_id`
  submission-index suffix.
- **`docs/ARCHITECTURE.md`** - orchestration section: serial vs parallel batch
  execution and the worker boundary.
- **`docs/layers/market-data.md`** - atomic cache write and the cross-process
  write-lock / single-flight contract (`write_lock`, `refreshed_keys`,
  `set_write_coordination`; lock-free reads made safe by atomic replace).
- **`docs/layers/presentation.md`** - `run_id` filename-stem contract now carries
  the submission-index suffix (presentation.md:86).
- **`src/tassall/contracts.py`** - `RunContext` docstring: `run_id` format now
  includes the submission-index suffix.
- **`docs/USAGE.md`** - `--workers`, `[batch].workers`, `--workers 1` as force
  serial, and the `--workers` + `--verify` rejection.
- Guardrail refresh if a new always-true invariant emerges (spawn-safety of worker
  entry points).

---

## Files

- `src/tassall/logging_setup.py` (new).
- `src/tassall/config.py` - `[batch].workers` + `_batch_workers` helper.
- `src/tassall/contracts.py` - `AppConfig.batch_workers`; `OrchestratorConfig`
  (with `today`); `RunContext` docstring.
- `src/tassall/market_data/cache.py` - atomic `save` (unique temp + `os.replace`
  + cleanup).
- `src/tassall/market_data/fetcher.py` - `write_lock` + `refreshed_keys`
  (`Manager().dict()` as a set) + `set_write_coordination`; double-checked-lock
  write path in `_fetch_one`; `force_refresh` single-flight; wrap Manager
  proxy/connection errors into `BatchInfrastructureError`. `BatchInfrastructureError`
  is defined in the `market_data` package (where it is raised) and imported by the
  orchestrator - orchestrator already imports from `tassall.market_data`, so this
  avoids a `market_data` -> `orchestrator` import cycle.
- `src/tassall/market_data/__init__.py` - re-export `BatchInfrastructureError`
  (so `orchestrator` imports it from `tassall.market_data`, cycle-free).
- `src/tassall/market_data/market_data.py` - `set_write_coordination` passthrough.
- `src/tassall/orchestrator.py` - `today`, `OrchestratorConfig` carrier
  (`_worker_config` / `from_config`), `_run_one_spec` (re-raises
  `BatchInfrastructureError`), `_run_batch_serial`, `_run_batch_parallel`,
  `_init_worker`, `_run_spec_in_worker`, `_resolve_chunksize`,
  `run_batch(workers=...)`, run_id suffix, unified console rendering.
- `src/tassall/presentation/cli.py` - `--workers`, `_resolve_workers`, `--verify`
  rejection, `configure_logging`, thread `workers`.
- `configs/test/` + `tests/fixtures.py` - self-contained CUSTOM-data test model.
- `tests/` (module-level) - `_test_init_worker` spawn-safe seam that wraps the
  product `_init_worker` and installs the Manager-backed counter/PID-tracking
  source spy.
- `tests/` - config, CLI, cache-atomicity, single-flight, force-refresh,
  today-injection, orchestrator serial/parallel/failure/BrokenProcessPool/
  determinism/run_id/picklability/worker-logging/backfill/optional-inflation tests.
- `docs/DECISIONS.md`, `docs/ARCHITECTURE.md`, `docs/layers/market-data.md`,
  `docs/layers/presentation.md`, `docs/USAGE.md`.

---

## Deferred

- Parent-side pre-assembly of a shared *PriceData* object seeded into workers via
  `initializer` (issue Q6): pursue only if the benchmark sweeps show disk reads
  dominate.
- Per-`(source, ticker)` write locks instead of one shared lock, if cold-cache
  warmup contention ever shows up (the shared lock is only taken on the rare write
  path, so this is unlikely to matter).
- Queue-based worker log serialization (QueueHandler -> QueueListener) to remove
  interleaving and make every warning attributable.
- Parallelizing the `--verify` path (small, determinism-sensitive batches).
