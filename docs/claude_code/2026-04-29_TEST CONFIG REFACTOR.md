# TEST CONFIG REFACTOR — KICKOFF DOC

**Session goal:** Create `configs/test/` with static PV-sourced test INI files and a
shared `tests/fixtures.py` module, then update tests that need a named realistic model
to use those fixtures.

**Zero changes to `src/`.** All existing tests must pass before and after.

---

## Context

Read `AGENTS.md` before touching any files. The full architectural reference is in
`docs/ARCHITECTURE.md`. The decision log is in `docs/DECISIONS.md`.

**Current problem:** Tests construct `Model` objects inline via local `make_model()`
helpers. There is no canonical, named, committed test config that represents a realistic
XDM model shape. As new strategies are added, each test file will drift further from a
shared definition of "a valid TDM-shaped model."

**Goal:** Establish `configs/test/TDM-TEST.ini` as the canonical test config for
XDM-family tests, backed by a `tests/fixtures.py` loader. Tests that need a realistic
named model use the fixture. Tests that need an anonymous minimal model keep their local
helpers — do not touch those.

---

## What to Build

### 1. `configs/test/TDM-TEST.ini`

Create the `configs/test/` directory and this file. It is **committed** (not gitignored).

Use `configs/reference/TDM.ini` as the template for INI structure and field names.
Use `configs/defaults.ini` to understand which fields can be inherited vs must be
explicit in the file.

**Field values for TDM-TEST:**

| Field | Value | Notes |
|---|---|---|
| `name` | `TDM-TEST` | |
| `description` | `Traditional Dual Momentum — test fixture` | |
| `strategy` | `XDM` | same as TDM reference |
| `source` | `PV` | model-level default source; avoids `PV:` prefix on every ticker |
| `link` | *(omit or leave blank)* | not needed for test config |
| `offensive_tickers` | `VFINX, VGTSX` | same tickers as TDM reference; bare names, source resolved from model-level `source` |
| `defensive_tickers` | `VBMFX` | same as TDM reference |
| `possession_tickers` | *(empty)* | same as TDM reference |
| `risk_free_ticker` | `CASH` | same as TDM reference |
| `benchmark_ticker` | `VFINX` | same as TDM reference |
| `lbp_lengths` | `12` | same as TDM reference |
| `lbp_units` | `M` | same as TDM reference |
| `lbp_weights` | `100` | same as TDM reference |
| `lbp_weighting` | `PERF` | same as TDM reference |
| `num_assets` | `1` | same as TDM reference |
| `trading_frequency` | `ME` | same as TDM reference |
| `start_date` | `2003-01-01` | shorter window than TDM reference (1998); avoids data edge cases |
| `end_date` | `2022-12-31` | closed window; fully available, avoids recent trailing gaps |
| `start_balance` | `10000` | same as TDM reference |

**How source resolution works:** `ModelStore._hydrate()` reads `source` first (line 130
in `model_store.py`) and uses it as the default for all ticker parsing. Bare ticker
names in the INI inherit the model-level `source`. This means `PV` is never validated
against the `SOURCE_REGISTRY` at parse time — only at fetch time — so tests that load
the model without fetching data will not fail due to the PV source being absent.

**Rationale for PV source:** PV data is the gold standard used throughout PV-verification.
Test configs must match that source so any test asserting numerical results can be traced
back to verified data.

**Rationale for shorter date window:** Reduces fetch time and avoids data availability
edge cases at the boundaries. 2003–2022 gives 20 years of fully available data for all
three tickers.

### 2. `tests/fixtures.py`

Create this file at the `tests/` root (same level as `conftest.py`).

