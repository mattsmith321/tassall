# Auto-Open Excel Files After Run (#111)

**Type:** Feature (CLI / Orchestrator UX)
**Files:** `src/tassall/presentation/cli.py`,
`src/tassall/orchestrator.py`, `src/tassall/presentation/excel.py`
(one-line return), tests, docs
**Prerequisite:** none.

Read `docs/AGENTS.md` before touching any code.

---

## Goal

When a run is asked to produce Excel output, open the written workbook(s) in the
OS default application automatically. The user should not have to navigate to
`output/` and open files by hand: passing an `--excel-*` flag is taken to mean
"I want to see the result."

Auto-open is **on by default** whenever an Excel flag is set on the CLI. There is
**no opt-in flag and no `--no-open` opt-out** (both were considered and
rejected; the primary rule is "if I asked for it, I want to see it").

---

## The Rule: "No Target Expanded"

Two independent behaviours, one per file kind.

### Summary: always opens (on the CLI)

`--excel-summary` writes exactly one consolidated workbook by construction
(`{batch_run_id}_Summary.xlsx`). On the CLI it **opens in every invocation
mode**, including `--all` and `--sweep`. It is the natural "I ran a batch, show
me the result" path and can never blast more than one window.

### Per-model workbooks: open only when nothing expanded

`--excel-results` and `--excel-dump` write **one workbook per model**. These
open **only when every positional target names a single model that maps 1:1 to a
run**, i.e. no target expanded into multiple runs. Every suppression category
shares that one property (it produces more runs than positional targets typed):

| Invocation | Positional targets | Runs | Per-model auto-open |
|---|---|---|---|
| `tassall TDM --excel-results` | 1 | 1 | open |
| `tassall TDM ADM XDM --excel-results` | 3 | 3 | open (each) |
| `tassall tdm.ini:TDM --excel-results` | 1 | 1 | open |
| `tassall --all --excel-results` | 0 | N | suppress |
| `tassall tdm.ini --excel-results` (whole file, any section count) | 1 | N or 1 | suppress |
| `tassall TDM --sweep lbp_lengths=[1-12] --excel-results` | 1 | 12 | suppress |
| `tassall FOO --excel-results` (ambiguous bare name, 2 files) | 1 | 2 | suppress |

Two rows need care and are the reason the gate is not a bare count comparison:

- **Whole file with a single section.** `resolve()` expands any `.ini` filename
  to every section it contains (`model_store.py:247`), but a one-section file
  yields `len(resolved) == 1`, which a pure count check would wrongly open. A
  whole-file target is suppressed by matching the `.ini` suffix directly, per
  the hard rule "the run is for an INI file." A `file.ini:SECTION` target ends
  in the section name, not `.ini`, so it still opens.
- **`--sweep`.** `_check_sweep_restriction` (`cli.py:765`) forces exactly one
  resolved model, so `len(resolved) == len(args.models)` is *true* for a sweep.
  Sweeps are suppressed by the explicit `args.sweep` check, not by count.

The ambiguous-bare-name row is the bonus case: it expands
(`len(resolved) > len(args.models)`) just like the others, so the count check
catches it for free with no dedicated code.

When per-model opening is **suppressed but files were still written**, print one
line so nothing is silently surprising, e.g.:

```
3 workbook(s) written to output (batch run, not auto-opened)
```

**Combining flags is literal, not deduped.** `tassall TDM --excel-results
--excel-summary` (a single-model run) opens both the per-model workbook and the
1-row summary. That is exactly what the two flags ask for; it is accepted, not
special-cased.

---

## Detection: where the boolean comes from

The per-model gate is a pure policy decision computed in `cli.main()` from data
already in hand (`args`, `resolved`) and threaded into `run_batch`. `resolved`
is the list of `(file_path, section_name)` pairs from `_resolve_targets`
(`cli.py:1143`); without `--sweep` there is exactly one run per resolved pair.

New helper in `cli.py`:

