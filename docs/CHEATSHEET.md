# Tassall — PowerShell Command Cheat Sheet

---

## Virtual Environment

```powershell
# Activate
.venv\Scripts\Activate.ps1

# Deactivate
deactivate

# Create from scratch (if needed)
python -m venv .venv
```

---

## Python / pip

```powershell
# Always use python -m pip on Windows (not bare pip)
python -m pip install <package>
python -m pip install -e .[dev]          # editable install with dev deps
python -m pip install -e .               # editable install, no dev deps
python -m pip list                       # show installed packages
python -m pip show <package>             # version + location of a package
python -m pip freeze > requirements.txt  # snapshot current env
```

---

## Running Tassall

```powershell
# Options
tassall [-h] [--config-dir CONFIG_DIR] [--force-refresh] [--debug] [--dump-excel] [--generate-excel] models [models ...]

# Run CLI entry point (after editable install)
tassall TDM

# Run CLI and generate Excel output
tassall TDM --generate-excel

# Force market data updates (ignore cache)
tassall TDM --force-refresh

# Run multiple models at once
tassall TDM-ETF TDM-VMF TDM-PV

# Run orchestrator via module
python -m tassall.orchestrator models TDM

# Run orchestrator with Excel debug dump
python -m tassall.orchestrator models TDM --dump-excel

```

---

## pytest

```powershell
# Run all tests
python -m pytest tests/ -v

# Run a specific test file
python -m pytest tests/signals/test_signals.py -v

# Run a specific test by name (substring match)
python -m pytest tests/ -v -k "test_gate1"

# Run and stop on first failure
python -m pytest tests/ -v -x

# Run with short traceback
python -m pytest tests/ --tb=short

# Run and show slowest 10 tests
python -m pytest tests/ --durations=10

# Run a specific layer's tests
python -m pytest tests/indicators/ -v
python -m pytest tests/signals/ -v
python -m pytest tests/decisions/ -v
python -m pytest tests/allocation/ -v
python -m pytest tests/simulation/ -v
python -m pytest tests/analytics/ -v
```

---

## Git

```powershell
# Daily workflow
git status
git diff
git add -A
git commit -m "message"
git push

# Review recent commits
git log --oneline -10

# Undo last commit (keep changes staged)
git reset --soft HEAD~1

# Discard all local changes
git checkout -- .

# Create and switch to new branch
git checkout -b feature/my-feature

# Switch branches
git checkout main

# Pull latest
git pull
```

---

## File / Text Search (PowerShell grep equivalent)

```powershell
# Search across src, tests, docs — the correct Tassall pattern
Get-ChildItem -Path src,tests,docs -Recurse -Include "*.py","*.md" | Select-String -Pattern "your_pattern"

# Search only Python files in src
Get-ChildItem -Path src -Recurse -Include "*.py" | Select-String -Pattern "your_pattern"

# Case-insensitive search
Get-ChildItem -Path src,tests -Recurse -Include "*.py" | Select-String -Pattern "your_pattern" -CaseSensitive:$false

# Show matching filenames only (no line content)
Get-ChildItem -Path src,tests -Recurse -Include "*.py" | Select-String -Pattern "your_pattern" | Select-Object -ExpandProperty Path | Sort-Object -Unique
```

> ⚠️ `Select-String -Recurse` is **not valid** on Windows — always use `Get-ChildItem ... | Select-String`.

---

## Filesystem Utilities

```powershell
# List directory tree (2 levels)
tree /F /A | more

# Show file contents
Get-Content src\tassall\contracts.py

# Count lines in a file
(Get-Content src\tassall\contracts.py).Count

# Find large files (e.g. debug Excel outputs)
Get-ChildItem -Path outputs -Recurse | Sort-Object Length -Descending | Select-Object -First 10 Name, Length
```

---

## Environment Variables

```powershell
# set the FRED API key for your current session
$env:FRED_API_KEY = "your_api_key_here"

# persist across sessions (so you don't have to set it each time)
[System.Environment]::SetEnvironmentVariable("FRED_API_KEY", "your_api_key_here", "User")
```

---

## Project Structure Quick Reference

```
tassall/
├── src/tassall/          ← source root
│   ├── contracts.py      ← ALL dataclasses live here
│   ├── orchestrator.py
│   ├── strategies/
│   ├── market_data/
│   ├── indicators/
│   ├── signals/
│   ├── decisions/
│   ├── allocation/
│   ├── simulation/
│   ├── analytics/
│   └── presentation/
├── tests/                ← mirrors src/tassall/
├── configs/
│   ├── defaults.ini
│   └── reference/        ← canonical model INI files
├── data/                 ← gitignored (cache/, custom/)
└── outputs/              ← gitignored (Excel dumps etc.)
```

---

## Build Status (current)

| Layer        | Status           |
|--------------|------------------|
| Market Data  | ✅ Complete       |
| Model Store  | ✅ Complete       |
| Indicator    | ✅ Complete       |
| Signal       | ✅ Complete       |
| Decision     | 🔲 Stub only     |
| Allocation   | 🔲 Stub only     |
| Simulation   | 🔲 Stub only     |
| Analytics    | 🔲 Stub only     |
| Presentation | 🔲 Stub only     |


## Claude Code

1. Move the doc into the repo (I can't write into your actual repo from here):
```
Copy the *_FEATURE.md into docs\claude_code\ from your downloads
```

2. Open a standalone (non-admin) PowerShell window, cd into the repo root, and start Claude Code in plan mode:
```
cd C:\Users\matts\Projects\tassall
claude --permission-mode plan --verbose
```

3. Your one-liner, typed into the interactive session:
```
Read AGENTS.md first, then execute the doc at docs/claude_code/MULTI_SECTION_MODEL_STORE_FEATURE.md
```

4. Review the plan it proposes. Since you started in plan mode, it'll show you the intended changes and wait for approval before touching anything — approve (or push back) before it executes.

5. After it finishes, your test run:
```
pytest -x
```