# DECISIONS.md — Architectural Decision Log

This file records key architectural decisions made during the design and development
of TASSALL. Each entry captures what was decided, why, and what was explicitly rejected.

Entries are in reverse chronological order (newest first).

---

## [2026-03] Naming and Terminology Corrections

### strategy_store → model_store
**Decision:** The layer previously named `strategy_store` is renamed to `model_store`.
This affects the folder (`src/tassall/model_store/`), the entry point file
(`model_store.py`), and the class (`ModelStoreLayer`).
**Rationale:** The project enforces a strict Strategy vs. Model terminology distinction
(strategy = algorithm/code, model = parameterized config). Naming the config-loading
layer `strategy_store` directly contradicted that distinction and caused confusion when
reasoning about where model configuration belongs. The layer's sole concern is loading
and saving `ModelConfig` objects — it has no relationship to strategy code.
**Rejected:** Keeping `strategy_store` — the name actively undermines the documented
terminology contract and creates confusion for both developers and agents.



### python -m pip over bare pip on Windows
**Decision:** Always invoke pip as `python -m pip` — never bare `pip`.
**Rationale:** On Windows, the system Python's `pip.exe` can appear on PATH before the
venv's pip even when the venv is activated, causing packages to install into the wrong
location. Using `python -m pip` guarantees the pip associated with whichever `python`
is active is used. Since `python` correctly resolves to the venv on this machine,
`python -m pip` always installs into the venv.
**Rejected:** Bare `pip` — unreliable on Windows due to PATH ordering; discovered through
direct experience during initial project setup.

### Shared test fixtures in conftest.py
**Decision:** Shared pytest fixtures live in `tests/conftest.py`. The first fixture added
is `basic_model_config` — a minimal valid `ModelConfig` reusable across all test files.
**Rationale:** pytest automatically discovers `conftest.py` and makes its fixtures available
to all tests without any import statement. Centralizing fixtures prevents duplicated setup
code across test files and ensures tests use a consistent baseline config.
**Rejected:** Defining fixtures inside individual test files — causes duplication and drift
as the number of test files grows.

---

## [2026-03] Project Structure and Tooling Setup

### src/ layout adopted (not flat layout)
**Decision:** The Python package lives at `src/tassall/`, not `tassall/` at the repo root.
**Rationale:** The `src/` layout prevents accidental imports of source files during testing
and is the modern Python standard used by all well-maintained Python projects.
**Rejected:** Flat layout (`tassall/` at root) — simpler to look at but causes subtle import
bugs during testing and is considered legacy practice.

### pyproject.toml only — no setup.py, no requirements.txt
**Decision:** `pyproject.toml` is the single source of truth for dependencies, metadata,
and tool configuration.
**Rationale:** Modern Python standard (PEP 517/518). `requirements.txt` is a legacy pattern.
`setup.py` is superseded.
**Rejected:** `requirements.txt` — still common but not the correct modern approach for
a project with `pyproject.toml`.

### Layer entry points named after their folder
**Decision:** Each layer package has an entry point file named after the folder:
`indicators/indicators.py`, `signals/signals.py`, etc.
**Rationale:** Avoids the tab-confusion of every entry point being called `layer.py`.
The folder/file name duplication is an established Python convention (see stdlib: `os/os.py`).
**Rejected:** `layer.py` as the entry point name — descriptive but creates identical
filenames across all packages, causing confusion in editor tabs and agent context.

---

## [2026-03] Core Architecture Decisions

### contracts.py — single flat file at package root
**Decision:** All typed dataclasses (`PriceData`, `ModelConfig`, `IndicatorData`, etc.)
live in `src/tassall/contracts.py`. Every layer imports from `tassall.contracts`.
**Rationale:** These are shared layer contracts, not layer-private implementation details.
Centralizing them makes the contract boundaries explicit and prevents layers from
quietly defining their own types that drift from the agreed contracts.
**Rejected:** Scattering dataclasses into individual layer packages — makes contract
boundaries implicit and creates circular import risks.