```python
"""
tests/fixtures.py — Shared named test model fixtures.

These are realistic, named model configs loaded from configs/test/.
Use these when a test needs a model that represents a real strategy shape.

Do NOT use these for unit tests that need controlled minimal inputs —
those tests should keep their own local make_model() helpers. This file
is for integration-adjacent tests that need a named, stable, realistic
model, not for layer-mechanics tests that need controlled synthetic data.

Adding a new strategy:
    1. Create configs/test/{STRATEGY}-TEST.ini
    2. Add a load_test_model("{STRATEGY}-TEST") call below
    3. Export the constant in __all__
"""
from __future__ import annotations

from pathlib import Path

from tassall.contracts import Model
from tassall.model_store.model_store import ModelStore

_TEST_CONFIG_DIR = Path("configs/test")


def load_test_model(name: str) -> Model:
    """Load a named model from configs/test/."""
    return ModelStore().load(name, config_dir=_TEST_CONFIG_DIR)


# ---------------------------------------------------------------------------
# Pre-loaded constants — import these directly in tests
# ---------------------------------------------------------------------------

TDM_TEST: Model = load_test_model("TDM-TEST")

__all__ = [
    "load_test_model",
    "TDM_TEST",
]
```

### 3. Update `tests/test_model_store.py`

`TestTDMLoad` loads from `configs/reference/` and asserts real TDM field values.
**Leave `TestTDMLoad` exactly as-is.** It is a regression guard for the reference config
and must not be modified.

Add a **new class** `TestTDMTestLoad` after the existing `TestTDMLoad` class:

```python
# ---------------------------------------------------------------------------
# Test config loading — TDM-TEST
# ---------------------------------------------------------------------------

class TestTDMTestLoad:
    """Verifies that the TDM-TEST fixture config loads and has expected fields."""

    def test_loads_without_error(self):
        from tests.fixtures import TDM_TEST
        assert isinstance(TDM_TEST, Model)

    def test_identity_fields(self):
        from tests.fixtures import TDM_TEST
        assert TDM_TEST.name == "TDM-TEST"
        assert TDM_TEST.strategy == "XDM"

    def test_universe_tickers(self):
        from tests.fixtures import TDM_TEST
        assert [t.ticker for t in TDM_TEST.offensive_tickers] == ["VFINX", "VGTSX"]
        assert [t.ticker for t in TDM_TEST.defensive_tickers] == ["VBMFX"]
        assert TDM_TEST.possession_tickers == []

    def test_pv_sources(self):
        from tests.fixtures import TDM_TEST
        # source = PV at model level flows through to all TickerConfig.source fields
        assert all(t.source == "PV" for t in TDM_TEST.offensive_tickers)
        assert all(t.source == "PV" for t in TDM_TEST.defensive_tickers)
        assert TDM_TEST.risk_free_ticker.source == "PV"
        assert TDM_TEST.benchmark_ticker.source == "PV"

    def test_lbp_fields(self):
        from tests.fixtures import TDM_TEST
        assert TDM_TEST.lbp_lengths == [12]
        assert TDM_TEST.lbp_units == ["M"]
        assert TDM_TEST.lbp_weights == [100]
        assert TDM_TEST.lbp_weighting == "PERF"

    def test_date_window(self):
        from tests.fixtures import TDM_TEST
        from datetime import date
        assert TDM_TEST.start_date == date(2003, 1, 1)
        assert TDM_TEST.end_date == date(2022, 12, 31)

    def test_warmup_periods_derived(self):
        from tests.fixtures import TDM_TEST
        assert TDM_TEST.warmup_periods == 12
```

### 4. Audit other test files — replace inline TDM-shaped models where appropriate

Go through every test file and apply this rule:

**Replace with fixture** if the test is constructing a model that is explicitly
TDM-shaped — meaning it has VFINX/VGTSX/VBMFX tickers by name, or has a comment
indicating it represents TDM, or is loading from `configs/reference/`.

**Leave alone** if the test is building a minimal anonymous model to test layer
mechanics — wrong number of tickers, synthetic price data, short date ranges, or
using SPY/EFA/IEF as generic placeholders. The local `make_model()` helpers in
`test_indicators.py`, `test_signals.py`, `test_allocation.py`, `test_decisions.py`,
`test_simulation.py`, `test_lbp.py`, and `test_orchestrator.py` are almost certainly
in this category. **Do not touch them unless a specific instance is unambiguously
TDM-shaped.**