```python
def _auto_open_per_model(
    args: argparse.Namespace,
    resolved: list[tuple[Path, str]],
) -> bool:
    """Per-model Excel workbooks auto-open only when every positional target
    names a single model that maps 1:1 to a run. Suppressed when the batch
    expands: --all, --sweep, a whole-file .ini target (which resolves to every
    section, even a single-section file), or an ambiguous bare name that
    resolves to more than one model (len(resolved) > len(args.models)). The
    batch summary opens under a separate policy and is not governed here.
    A file.ini:SECTION target ends in the section name, not '.ini', so it is
    not caught by the suffix check and correctly opens."""
    if args.all or args.sweep:
        return False
    if any(target.strip().lower().endswith(".ini") for target in args.models):
        return False
    return len(resolved) == len(args.models)
```

Cyclomatic complexity is low (three short-circuit branches plus a generator);
keep it a plain function so it is unit-testable in isolation.

---

## API vs CLI: opening is opt-in at the Orchestrator boundary

Auto-open is a **CLI** convenience. Programmatic callers of
`Orchestrator.run_batch(...)` / `Orchestrator.run(...)` must not get GUI windows
as a side effect of asking for Excel. Both open behaviours are therefore gated
by parameters that **default to `False`**:

- `open_per_model: bool = False` - the CLI passes
  `_auto_open_per_model(args, resolved)`.
- `open_summary: bool = False` - the CLI passes `True` (it always wants a
  summary it asked for opened).

Consequences:

- `Orchestrator.run(..., excel_results=True)` writes the workbook but does not
  open it (both defaults are `False`). This is intended.
- The existing test `test_excel_summary_writes_one_workbook_after_batch`
  (`tests/test_orchestrator.py:1282`) calls `run_batch(excel_summary=True)`
  without `open_summary`, so it does not launch anything. The default-`False`
  design is what keeps that test (and CI) from invoking `xdg-open`; no patch to
  it is required, though a new assertion that `_open_file` was not called is
  worth adding.

---

## What to Build

### A. `src/tassall/presentation/excel.py`: `render()` returns its path

`ExcelPresenter.render` currently returns `None` (`excel.py:343`) but already
computes `path` (`excel.py:348`). Change the annotation to `-> Path` and
`return path` at the end. No behavioural change; callers that ignore the return
are unaffected. `write_batch_summary` already returns `Path` (`excel.py:2828`),
no change.

### B. `src/tassall/orchestrator.py`

**B1. `_dump_debug_excel` returns its path.** Currently `-> None`
(`orchestrator.py:987`) with an early `return` on missing `xlsxwriter`
(`orchestrator.py:1001`). Change the annotation to `-> Path | None`, keep the
ImportError branch as `return None`, and `return path` after the successful
write (path is built at `orchestrator.py:1006`). The existing
`print(... Debug Excel written ...)` line stays as-is. `None` means "nothing to
open."

> Glyph note: the existing debug-write print line uses a pre-existing arrow
> glyph that violates the house plain-ASCII preference. Leave it alone here (out
> of scope). Do NOT introduce any new arrow or em-dash glyphs in new code, logs,
> help text, or docs.

**B2. `_open_file` helper** - module-level, near the other Excel helpers. It is
best-effort: a launch failure is logged, never raised (it must not fail a run).

```python
def _open_file(path: Path) -> None:
    """Open a written workbook in the OS default application. Best-effort:
    a launch failure is logged and swallowed so it never fails a run."""
    try:
        if sys.platform == "win32":
            getattr(os, "startfile")(str(path))
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=True)
        else:
            subprocess.run(["xdg-open", str(path)], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        logger.warning("Could not auto-open %s: %s", path, exc)
```

Add `import os`, `import subprocess`, `import sys` to the orchestrator imports
(none are currently imported there). Notes:

- `getattr(os, "startfile")` avoids the static-typing problem: `os.startfile`
  exists only on Windows, so a direct reference needs a `type: ignore` that is
  flagged as *unused* when the checker runs on Windows. `getattr` type-checks
  cleanly on every platform.