### Strategy vs. Model — enforced terminology distinction
**Decision:** "Strategy" means the algorithm (code). "Model" means a parameterized
instance of a strategy (configuration). These terms are not interchangeable.
**Rationale:** The distinction maps directly to the code structure: strategy = class,
model = constructor arguments. Blurring the terminology leads to blurring in code.
**Rejected:** Using "strategy" for both concepts (common informal usage) — causes
confusion when discussing model configs vs. strategy implementations.

### Strategy registry dict — not an enum, not a string switch
**Decision:** Strategy resolution uses a registry dict in `src/tassall/strategies/__init__.py`
mapping string keys to strategy classes.
```python
STRATEGY_REGISTRY: dict[str, type[BaseStrategy]] = {
    "XDM": ExtendedDualMomentum,
}
```
**Rationale:** Registry keys are stable external contracts; class names are internal.
Decouples INI config files from implementation class names. Fails fast with a clear
error for unknown keys. First step toward a plugin system.
**Rejected:** Enum — closed set, requires changes in two places per new strategy,
wrong tool for an open-ended extensible list.
**Rejected:** String switch / if-elif chain — not extensible, not pluggable.

### shift(1) owned exclusively by Allocation layer
**Decision:** The 1-period lag that prevents look-ahead bias is applied once, in the
Allocation layer, and nowhere else.
**Rationale:** Having the shift in one place makes it auditable. `weights[t]` is always
and provably driven by `decisions[t-1]`. No layer above Allocation applies any shift.
**Rejected:** Applying the shift in Signal or Decision layer — distributes the
look-ahead bias prevention across multiple layers, making it harder to audit.

### Warmup truncation owned exclusively by Simulation layer
**Decision:** Warmup rows are dropped once, in the Simulation layer, when producing
`BacktestResult`. All upstream layers operate on the full window including warmup.
**Rationale:** Warmup data is needed for valid indicator computation and for debugging.
A single truncation point is auditable and prevents accidental early truncation from
corrupting indicator calculations.
**Rejected:** Truncating in Market Data or Indicator layer — would corrupt downstream
indicator calculations that depend on warmup window data.

---

## [2026-03] Configuration and Data Management

### One INI file per model
**Decision:** Each model gets its own INI file (`tdm.ini`, `adm.ini`, etc.).
A shared `defaults.ini` provides the `[DEFAULT]` section baseline.
**Rationale:** One file per model maps cleanly to a future database migration (each
file is essentially a row). Easier to version, diff, and manage individually.
**Rejected:** One giant INI file with all models — hard to diff, hard to selectively
gitignore, does not map to a DB schema.

### configs/private/ — gitignored proprietary models
**Decision:** Proprietary model configs live in `configs/private/`, which is gitignored.
`configs/reference/` holds canonical published model definitions and is committed.
**Rationale:** Separates publicly shareable reference implementations from proprietary
models that represent significant investment and should not be published.
**Rejected:** Storing all configs in one folder with selective gitignore patterns —
fragile and easy to accidentally commit a private file.

### data/ entirely gitignored — both cache and custom
**Decision:** `data/cache/` (fetched market data) and `data/custom/` (user-supplied data)
are both gitignored. Neither is committed.
**Rationale:** Fetched data is reproducible on demand. Custom data is often not owned
by the developer and cannot be published. Neither belongs in version control.
**Rejected:** Committing sample/test market data — creates licensing ambiguity and
bloats the repository.

### Indicator data is not cached
**Decision:** Only raw price data (CSVs) is cached. Indicator calculations are always
recomputed from cached prices.
**Rationale:** Indicator recalculation is fast. Caching indicators adds significant
complexity (cache invalidation when parameters change, cache format versioning).
**Rejected:** Caching indicator results — the complexity cost outweighs the performance
benefit given current computation speeds.
