# Parallelize the batch run loop across CPU cores (#162)

**Type:** feat - execute the batch run loop across worker processes instead of serially.
**Files:** `src/tassall/orchestrator.py`, `src/tassall/config.py`, `src/tassall/contracts.py`, `src/tassall/presentation/cli.py`, `src/tassall/market_data/cache.py`, `src/tassall/market_data/market_data.py`, new `src/tassall/logging_setup.py`, plus tests and docs (see Files).
**Branch:** feat/parallel-batch-loop  (this PR closes #162)
**Status:** draft v3 (review #2 folded; awaiting re-review)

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
- A true **cache-only** Fetcher mode (raises `CacheMissError` instead of
  fetching/saving) that workers run in, making "workers never call a source,
  never write" a hard, testable invariant.
- A parent **prewarm** pass that populates the disk cache before dispatch, so
  cache-only workers can read what they need.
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

1. **Cache-only Fetcher mode (the hard invariant).** Add a `cache_only: bool`
   flag to `Fetcher` (default `False`). In `_get_or_fetch`, when `cache_only` is
   set: if the disk entry **exists**, load and return it **regardless of
   staleness** (a read-only consumer must never trigger a re-fetch); if it does
   **not** exist, raise a new `CacheMissError(source_key, ticker)` instead of
   calling the source or `CacheUtil.save`. Workers are constructed with
   `cache_only=True`, so "a worker never invokes a source and never writes the
   cache" is guaranteed unconditionally - independent of how complete prewarm
   was. This replaces the weak `force_refresh=False` guarantee from v2.
2. **Parent prewarm (parallel path only).** Before dispatch, the parent populates
   the disk cache so cache-only workers find what they need. For each spec it
   hydrates the **fully effective, post-override** model via the shared
   `_load_effective_model` helper (see below - the same load/override path the
   worker uses, so the enumerated tickers cannot drift from what the worker
   requests) and fetches its tickers through the parent's normal (writable)
   `MarketData`/`Fetcher`, honoring `--force-refresh` exactly once. `MarketData`
   ticker collection already includes traded/universe tickers plus risk_free,
   benchmark, and inflation references (market_data.py:~251), and `Fetcher.fetch`
   follows backfill chains recursively - all covered because prewarm receives the
   overridden model and calls the same `fetch()`. Fetches dedupe through the
   parent's session/PriceData caches, so even a 30K sweep prewarms a small ticker
   union once. The per-spec model hydration (INI load + override apply) is cheap
   relative to the backtest it enables; deduping hydration by ticker-signature is
   a possible future optimization, noted in Deferred.
   - **Prewarm is best-effort and owns no result semantics.** Each spec's prewarm
     is wrapped in try/except; on any error (load, override, or fetch) it logs at
     debug and continues - it never aborts the batch and never builds a record.
     The **worker remains the single authoritative producer of every run's
     record**: a spec whose model fails to load/override fails identically in the
     worker (`_run_one_spec` -> failure record), and a spec whose data could not
     be prewarmed hits `CacheMissError` in the cache-only worker (also a failure
     record). Failure isolation and the record taxonomy are therefore unchanged
     from today, and no worker is ever pushed into a live fetch by a prewarm miss.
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
  from_config(cfg) -> Orchestrator` that constructs explicitly (keyword-by-keyword,
  mypy-clean). The pool initializer calls `Orchestrator.from_config(cfg)`; the
  parent's own Orchestrator keeps `cache_only=False`.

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
  pass, then a `ProcessPoolExecutor(max_workers=workers,
  mp_context=multiprocessing.get_context("spawn"), initializer=_init_worker,
  initargs=(worker_config, log_level))`, dispatching via
  `executor.map(_run_spec_in_worker, tasks, chunksize=_resolve_chunksize(...))`.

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
    non-picklable `RunSpec`. `_run_batch_parallel` catches
    `(pickle.PicklingError, TypeError)` around the `map` and re-raises a clear
    `RuntimeError` naming the picklability precondition. Acceptance test: an
    intentionally non-picklable task aborts with that message.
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
def _init_worker(worker_config: OrchestratorConfig, log_level) -> None:
    global _WORKER_ORCHESTRATOR
    configure_logging(log_level)
    _WORKER_ORCHESTRATOR = Orchestrator.from_config(worker_config)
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
3. `Fetcher` `cache_only` mode + `CacheMissError` (exists->read ignoring
   staleness; miss->raise; never fetch/save).
4. `OrchestratorConfig` (with `today`, `cache_only`) in contracts.py; `Orchestrator`
   `today` + `cache_only` + `_worker_config` + `from_config`; thread `today` into
   `ModelStore` and `cache_only` into `build_fetcher`.
5. `AppConfig.batch_workers` + `_batch_workers` parse helper.
6. Extract `_load_effective_model`; extract `_run_one_spec` (run_id suffix, no
   shared mutation); `_run_batch_serial` with unified console rendering; verify
   serial parity.
7. `MarketData.prewarm_disk_cache` (per-spec `_load_effective_model` + fetch,
   best-effort); `_init_worker` / `_run_spec_in_worker` / `_resolve_chunksize` /
   `_run_batch_parallel` (spawn context, prewarm, cache-only workers, abort
   taxonomy translation); branch `run_batch` on `workers`.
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
- **Cache-only mode:** a `Fetcher(cache_only=True)` returns an existing entry even
  when stale (no re-fetch), and raises `CacheMissError` on a miss **without**
  calling the source or `CacheUtil.save` (assert via a source spy / patched
  `save`).
- **Prewarm coverage:** with a source spy, a prewarm pass over specs carrying a
  **source override** and **ticker overrides** fetches the effective universe, and
  covers **risk-free, benchmark, inflation, and recursive backfill** tickers; a
  cache-only worker over the same specs then makes **zero** source/`save` calls.
- **Prewarm failure isolation:** a spec whose load/override fails, and a spec whose
  data cannot be prewarmed (forced fetch error -> worker `CacheMissError`), each
  still yield a failure record and do not abort the batch, under `workers=2`.
- **Non-picklable task:** submitting an intentionally non-picklable `RunSpec` to
  the parallel path aborts with the clear picklability-precondition `RuntimeError`.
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
- Nothing large crosses the boundary: `OrchestratorConfig` (paths/flags/`today`)
  + `RunSpec` in; `(RunSummaryRecord, list[Path])` out. `RunSpec`s must be
  picklable (documented precondition).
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
  mode + `CacheMissError` semantics, and the disk-prewarm contract.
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
- `src/tassall/market_data/fetcher.py` - `cache_only` mode; `CacheMissError`
  (location per the layer's error conventions).
- `src/tassall/market_data/market_data.py` - `prewarm_disk_cache`.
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