- `check=True` on the POSIX launchers means a nonzero exit raises
  `CalledProcessError`, which is caught and logged; `check=False` would silently
  swallow a failed launch and contradict the "failure is logged" promise.
- Windows is the target platform; the darwin/other branches exist so a stray run
  or Linux CI does not crash, and so the helper is trivially mockable in tests.

**B3. `_finalize_excel_outputs` helper** - extract the post-loop Excel work into
its own method so `run_batch` does not exceed the xenon complexity budget
(`run_batch` is already grade B; inlining the summary-write plus the
open/suppress branching would push it over CC 10). Opening happens **after** the
run loop so windows do not pop up mid-batch.

```python
def _finalize_excel_outputs(
    self,
    summary_records: list[RunSummaryRecord],
    batch_run_id: str,
    output_dir: Path,
    written_paths: list[Path],
    excel_summary: bool,
    open_per_model: bool,
    open_summary: bool,
) -> None:
    """Open per-model workbooks (write order) then the batch summary (last, so
    it is the foreground window). De-duplicate written paths preserving order:
    a same-second, same-model run_id can collide onto one filename, and the
    accumulator would otherwise double-open it and overstate the count."""
    unique_paths = list(dict.fromkeys(written_paths))
    if open_per_model:
        for path in unique_paths:
            _open_file(path)
    elif unique_paths:
        print(
            f"{len(unique_paths)} workbook(s) written to {output_dir} "
            "(batch run, not auto-opened)"
        )

    if excel_summary:
        summary_path = write_batch_summary(
            summary_records, batch_run_id, output_dir
        )
        if open_summary:
            _open_file(summary_path)
```

Launch order is fixed and documented: **per-model workbooks in write order
first, the summary last** (last-opened is the foreground window, and the summary
is the index you most want on top).

**B4. `run_batch` - accept the gates, collect paths, delegate finalization.**

- Add parameters `open_per_model: bool = False` and `open_summary: bool = False`
  to `run_batch` (`orchestrator.py:157`). Document both in the docstring,
  including that they default `False` so programmatic callers do not launch
  windows.
- Before the run loop, create `written_paths: list[Path] = []`.
- Thread `written_paths` into `_execute_loaded_run` (see B5).
- Replace the current post-loop summary block (`orchestrator.py:261`) with a
  single call:

```python
self._finalize_excel_outputs(
    summary_records,
    batch_run_id,
    output_dir,
    written_paths,
    excel_summary,
    open_per_model,
    open_summary,
)
```

The Orchestrator already owns the Excel writes and prints written-path
confirmations, so owning the open call is consistent. Do not push opening up
into `cli.py`.

**B5. `_execute_loaded_run` - append written paths.** Add a
`written_paths: list[Path]` parameter (`orchestrator.py:266`) and append the
non-`None` return of each writer:

```python
if excel_dump:
    dump_path = _dump_debug_excel(... output_dir=output_dir)
    if dump_path is not None:
        written_paths.append(dump_path)

if excel_results:
    output_dir.mkdir(parents=True, exist_ok=True)
    results_path = self.excel_presenter.render(
        result, metrics, model=config, output_dir=output_dir
    )
    written_paths.append(results_path)
```

Pass `written_paths` at the call site (`orchestrator.py:236`). The mutable
accumulator keeps `_execute_loaded_run`'s return as the summary record (it rises
only from grade A(4) to A(5)) and avoids restructuring it into a tuple.

### C. `src/tassall/presentation/cli.py`: compute and pass the gates

- Add `_auto_open_per_model` (see Detection).
- At the `run_batch` call (`cli.py:1181`), pass:

```python
open_per_model=_auto_open_per_model(args, resolved),
open_summary=True,  # the CLI always opens a summary it produced
```

- `--dry-run` already returns before `run_batch` (`cli.py:1167`), so there is no
  run and no opening on dry runs; no special handling.
