# DECISIONS.md — Architectural Decision Log

This file records key architectural decisions made during the design and development
of TASSALL. Each entry captures what was decided, why, and what was explicitly rejected.

Entries are in reverse chronological order (newest first).

---

## [2026-03] Frequency-Aware Market Data Sources

### native_frequency on BaseSource — "D" default, "ME" for monthly adapters
**Decision:** `BaseSource` declares a `native_frequency: str = "D"` class variable.
Monthly-native adapters (e.g. `PortfolioVisualizerSource`) override it to `"ME"`.
**Rationale:** The system has multiple custom data sources that are natively monthly
(PortfolioVisualizer exports, and anticipated future custom sources). These must be
distinguished from daily sources so downstream layers can detect mismatches. Putting
the declaration on the adapter is the right home — the adapter is the authority on
what its data looks like.
**Rejected:** A flag in the INI config per ticker — redundant with what the adapter
already knows, and creates a second source of truth that can diverge.
**Rejected:** Inferring frequency from the data at runtime — fragile, and moves
responsibility out of the adapter that owns it.

### Month-end normalization in BaseSource._normalize()
**Decision:** When `native_frequency == "ME"`, `_normalize()` snaps all dates to
true calendar month-end via `pd.offsets.MonthEnd(0)` before returning. This applies
to all monthly-native adapters automatically.
**Rationale:** Monthly sources use inconsistent anchor dates — some use last business
day, some use mid-month export dates, some use month-start. Normalizing to true
calendar month-end in one place (the base class) removes the inconsistency entirely.
The rule is: last calendar day of the month, not last business day. `MonthEnd(0)` maps
any date in a month to its last calendar day, including dates that are already month-end
(no-op).
**Rejected:** Normalizing in each adapter's `_fetch_raw()` — already present in
`PortfolioVisualizerSource`, but relying on each adapter to remember is fragile.
Centralizing in `_normalize()` makes it automatic for all future monthly adapters.

### source_frequencies field on PriceData
**Decision:** `PriceData` gains a `source_frequencies: dict[str, str]` field mapping
each ticker to its source's `native_frequency`. Populated by `MarketData.fetch()` by
reading `registry[config.source].native_frequency` for each ticker.
**Rationale:** The Orchestrator needs this information to validate compatibility. It
belongs on `PriceData` because that is the contract object that crosses the boundary
between the Market Data layer and the Orchestrator. Passing the registry to the
Orchestrator or re-deriving frequency information after the fact would violate layer
boundaries.
**Rejected:** Passing the registry directly to the Orchestrator's validation logic —
the registry is a Market Data layer concern. The Orchestrator should receive a
self-contained answer, not have to re-query another layer's internals.

### MarketData accepts registry parameter
**Decision:** `MarketData.__init__` gains an optional `registry: dict | None = None`
parameter (defaults to `{}`). The Orchestrator passes its registry so `MarketData`
can look up `native_frequency` per source when building `source_frequencies`.
**Rationale:** The registry is already available at the Orchestrator level. Passing it
into `MarketData` is the minimal, backward-compatible change that gives `MarketData`
the information it needs without restructuring the layer.
**Rejected:** Storing `native_frequency` in `TickerConfig` — would duplicate information
that the adapter already owns, and would require every INI file to declare the frequency
of its sources.

### validate_frequency_compatibility — Orchestrator, post-fetch
**Decision:** `Orchestrator.validate_frequency_compatibility(prices, model)` is a
`@staticmethod` called immediately after `market_data.fetch()` in the run loop, before
any indicator computation. It raises `FrequencyCompatibilityError` (a `ValueError`
subclass) if monthly-native source data is combined with sub-monthly trading frequency
or sub-monthly LBP units.
**Rationale:** The full picture — source frequencies (from `PriceData`) and model
configuration (trading frequency, LBP units) — is only available after fetch. The
Orchestrator is the only place that holds both simultaneously. Placing the check here
means it runs once, early, with a clear error, rather than producing silently wrong
indicator results. The `@staticmethod` design makes the check testable without
constructing a full `Orchestrator` instance.
**Rejected:** Validation in the Model layer — the Model layer does not have access to
source frequency information at load time.
**Rejected:** Validation in the Indicator layer — too late (computation has already
started) and the wrong layer's concern.
**Rejected:** Scattering checks across multiple layers — a single validation point
is auditable and produces a single, clear error message.

