# Rename Excel Output Flags to `excel-*` Prefix — Refactor Proposal

**Status:** Approved for implementation (naming decisions settled 2026-07-28;
v2 folds in Codex review — 2026-07-28)
**Author:** Matt Smith (with design discussion assist from Claude)
**Date:** 2026-07-28
**Issue:** #87 — refactor: rename Excel output flags to excel-* prefix

---

## 1. Context

The CLI exposes three Excel-related flags that grew independently over time and
share no common prefix:

- `--dump-excel` — raw per-layer DataFrames for debugging
  (`{model}_Results_{ts}_Debug.xlsx`)
- `--generate-excel` — the original flag; writes the formatted per-model
  presentation workbook (`{model}_Results_{ts}.xlsx`)
- `--summary-excel` — the consolidated batch summary workbook

The flags work correctly. The problem is ergonomic: they do not group under a
common prefix, so they are hard to recall and do not surface together in help or
tab-completion. `--generate-excel` is also the weakest name — it was fine as the
sole Excel flag, but "generate" no longer distinguishes it from the other two
Excel outputs.

This is a pure naming/ergonomics change. No output file, workbook content, or
runtime behavior changes.

## 2. Decision — the renames

| Current | New | Writes |
|---|---|---|
| `--dump-excel` | `--excel-dump` | Raw per-layer DataFrames (`{model}_Results_{ts}_Debug.xlsx`) |
| `--generate-excel` | `--excel-results` | Formatted per-model workbook (`{model}_Results_{ts}.xlsx`) |
| `--summary-excel` | `--excel-summary` | Consolidated batch summary workbook |

`--excel-results` replaces the ambiguous `--generate-excel` because it mirrors
the output filename convention (`{model}_Results_{timestamp}.xlsx`), so the flag
and the file it produces reinforce each other and stay memorable.

Internal identifiers are renamed to match, top to bottom:

- `args.dump_excel` → `args.excel_dump`
- `args.generate_excel` → `args.excel_results`
- `args.summary_excel` → `args.excel_summary`
- Matching orchestrator keyword parameters (`dump_excel=`, `generate_excel=`,
  `summary_excel=`) rename in lockstep.

**Clean break — no deprecated aliases.** This is a single-user internal CLI;
keeping the old flags as hidden aliases adds parser surface and test burden for
no real benefit. The old names are removed outright.

## 3. Scope

### In scope

Live code:
- `src/tassall/presentation/cli.py` — the three `add_argument` definitions and
  the `args.*` passthrough into the orchestrator.
- `src/tassall/orchestrator.py` — the keyword parameter names on the batch entry
  point and every internal use.
- `src/tassall/market_data/sources/tiingo_source.py` — the module docstring
  (`tiingo_source.py:39`) names `--dump-excel`; update it to `--excel-dump`.
  (Confirmed a genuine live reference, not an unrelated string.)

Tests:
- `tests/test_orchestrator.py`
- `tests/presentation/test_cli_sweep.py`
- `tests/presentation/test_excel.py`
- `tests/strategies/test_buy_and_hold.py`

Docs (updated the same session):
- `docs/USAGE.md`
- `README.md`
- `docs/ARCHITECTURE.md`
- `docs/layers/presentation.md`
- `CLAUDE.md` — the Development Commands example (`tassall TDM --generate-excel`,
  `CLAUDE.md:90`) uses a renamed flag; update it to `--excel-results`.
- `docs/DECISIONS.md` — addendum recording the rename (see §4). The existing
  historical entry that names the old flags is left as-is.

### Out of scope

- Any change to workbook content, layout, filenames, or the code paths that
  produce them.
- Deprecated aliases or a migration/warning shim for the old flag names.
- Renaming any other CLI flag.
- Rewriting historical spec files under `docs/specs/*` that reference the old
  flag names — they are dated records and stay as written.

## 4. Decision supersession

`docs/DECISIONS.md` gets a **new dated addendum** (newest-first) noting the flag
rename and the `excel-*` prefix convention. The existing entries that mention the
old flag names are **not edited** — they remain accurate as of their own dates;
the new addendum supersedes them narratively.

## 5. Test coverage / acceptance criteria

1. Each of `--excel-dump`, `--excel-results`, `--excel-summary` parses and drives
   the same behavior the old flag did. Existing `--generate-excel` /
   `--summary-excel` wiring tests (`tests/presentation/test_cli_sweep.py:964`)
   rename to the new flags. Note that no current test covers the dump-wiring
   path, so add a **new** test asserting `--excel-dump` sets `excel_dump` and
   reaches the orchestrator.
2. The old flag names (`--dump-excel`, `--generate-excel`, `--summary-excel`) are
   removed. Add a **new** CLI test asserting each raises `SystemExit` with an
   argparse "unrecognized arguments" error (no current test covers this).
3. Internal identifiers (`args.excel_*`, orchestrator params) are renamed with no
   remaining reference to the old names in live code. A grep for the old flag
   strings and identifiers is clean **except** for three intentional cases:
   `docs/specs/*`; the pre-existing historical entry in `docs/DECISIONS.md` (the
   new addendum from §4 supersedes it narratively); and the negative-path
   rejection tests from §5.2, which must pass the old flag strings as literal
   inputs to assert they are now rejected.
4. Full test suite passes.
5. Help text (`tassall --help`) and all updated docs list the new flag names
   only (historical `docs/specs/*` and the old `docs/DECISIONS.md` entry
   excepted).

## 6. Explicitly deferred

Nothing. This is a self-contained rename with no follow-on work.