- No new CLI flags. Update the `--excel-*` arg help text to note that produced
  files auto-open (per-model only for single/named-model runs; the summary
  always opens). Keep the help text plain-ASCII.

`main` is already grade B(10); do not add branching to it beyond the single
`_auto_open_per_model(...)` call and the two keyword arguments.

---

## Tests

### `tests/presentation/test_cli_open.py` (new): the gate

Unit-test `_auto_open_per_model` across invocation shapes with a fake `args`
namespace and a synthetic `resolved` list:

- one named model, `resolved` len 1 -> `True`
- three named models, `resolved` len 3 -> `True`
- `file.ini:SECTION`, `resolved` len 1 -> `True`
- `args.all=True`, `resolved` len N -> `False`
- `args.sweep=["lbp_lengths=[1-12]"]`, one target, `resolved` len 1 -> `False`
  (the case a count-only check gets wrong; proves the by-name `--sweep` check)
- whole file, **single section**: `models=["tdm.ini"]`, `resolved` len 1 ->
  `False` (proves the `.ini`-suffix suppression, which the count check misses)
- whole file, multi section: `models=["tdm.ini"]`, `resolved` len N -> `False`
- mixed named-plus-file: `models=["TDM", "tdm.ini"]`, `resolved` len 2 ->
  `False` (the `.ini` target suppresses the whole batch)
- ambiguous bare name: one target, `resolved` len 2 -> `False`

### `tests/presentation/test_cli_open.py` or existing CLI test: `main()` wiring

Patch `Orchestrator` and invoke `main()` via argv; assert `run_batch` was called
with the correct `open_per_model` (True for a single named model, False for
`--all`) and `open_summary=True`. Helper-only tests do not prove the wiring.

### `tests/test_orchestrator.py`: opening behaviour (mock `_open_file`)

Patch `tassall.orchestrator._open_file`, have the mocked writers
(`render`, `_dump_debug_excel`) return **concrete `Path` values**, and assert on
**which paths open, in order**:

- `excel_results=True, open_per_model=True`, single-run batch -> `_open_file`
  called once with the rendered results path.
- `excel_results=True, open_per_model=False`, multi-run batch -> `_open_file`
  **not** called for per-model paths; the "N workbook(s) written ... not
  auto-opened" line is printed (capture stdout).
- `excel_summary=True, open_summary=True, open_per_model=False`, multi-run ->
  `_open_file` called with the summary path only; the suppression note is
  printed for the per-model paths if any were written.
- `excel_results=True, excel_summary=True, open_per_model=True, open_summary=True`,
  single run -> `_open_file` called with the results path first, then the
  summary path last (assert exact ordered calls).
- `excel_dump=True, open_per_model=True` with `xlsxwriter` forced to fail (dump
  returns `None`) -> `_open_file` **not** called, and **no** suppression note
  printed (nothing was written).