**When in doubt, leave it alone.** The goal is to add a fixture layer, not to
aggressively refactor all test helpers.

Specific known targets to evaluate:
- `test_model_store.py` — handled above (add `TestTDMTestLoad`, leave `TestTDMLoad`)
- `test_coverage.py` — check whether it references TDM by name; if so, evaluate
- `test_analytics.py` — contains `TestPVVerification` with hardcoded golden values;
  check if it loads TDM from reference configs; **do not change golden values under
  any circumstances**

### 5. Update `AGENTS.md`

Add the following section after the existing `configs/private/` section:

```markdown
### configs/test/
- Committed (not gitignored) — test model INI files used in tests
- Naming convention: `{STRATEGY}-TEST.ini` (e.g. `TDM-TEST.ini`, `ADM-TEST.ini`)
- These are realistic model shapes but NOT real backtest configs:
  - Use the same tickers and source as the reference model (PV source for PV-verified models)
  - Use a shorter, closed date window (e.g. 2003-01-01 to 2022-12-31) to avoid data edge cases
- Load via `tests/fixtures.py` — do not construct Model objects inline when a named
  fixture exists and the test needs a realistic model shape
- Add a new entry here and in `tests/fixtures.py` whenever a new strategy test config
  is created

### tests/fixtures.py
- Single source of truth for named test model constants (`TDM_TEST`, etc.)
- Import pattern: `from tests.fixtures import TDM_TEST`
- Add a new constant here whenever a new `configs/test/` INI file is created
- Do NOT put anonymous/minimal model helpers here — those stay local to each test file
- The pre-loaded constants at module level are intentional — they catch INI parse errors
  at import time rather than mid-test
```

---

## Verification Steps

Run these in order. All must pass.

```powershell
# 1. Confirm test suite is green before starting (baseline)
python -m pytest tests/ -v

# 2. After creating configs/test/TDM-TEST.ini and tests/fixtures.py:
python -c "from tests.fixtures import TDM_TEST; print(TDM_TEST.name, TDM_TEST.strategy, [t.ticker for t in TDM_TEST.offensive_tickers])"

# 3. After all changes — full suite must still be green
python -m pytest tests/ -v

# 4. Confirm reference TDM still loads (regression check — must not have changed)
python -c "from tassall.model_store.model_store import ModelStore; from pathlib import Path; m = ModelStore().load('TDM', Path('configs/reference')); print(m.name, m.strategy, [t.ticker for t in m.offensive_tickers])"
```

Expected output of step 2:
```
TDM-TEST XDM ['VFINX', 'VGTSX']
```

Expected output of step 4:
```
TDM XDM ['VFINX', 'VGTSX']
```

---

## Hard Constraints

- **Zero changes to `src/`** — this is test infrastructure only
- **Do not touch `configs/reference/`** — those are PV-verified reference configs
- **Do not consolidate INI files** — one file per model is an architectural decision
- **`TestTDMLoad` in `test_model_store.py` must remain byte-for-byte unchanged**
- **Golden values in `TestPVVerification` in `test_analytics.py` must not change**
- **Do not rename or remove any existing `make_model()` helper functions**
- **If uncertain whether a `make_model()` call should be replaced, leave it alone**

---

## Files to Create

- `configs/test/TDM-TEST.ini` *(new directory + file)*
- `tests/fixtures.py` *(new)*

## Files to Modify

- `tests/test_model_store.py` — add `TestTDMTestLoad` class only; leave everything else
- `AGENTS.md` — add `configs/test/` and `tests/fixtures.py` sections
- Any test file where a model is constructed inline specifically to represent TDM
  *(audit first; change only confirmed cases; when in doubt, leave it alone)*

## Files to Leave Alone

- Everything in `src/`
- `configs/reference/` and `configs/defaults.ini`
- `tests/conftest.py`
- All local `make_model()` helpers in layer test files