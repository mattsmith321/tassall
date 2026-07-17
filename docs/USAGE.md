# Running TASSALL

Task-oriented quick reference for running backtests. `tassall --help` is
always the authoritative flag reference (the parser epilog includes the
full grammar and format tables) — this doc exists so common invocations
don't have to be re-derived each time.

Where detail lives: CLI internals and output products in
`docs/layers/presentation.md`; target resolution grammar and config layout
in `docs/layers/model_store.md`.

---

## Entry Point

`tassall` is a console script (`[project.scripts]` in `pyproject.toml` →
`tassall.presentation.cli:main`). It exists after an editable install:

```powershell
.venv\Scripts\Activate.ps1
python -m pip install -e .[dev]     # once per environment
tassall --help
```

There is no `python -m tassall.orchestrator` entry point — the CLI is the
only way to run from the command line.

---

## Targets

```
NAME              bare section name — ambiguous matches across files all
                  run, each tagged with its source file
file.ini          every section in that file
file.ini:SECTION  exactly one model, always unambiguous
--all             every model in every scanned reference/private file
```

`--all` cannot be combined with explicit targets. Resolution scans
`configs/reference/` and `configs/private/` (skipping `defaults.ini`,
`backfills.ini`, `configs/test/`).

---

## Common Recipes

```powershell
# Single model / several models
tassall TDM
tassall TDM ADM

# Everything in one file / one exact section
tassall assets.ini
tassall assets.ini:VFINX

# Preview what would run, without running it
tassall --all --dry-run

# Formatted Excel workbook per run
tassall TDM --generate-excel

# One consolidated summary workbook for the whole batch (one row per run)
tassall tdm-variants.ini --summary-excel

# Bypass the market data cache (force fresh fetch)
tassall TDM --force-refresh

# Debug: verbose logging / raw layer DataFrames dumped to Excel
tassall TDM --debug
tassall TDM --dump-excel
```

---

## Parameter Overrides — `--set`

Applies a fixed override to every run in the batch. Repeatable. Values are
coerced to the model field's declared type:

```
date       start_date=1872-01-01
float      start_balance=50000
int        num_assets=2
str        trading_frequency=ME
list[int]  lbp_lengths=3,6,12
```

```powershell
tassall TDM --set start_date=1872-01-01 --set start_balance=50000
```

---

## Parameter Sweeps — `--sweep`

Expands one model into many runs, one per value combination. Repeatable
(multiple `--sweep` args, or multiple globs in one, produce the cross
product). Requires the resolved target set to contain **exactly one**
model — use `file.ini:SECTION` to disambiguate.

Glob formats:

```
[lo-hi]       inclusive integer range, step 1
[lo-hi:step]  inclusive integer range with step
{a,b,c}       explicit integer value list
```

```powershell
tassall TDM --sweep lbp_lengths=[1-12]
tassall TDM --sweep lbp_lengths=[1-3] [1-3]                    # 9 runs
tassall TDM --sweep lbp_lengths=[1-3] --sweep lbp_weights=[1-3] # 9 runs
tassall TDM --sweep lbp_lengths=[1-12] --set start_date=1872-01-01
```

---

## Flags at a Glance

| Flag | Effect |
|------|--------|
| `--all` | Run every model in every scanned reference/private file |
| `--dry-run` | Resolve and print the run list without executing |
| `--config-dir DIR` | Directory to search for model INI files |
| `--force-refresh` | Bypass the market data cache |
| `--debug` | DEBUG-level logging |
| `--dump-excel` | Raw layer DataFrames → `outputs/{model}_debug_{timestamp}.xlsx` |
| `--generate-excel` | Presentation workbook → `outputs/{model}_Results_{timestamp}.xlsx` |
| `--summary-excel` | Batch summary workbook → `outputs/{batch_run_id}_Summary.xlsx` |
| `--set PARAM=VALUE` | Fixed override for all runs (repeatable) |
| `--sweep PARAM=GLOB` | Expand one model into a parameter sweep (repeatable) |

All Excel output lands in `outputs/` (gitignored).

---

## Environment Variables

| Variable | Purpose |
|----------|---------|
| `FRED_API_KEY` | FRED source (read by the `fredapi` library) |
| `TIINGO_API_KEY` | Tiingo source (free tier at tiingo.com) |
| `TASSALL_DEBUG=1` | DEBUG-level logging from startup (before `--debug` is parsed) |

PowerShell syntax for setting/persisting env vars: see
`docs/CHEATSHEET.md`.
