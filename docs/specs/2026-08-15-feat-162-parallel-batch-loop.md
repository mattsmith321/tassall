# Parallelize the batch run loop across CPU cores (#162)

**Type:** feat - execute the batch run loop across worker processes instead of serially.
**Files:** `src/tassall/orchestrator.py`, `src/tassall/config.py`, `src/tassall/contracts.py`, `src/tassall/presentation/cli.py`, new `src/tassall/logging_setup.py`, plus tests and docs (see Files).
**Branch:** feat/parallel-batch-loop  (this PR closes #162)
**Status:** draft v1 (pre-Codex-review)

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

The change is confined to orchestration. No pipeline layer is touched, no layer
boundary is crossed, and `validate_frequency_compatibility` stays exactly where
it is (inside the per-run body). Serial and parallel execution must produce
byte-identical results.

---

## Scope

**In**
- Process-based parallel execution of the batch run loop.
- A `--workers N` CLI flag and a `[batch] workers` `tassall.toml` key with an
  auto default.
- Extracting the per-`RunSpec` loop body into a single reusable unit shared by
  the serial and parallel paths.
- A `run_id` uniqueness fix (submission-index suffix) so per-model workbooks in
  a multi-run batch never collide.

**Out**
- The single-run pipeline itself and the per-run optimizations in #160/#161.
- Parallelizing the `--verify` path (`run_verify` stays serial for now; see
  Deferred).
- Parent-side pre-assembly of a shared PriceData cache seeded into workers (the
  deferred optimization from the issue; see Deferred).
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
parent and is untouched.

So the parallel unit is exactly the per-`RunSpec` -> `RunSummaryRecord` mapping.

### Worker reconstruction (the picklable boundary)

`Orchestrator.__init__` takes only paths and flags (`cache_dir`,
`force_refresh`, `max_cache_age_hours`, `config_dir`, `private_dir`, `pv_dir`,
`lzp_dir`, `custom_data_dir`) - all trivially picklable. The Orchestrator itself
(holding a Fetcher with live caches, registry sources, layer instances) is
**not** sent across the process boundary. Instead each worker rebuilds its own
Orchestrator once, in a pool `initializer`, from those construction kwargs and
stores it process-global. That worker-local Orchestrator is reused for every
task the worker handles, so its `MarketData._pricedata_cache` persists across
tasks - delivering the per-worker memoization agreed in the issue Direction.

`Orchestrator.__init__` currently does not retain its construction kwargs. Add
`self._construction_kwargs: dict[str, object]` capturing the eight arguments, so
`run_batch` can hand them to the initializer. (Plain dict of picklable
primitives; no new dataclass, to avoid a contracts.py addition for an internal
orchestration detail. If Codex prefers a typed carrier, it belongs in
contracts.py per the hard rule.)

What crosses the boundary per task: `(RunSpec, config_dir, excel_dump,
excel_results, output_dir, run_index, total_runs)` in; `(RunSummaryRecord,
list[Path])` out. `RunSpec` at this stage carries only pre-parse override values
(strings/ints/dates/lists of strings from CLI expansion); ticker parsing still
happens inside the worker via `ModelStore`. All picklable.

### Extracted per-run body

Extract the loop body into:

```
def _run_one_spec(
    self,
    spec: RunSpec,
    config_dir: Path | None,
    excel_dump: bool,
    excel_results: bool,
    output_dir: Path,
    run_index: int,
    total_runs: int,
) -> tuple[RunSummaryRecord, list[Path]]:
```

It owns the existing try/except: on success it returns
`(_build_summary_record(...), written_paths)`; on **any** `Exception` it logs at
debug and returns `(_build_failure_record(config, summary_name, variant, str(e)),
written_paths)`. It never raises for a per-run failure. This single method is the
one source of truth for per-run execution, called by both paths, and satisfies
the failure-isolation requirement (a run failure is a record, never a batch
abort) for free - including under `executor.map`, which only raises on a true
process death, not on a returned failure record.

`written_paths` becomes a local list returned by `_run_one_spec` (it no longer
mutates a shared list). The `[k/total]` progress print moves out of this method
to the caller (serial and parallel print it differently; see below).

### run_id uniqueness

Today `run_id = f"{config.name}_Results_{timestamp}"` is second-resolution. In a
single-model sweep many runs share `config.name`, so `--excel-dump` /
`--excel-results` workbooks already risk overwriting each other within a second
serially, and parallelism makes collisions certain. Build it as:

```
width = len(str(total_runs))
run_id = f"{config.name}_Results_{timestamp}_{run_index:0{width}d}"
```

`run_index` is the 1-based submission position, passed into `_run_one_spec`.
`run_id` is a filename/log label only (not a stable external identifier), so the
suffix is safe.

### Dispatch: serial vs parallel

`run_batch` gains a `workers: int = 1` parameter.

- `workers == 1` -> **serial path** (`_run_batch_serial`): the existing loop,
  calling `_run_one_spec` per enumerated spec, printing
  `[{run_index:>width}/{total}] {label}` and extending `written_paths` from the
  returned list. This is behaviourally the current code and is the deliberate
  force-serial escape hatch.
- `workers > 1` -> **parallel path** (`_run_batch_parallel`): a
  `ProcessPoolExecutor(max_workers=workers, initializer=_init_worker,
  initargs=(self._construction_kwargs, log_level))`, dispatching tasks via
  `executor.map(_run_spec_in_worker, tasks, chunksize=_resolve_chunksize(...))`.

`executor.map` returns results **in submission order**, which satisfies the
deterministic-reassembly requirement directly: `summary_records[i]` corresponds
to `specs[i]`, and `compute_batch_scores` then runs over the ordered population
unchanged. Progress is printed as each result is yielded:
`[{k:>width}/{total}] {label}`, where `label` is rebuilt from the returned
record (`record.model_name` + optional `[record.variant]`).

`chunksize` (`_resolve_chunksize`): `max(1, ceil(len(runs) / (workers * 4)))`.
This groups contiguous specs onto the same worker - and because sweeps emit
specs in structured order (universe fixed, `lbp_lengths` varying), contiguous
specs usually share a universe, giving the per-worker cache locality that makes
memoization pay off - while the `* 4` multiplier keeps load balanced.

### Worker-process module functions (spawn-safe)

Module-level in orchestrator.py (must be importable in a spawned child; must not
be closures/methods):

```
_WORKER_ORCHESTRATOR: Orchestrator | None = None

def _init_worker(construction_kwargs, log_level):
    global _WORKER_ORCHESTRATOR
    configure_logging(log_level)              # from tassall.logging_setup
    _WORKER_ORCHESTRATOR = Orchestrator(**construction_kwargs)

def _run_spec_in_worker(task):
    spec, config_dir, excel_dump, excel_results, output_dir, idx, total = task
    return _WORKER_ORCHESTRATOR._run_one_spec(
        spec, config_dir, excel_dump, excel_results, output_dir, idx, total
    )
```

On Windows (spawn) this is import-safe: the child re-imports the package (no
import-time side effects) and rebuilds the Orchestrator in `_init_worker`. The
CLI entry is already guarded by `if __name__ == "__main__"`.

### Worker-side logging

Under spawn, `main()`'s `logging.basicConfig` does **not** carry into workers, so
per-run warnings (coverage gaps, leading-asset shortfalls) would vanish. The pool
initializer calls `configure_logging(log_level)` in each worker at the level the
CLI resolved, so those warnings still surface. Lines from concurrent workers
interleave, but each is prefixed with `[label]` and stays attributable. A
queue-based log serializer (QueueHandler in workers -> QueueListener in parent)
would remove interleaving but is more machinery than this first cut warrants; it
is noted as a deferred refinement.

To share the format between `main()` and the worker initializer without a
circular import (orchestrator must not import cli), add a small neutral module
`src/tassall/logging_setup.py`:

```
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s - %(message)s"
LOG_DATEFMT = "%H:%M:%S"

def configure_logging(level) -> None:
    logging.basicConfig(level=level, format=LOG_FORMAT, datefmt=LOG_DATEFMT)
```

`main()` is refactored to call `configure_logging(_resolve_log_level(...))` in
place of its inline `basicConfig`, so the format lives in exactly one place. (The
existing format uses a plain hyphen separator; keep it - no em-dash.)

### Hard worker crash

A genuine worker death (OOM, segfault) surfaces as `BrokenProcessPool` from
`executor.map`. This is not a per-model failure and cannot be turned into a
meaningful record, so `_run_batch_parallel` lets it abort the batch, re-raised as
a clear `RuntimeError` naming the likely cause (resource exhaustion) and
suggesting a lower `--workers`. No serial-fallback retry.

### Config and CLI wiring

**`config.py` / `AppConfig`:**
- `AppConfig` gains `batch_workers: int | None` (`None` = auto).
- `_DEFAULTS`: `batch_workers=None`.
- `_KNOWN_KEYS`: add `"batch": frozenset({"workers"})`.
- Parse `[batch].workers`: absent -> `None`; present and a positive `int` ->
  that value; present but non-int or `<= 1`... (an explicit `1` is a valid
  force-serial choice, so accept any positive int; reject `<= 0` and non-int
  with a `warn + fall back to None`, matching the `max_age_hours` pattern).

**`cli.py`:**
- Add `--workers` (`type=int`, `default=None`, `dest="workers"`; help: "Worker
  processes for the batch loop. 1 = serial. Default: CPU count - 1.").
- `_resolve_workers(args.workers, app_config.batch_workers)` -> `int >= 1`,
  precedence: CLI flag > `tassall.toml` > auto (`max(1, (os.cpu_count() or 1) -
  1)`). `--workers` below 1 -> `parser.error`.
- Pass `workers=_resolve_workers(...)` into `run_batch`. `run_verify` keeps the
  default (`workers=1`).

This supersedes no existing `docs/DECISIONS.md` entry; it adds one (see Docs).

---

## Implementation

Single PR, in this order:

1. `logging_setup.py` (constants + `configure_logging`); refactor `main()` to use
   it.
2. `AppConfig.batch_workers` + `config.py` parsing/validation.
3. `Orchestrator.__init__` retains `self._construction_kwargs`.
4. Extract `_run_one_spec` (with run_id suffix); rewrite serial loop as
   `_run_batch_serial` calling it; verify serial parity.
5. Add `_init_worker`, `_run_spec_in_worker`, `_resolve_chunksize`,
   `_run_batch_parallel`; branch in `run_batch` on `workers`.
6. `--workers` flag + `_resolve_workers`; thread into `run_batch`.
7. Tests, then docs.

---

## Tests

Follow `docs/AGENTS.md` -> Testing Conventions (shared fixtures in
`conftest.py`; `configs/test/` models via `tests/fixtures.py`; `np.allclose` for
float arrays).

- **`config.py`:** `[batch].workers` present -> `batch_workers` set; absent ->
  `None`; `0`/negative/non-int -> warn and `None`; unknown key under `[batch]`
  warned; unknown `[batch]` section still recognised (added to `_KNOWN_KEYS`).
- **`_resolve_workers` precedence:** CLI > toml > auto; `--workers <= 0` ->
  `parser.error`; auto floors at 1.
- **Serial parity (regression):** `run_batch(workers=1)` over a small
  multi-spec batch yields the same records, scores, and order as before the
  refactor.
- **Parallel == serial (key acceptance):** a small real-pool run
  (`workers=2`) over 2-3 `configs/test/` specs returns records, scores, and
  submission order **identical** to `workers=1`. One genuine `ProcessPoolExecutor`
  integration test exercises spawn end to end; keep it minimal (Windows spawn is
  slow).
- **Failure isolation:** a batch containing one failing spec (e.g. unknown
  strategy / unresolvable model) yields a failure record and completes, under
  both `workers=1` and `workers=2`.
- **Determinism / ordering:** under `workers=2`, `records[i]` corresponds to
  `specs[i]`.
- **run_id uniqueness:** two same-model runs in one batch with `excel_results`
  write two distinct workbook paths (no overwrite).
- **Picklability:** `pickle.dumps` round-trips a representative task tuple and a
  sweep-built `RunSpec`.
- **Extracted body unit:** `_run_one_spec` returns `(record, paths)` for a
  success and a caught failure without raising (tested directly on an
  Orchestrator, no pool).

No automated wall-clock assertion. Before/after speedup is measured manually
with the issue's two benchmark sweeps.

---

## Constraints

- Xenon complexity gate: max-absolute **B**, cyclomatic complexity **<= 10**.
  The serial/parallel split plus the extracted `_run_one_spec` keep `run_batch`
  and each helper within budget; confirm with the local gate before pushing.
- No layer boundary crossed; `validate_frequency_compatibility` stays inside the
  per-run body (`_execute_loaded_run`), unchanged.
- Worker entry points (`_init_worker`, `_run_spec_in_worker`) must remain
  module-level and import-safe for Windows spawn - never methods or closures.
- Nothing large crosses the process boundary; only picklable primitives +
  `RunSpec` in, `(RunSummaryRecord, list[Path])` out.
- Parallel and serial results must be identical (records, scores, order).
- Run the full local CI gate set before pushing (`docs/AGENTS.md`).
- Plain hyphens, no em-dashes, in code/logs/docs.

---

## Docs

Update on close:
- **`docs/DECISIONS.md`** - new dated entry: process-based batch parallelism;
  per-worker Orchestrator rebuilt via pool initializer with persistent
  `_pricedata_cache`; `executor.map` submission-order determinism; abort on
  `BrokenProcessPool`; `run_id` submission-index suffix.
- **`docs/ARCHITECTURE.md`** - orchestration section: describe serial vs
  parallel batch execution and the worker boundary.
- **`docs/USAGE.md`** - document `--workers` and `[batch].workers`, including
  `--workers 1` as force-serial.
- Guardrail refresh only if a new always-true invariant emerges (e.g. the
  spawn-safety rule for worker entry points).

---

## Files

- `src/tassall/logging_setup.py` (new) - `LOG_FORMAT`, `LOG_DATEFMT`,
  `configure_logging`.
- `src/tassall/config.py` - `[batch].workers` parsing/validation.
- `src/tassall/contracts.py` - `AppConfig.batch_workers` field.
- `src/tassall/orchestrator.py` - `_construction_kwargs`, `_run_one_spec`,
  `_run_batch_serial`, `_run_batch_parallel`, `_init_worker`,
  `_run_spec_in_worker`, `_resolve_chunksize`, `run_batch(workers=...)`, run_id
  suffix.
- `src/tassall/presentation/cli.py` - `--workers`, `_resolve_workers`, use
  `configure_logging`, thread `workers` into `run_batch`.
- `tests/` - config, CLI, orchestrator serial/parallel/failure/determinism/
  run_id/picklability tests.
- `docs/DECISIONS.md`, `docs/ARCHITECTURE.md`, `docs/USAGE.md`.

---

## Deferred

- Parent-side pre-assembly of a shared PriceData cache seeded into workers via
  `initializer` (issue Q6): pursue only if the benchmark sweeps show disk
  re-reads dominate.
- Queue-based worker log serialization to remove interleaving.
- Parallelizing the `--verify` path (small batches, determinism-sensitive;
  revisit if verify sets grow).