- `excel_summary=True` with `open_summary` omitted (defaults `False`) ->
  `_open_file` not called (guards the API default and the existing summary
  test's behaviour).
- no Excel flag set -> `_open_file` never called.
- **dedup:** two runs of the same model name in the same second collapse to one
  `written_paths` entry after `dict.fromkeys`; assert one open and a "1
  workbook(s)" count, not two.

### Return-value tests

- `ExcelPresenter.render(...)` returns the `Path` it wrote (extend an existing
  `test_excel.py` render test rather than adding a bare one).
- `_dump_debug_excel(...)` returns the debug `Path` on success and `None` when
  `xlsxwriter` is unavailable.

### `_open_file` itself

- Patch `sys.platform` and `getattr(os, "startfile")` / `subprocess.run`; assert
  the right launcher is chosen per platform.
- Force the launcher to raise `OSError` and assert `_open_file` swallows it and
  logs a warning (does not propagate).
- Force the POSIX launcher to a nonzero exit (`CalledProcessError`) and assert it
  is likewise swallowed and logged.

Existing orchestrator tests that call `run_batch` need no change: both new
parameters default `False`, preserving today's no-open behaviour.

---

## Verification

```powershell
# 1. Full suite green
python -m pytest tests/ -v

# 2. Single model: results workbook opens
tassall TDM --excel-results

# 3. Several named models: each opens
tassall TDM ADM --excel-results

# 4. Whole file: suppressed, with a note
tassall tdm.ini --excel-results
# Expected: no windows; "N workbook(s) written to output (batch run, not auto-opened)"

# 5. Sweep: per-model suppressed
tassall TDM --sweep lbp_lengths=[1-12] --excel-results

# 6. Summary always opens, even for a batch
tassall --all --excel-summary

# 7. Dry run never opens
tassall TDM --excel-results --dry-run
```

---

## Hard Constraints

- **On by default; no `--no-open`, no opt-in flag.** Producing Excel on the CLI
  implies wanting to see it.
- **Summary opens in every CLI mode**, independent of the per-model gate.
- **Per-model opens only when no target expanded** - `--all`, `--sweep`,
  whole-file `.ini`, and ambiguous bare name all suppress. `--sweep` and the
  whole-file case are detected by name/suffix, not by run count.
- **Opening is opt-in at the Orchestrator API** - `open_per_model` and
  `open_summary` default `False`; programmatic callers never launch windows.
- **No hard cap / prompt** on the number of per-model windows for the
  named-models case; naming N models and asking for N workbooks is deliberate,
  consistent with the project's "large intentional runs are the point" stance.
  The expansion gate is the only guard.
- **Opening is best-effort** - a launch failure logs a warning and never fails
  the run.
- **Written paths are de-duplicated (order-preserving) before opening/reporting.**
  The underlying same-second, same-model filename collision is pre-existing and
  out of scope; this feature only avoids double-opening and an overstated count.
- **No layer-boundary changes.** `shift(1)`, warmup truncation, resampling, and
  `validate_frequency_compatibility` are untouched. This feature only adds a
  post-write side effect to the Orchestrator's existing Excel handling.
- **No new arrow or em-dash glyphs** in new code, logs, help text, or docs
  (house preference). Do not "fix" the pre-existing arrow in the debug-write
  print line here.

---

## Files to Modify

- `src/tassall/presentation/excel.py` - `render` returns `Path`.
- `src/tassall/orchestrator.py` - `_open_file` helper; `import os/subprocess/sys`;
  `_dump_debug_excel` returns `Path | None`; `_finalize_excel_outputs` helper;
  `run_batch` gains `open_per_model` / `open_summary`, collects `written_paths`,
  delegates finalization; `_execute_loaded_run` appends written paths.
- `src/tassall/presentation/cli.py` - `_auto_open_per_model`; pass
  `open_per_model=` and `open_summary=True` into `run_batch`; `--excel-*`
  help-text note.
- `tests/presentation/test_cli_open.py` (new) - gate unit tests + `main()`
  wiring.
- `tests/test_orchestrator.py` - opening behaviour (mocked `_open_file`), dedup,
  `_dump_debug_excel` return, `_open_file` platform / OSError /
  CalledProcessError handling.
- `tests/presentation/test_excel.py` - `render` return-value assertion.
- `docs/USAGE.md` - note auto-open under the Excel flags (the examples block
  near lines 95-109 and the flag table near lines 347-349).
- `docs/layers/presentation.md` - mention auto-open in the Excel-output section.
- `docs/DECISIONS.md` - addendum (newest-first): auto-open on by default, the
  no-target-expanded gate, summary-always-on-CLI, opt-in at the API boundary, no
  opt-out. Do not edit prior entries.

## Files to Leave Alone

- All `configs/*` and layer contracts (`contracts.py`).
- `write_batch_summary` internals (it already returns its `Path`).
- Any `shift` / warmup / resampling / validation code path.
- The pre-existing arrow glyph in the debug-write print line.
