# Tassall — PowerShell Command Cheat Sheet

Personal quick reference for commands that aren't used often enough to
memorize. Project documentation lives elsewhere:

- Running backtests (`tassall` CLI): `docs/USAGE.md`
- Architecture / layer stack: `docs/ARCHITECTURE.md` + `docs/layers/`
- Build status and agent guardrails: `docs/AGENTS.md`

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

## pytest

```powershell
# Run all tests in repo (includes utilities/)
python -m pytest -v 

# Run all src/ tests (excludes utilities/)
python -m pytest tests/ -v

# Run one layer's tests (folder mirrors src/tassall/)
python -m pytest tests/signals/ -v

# Run a specific test file
python -m pytest tests/signals/test_signals.py -v

# Run a specific test by name (substring match)
python -m pytest tests/ -v -k "test_gate1"

# Stop on first failure
python -m pytest tests/ -v -x

# Short traceback
python -m pytest tests/ --tb=short

# Show slowest 10 tests
python -m pytest tests/ --durations=10
```

---

## Git / GitHub Workflow

### Quick edits (small / low-stakes → straight to main)

Not every change needs a branch + PR. A doc tweak, a typo fix, or this
cheatsheet itself can go straight to main.

```powershell
git status                     # what changed, and which branch you're on
git diff                       # review unstaged changes
git add -A                     # stage everything (modified + new)
git commit -m "docs: message"  # type prefix: feat / fix / docs / chore
git push
```

### Feature branch -> PR -> merge -> sync (the full loop)

Reserve this for code, features, or anything you'd want reviewed or
CI-checked. Run each line on its own so a failure is easy to spot.

**Start the change:**
```powershell
git checkout main
git pull origin main               # get main current before branching
git checkout -b feat/short-name    # feat/ fix/ docs/ chore/
```

**Commit and push:**
```powershell
git add -A
git commit -m "feat: short message"
git push -u origin feat/short-name # -u tracks origin; later pushes are just `git push`
```

**Open the PR** (then merge it in the GitHub web UI):
```powershell
gh pr create --base main           # or click the link GitHub prints after the push
```

**After merging — sync local main (one line at a time):**

The remote branch **deletes itself** on merge (repo setting: *Automatically
delete head branches* is on). So these steps only tidy your LOCAL machine.

```powershell
git checkout main              # switch back to main
git pull origin main           # pull the merge down; local main now has it
git branch -d feat/short-name  # delete your LOCAL branch (safe delete: refuses if unmerged)
git fetch --prune              # drop the now-dead origin/feat/short-name tracking ref
git checkout main; git pull    # one-liner to sync with main
```

> You do **not** need `git push origin --delete <branch>` — GitHub removes the
> remote branch automatically when the PR merges.

### Handy one-offs

```powershell
git log --oneline -10          # last 10 commits, one line each
git branch                     # list local branches (* = current)
git reset --soft HEAD~1        # undo last commit, keep changes staged
git restore <file>             # discard uncommitted changes to one file
git checkout -- .              # discard ALL local changes (careful)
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
Get-ChildItem -Path output -Recurse | Sort-Object Length -Descending | Select-Object -First 10 Name, Length
```

---

## Environment Variables

Which variables TASSALL uses (API keys, debug switch): see
`docs/USAGE.md`. PowerShell mechanics:

```powershell
# Set for the current session only
$env:FRED_API_KEY = "your_api_key_here"

# Persist across sessions (so you don't have to set it each time)
[System.Environment]::SetEnvironmentVariable("FRED_API_KEY", "your_api_key_here", "User")
```

---

## Claude Code

Feature-doc workflow (write the spec first, then hand it to Claude Code):

1. Put the spec doc in the repo, e.g. `docs\specs\YYYY-MM-DD-<token>-<descriptor>.md`
   (see `docs/AGENTS.md` → "Type Vocabulary & Naming").

2. In a standalone (non-admin) PowerShell window, start Claude Code in
   plan mode from the repo root:
```powershell
cd C:\Users\matts\Projects\tassall
claude --permission-mode plan --verbose
```

3. In the interactive session:
```
Read AGENTS.md first, then execute the doc at docs/specs/YYYY-MM-DD-<token>-<descriptor>.md
```

4. Review the proposed plan — plan mode waits for approval before touching
   anything. Approve or push back before it executes.

5. After it finishes:
```powershell
python -m pytest tests/ -x
```