### FrequencyCompatibilityError caught per-model in batch loop
**Decision:** `FrequencyCompatibilityError` is caught by the existing per-model
`except Exception` in `Orchestrator.run()`. One model's frequency incompatibility
does not abort the batch run.
**Rationale:** Consistent with the existing failure-isolation pattern for all model
errors. A mis-configured model should be reported and skipped, not halt a multi-model
run that includes other valid models.

---

## [2026-03] Naming and Terminology Corrections

### strategy_store → model_store → model_config → model_store (final)
**Decision:** This layer went through three renames. Final state: folder
`src/tassall/model_store/`, entry point `model_store.py`, class `ModelStore`,
dataclass `Model` (renamed from `ModelConfig` — see below).
**Rationale (strategy_store → model_store):** `strategy_store` contradicted the
Strategy vs. Model terminology distinction — the layer loads model configs, not
strategy code.
**Rationale (model_store → model_config):** `_store` suffix expressed mechanism
rather than concern. Every other layer is named after its concern, not its mechanism.
**Rationale (model_config → model_store, final):** Once the dataclass was renamed
from `ModelConfig` to `Model`, the tension that drove the `model_config` name
disappeared. `ModelStore` now unambiguously means "the store for Model objects,"
which is correct and clear. The `_store` suffix is appropriate here because this
layer is explicitly an abstraction over a persistence mechanism (INI files today,
database tomorrow).
**Rejected:** `ModelConfigLayer`, `ModelLoader` — suffix expresses mechanism or
scaffolding, not concern.
**Rejected:** `model_config` as final name — only made sense when the dataclass
was called `ModelConfig`; redundant once the dataclass was renamed to `Model`.

### ModelConfig dataclass → Model
**Decision:** The `ModelConfig` dataclass is renamed to `Model`.
**Rationale:** A model is a model. `ModelConfig` was inherited from the pattern of
storing parameters in a "config" object, influenced by the PortfolioVisualizer UI
calling the parameter page "Model Configuration." In the TASSALL architecture,
`Model` means exactly one thing: a parameterized instance of a strategy. The
`Config` suffix added no information and created naming tension with the layer
responsible for loading it. Removing it makes the terminology match the documented
definition precisely.
**Rejected:** Keeping `ModelConfig` — the `Config` suffix implies the object is
merely configuration plumbing rather than a first-class domain concept.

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
is `basic_model` — a minimal valid `Model` reusable across all test files.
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
**Decision:** All typed dataclasses (`PriceData`, `Model`, `IndicatorData`, etc.)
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

---

## [2026-03] Market Data

### SOURCE|TICKER syntax for INI ticker tokens
**Decision:** `|` is used as the source/ticker separator in INI ticker tokens.
Format: `[SOURCE|]TICKER[:VALID_FROM[:VALID_TO]]`
**Rationale:** `:` is already used for date bound segments. `|` is unambiguous.
**Rejected:** `:` as source separator — ambiguous with date bounds.
**Rejected:** Separate INI key per ticker — too verbose.

### TickerConfig.source always resolved at parse time
**Decision:** `TickerConfig.source` is always a populated string — never `None`.
Resolution from model-level default happens in `ModelStore._parse_ticker()`.
No fallback logic exists downstream.
**Rationale:** Eliminates a class of bugs where a ticker reaches the Fetcher without
a resolved source. The Fetcher just does `registry[config.source]`.

### Short registry keys — YF, FRED, PV
**Decision:** Registry keys are `YF`, `FRED`, `PV`. These are stable external contracts.
Cache directory structure uses the short key: `data/cache/YF/`, `data/cache/FRED/`, etc.
**Rationale:** Short keys reduce noise in INI files and cache paths. They are the external
contract — do not rename without a migration plan for all INI files and existing cache dirs.

### `touch` → `ni` on Windows
The general rule: any Unix file-creation command in docs or agent instructions should
be read as `ni` on Windows.

### `pytest.approx` scope limitation
Works for scalar and tuple comparisons; does not compose correctly with pandas Series
element-wise equality. Use `np.allclose()` for Series/array floating-point comparison
in tests.

### Test NaN injection must target label, not position
`iloc[:N]` in a test that involves date windowing is fragile because the rows may not
survive the window. Always inject by label (`df.loc["2016-06-01", "adj_close"] = nan`)
and assert the date is present in the result before checking the value.