# SET_TICKER_COERCION_BUGFIX.md

**Type:** Bugfix
**Files:** `src/tassall/presentation/cli.py`, `src/tassall/orchestrator.py`,
`configs/reference/ASSET-PV.ini`, `configs/reference/ASSET-YF.ini`,
`configs/reference/ASSET-LZP.ini`

---

## Problems

### Problem 1 — `--set offensive_tickers=VBMFX` crashes

```
TypeError: TickerConfig.__init__() missing 1 required positional argument: 'source'
```

In `_coerce_value()`, the `list` branch detects `list[TickerConfig]` and calls
`TickerConfig(v.strip())` — but `TickerConfig` requires both `ticker` and `source`.
There is no special handling for ticker list fields.

### Problem 2 — `ASSET-PV.ini`, `ASSET-YF.ini`, `ASSET-LZP.ini` wrong section headers

All three files have `[ASSET]` as the INI section header. `ModelStore.load("ASSET-PV")`
looks for `[ASSET-PV]` and raises `ModelError: section '[ASSET-PV]' not found`.
The section header must match the model name passed to `load()`.

---

## Architectural Decision: Source Is Not Overridable via CLI

**Decision:** Ticker overrides via `--set` or `--sweep` inherit the model's `source`
field. The `SOURCE|TICKER` prefix syntax is not a supported CLI feature. The model
INI is the single place source is declared.

**Rationale:** The model's `source` field exists precisely so source doesn't have to
be repeated on every ticker. CLI overrides should honour the same convention.
`_coerce_value()` runs before the model is loaded, so `source` is not available at
CLI parse time — resolution must happen in `_apply_overrides()` after load.

**Implication for implementation:** `_coerce_value()` returns raw strings for ticker
fields. `_apply_overrides()` in `orchestrator.py` resolves them to `TickerConfig`
using `model.source` after the model is loaded.

---

## Fix 1 — Correct INI Section Headers

In each file change the section header to match the filename stem:

- `configs/reference/ASSET-PV.ini`:  `[ASSET]` → `[ASSET-PV]`
- `configs/reference/ASSET-YF.ini`:  `[ASSET]` → `[ASSET-YF]`
- `configs/reference/ASSET-LZP.ini`: `[ASSET]` → `[ASSET-LZP]`

No other changes to these files.

---

## Fix 2 — `_coerce_value()` Ticker Field Support (`cli.py`)

### Add `_parse_ticker_token()` to `cli.py`

```python
def _parse_ticker_token(token: str, default_source: str) -> "TickerConfig":
    """
    Parse a single ticker token into a TickerConfig.

    Token grammar: [SOURCE|]TICKER

    The SOURCE| prefix is not a documented CLI feature — the model INI source
    field is the authoritative source declaration. default_source is always
    model.source, resolved in _apply_overrides() after the model is loaded.

    Date bounds (valid_from / valid_to) are not supported in CLI tokens —
    those are an INI-only concern.
    """
    from tassall.contracts import TickerConfig
    if "|" in token:
        source_part, ticker = token.split("|", 1)
        source = source_part.strip() or default_source
        ticker = ticker.strip()
    else:
        source = default_source
        ticker = token.strip()
    if not ticker:
        raise ValueError(f"Ticker token {token!r}: ticker symbol is empty")
    return TickerConfig(ticker=ticker, source=source)
```

### Update `_coerce_value()` — add branches before the `list[int]` branch

```python
from tassall.contracts import TickerConfig

# list[TickerConfig] — return raw strings; resolved to TickerConfig
# in _apply_overrides() using model.source (not available at parse time)
if origin is list and args and args[0] is TickerConfig:
    tokens = [t.strip() for t in raw.replace(",", " ").split() if t.strip()]
    return tokens   # list[str] intentionally — not list[TickerConfig] yet

# list[int] and other list types (existing branch — unchanged)
if origin is list:
    item_type = args[0] if args else str
    return [item_type(v.strip()) for v in raw.split(",")]
```

Also add a branch for single `TickerConfig` fields:

```python
# Single TickerConfig (risk_free_ticker, benchmark_ticker)
# Return raw string; resolved in _apply_overrides()
if hint is TickerConfig:
    return raw.strip()
```

Place this branch after the `list[TickerConfig]` branch and before `list[int]`.

### Update `_coerce_value()` docstring

Add to the supported types table:

```
  list[TickerConfig] — "VBMFX" or "VFINX VGTSX" or "VFINX,VGTSX"
                       Returns list[str] at parse time.
                       Resolved to list[TickerConfig] in _apply_overrides()
                       using model.source as the default source.
  TickerConfig       — "CASH" or "VFINX"
                       Returns str at parse time.
                       Resolved to TickerConfig in _apply_overrides().
```

---

## Fix 3 — `_apply_overrides()` Ticker Resolution (`orchestrator.py`)

Update `_apply_overrides()` to detect raw-string ticker overrides and resolve them
to `TickerConfig` using `model.source`:

```python
from tassall.contracts import TickerConfig
from tassall.presentation.cli import _parse_ticker_token

# Ticker list fields that require TickerConfig resolution
_TICKER_LIST_FIELDS = frozenset({
    "offensive_tickers", "defensive_tickers", "possession_tickers"
})
_TICKER_SINGLE_FIELDS = frozenset({
    "risk_free_ticker", "benchmark_ticker"
})

def _apply_overrides(model: "Model", overrides: dict[str, "Any"]) -> "Model":
    valid_fields = {f.name for f in dataclasses.fields(model)}
    unknown = set(overrides) - valid_fields
    if unknown:
        raise ValueError(
            f"Unknown Model field(s) in sweep overrides: {sorted(unknown)}. "
            f"Valid fields: {sorted(valid_fields)}"
        )

    resolved: dict[str, Any] = {}
    for key, value in overrides.items():
        if key in _TICKER_LIST_FIELDS and isinstance(value, list) and value and isinstance(value[0], str):
            # Raw strings from _coerce_value — resolve using model source
            value = [_parse_ticker_token(t, default_source=model.source) for t in value]
        elif key in _TICKER_SINGLE_FIELDS and isinstance(value, str):
            value = _parse_ticker_token(value, default_source=model.source)
        resolved[key] = value

    return dataclasses.replace(model, **resolved)
```

**Import note:** `_parse_ticker_token` is imported from `cli.py` into
`orchestrator.py`. If this creates a circular import (unlikely but check),
move `_parse_ticker_token` to a shared utility module `src/tassall/utils.py`
and import from there in both files.

---

## Tests to Add — `tests/test_cli_sweep.py`

Add `TestCoerceValueTickerFields`:

```python
class TestCoerceValueTickerFields:

    def test_single_ticker_returns_str_list(self):
        """list[TickerConfig] fields return list[str] at coerce time."""
        val = _coerce_value("offensive_tickers", "VBMFX")
        assert val == ["VBMFX"]
        assert isinstance(val[0], str)

    def test_multiple_tickers_comma_separated(self):
        val = _coerce_value("offensive_tickers", "VFINX,VGTSX")
        assert val == ["VFINX", "VGTSX"]

    def test_multiple_tickers_space_separated(self):
        val = _coerce_value("offensive_tickers", "VFINX VGTSX")
        assert val == ["VFINX", "VGTSX"]

    def test_defensive_tickers_field(self):
        val = _coerce_value("defensive_tickers", "IEF")
        assert val == ["IEF"]

    def test_possession_tickers_field(self):
        val = _coerce_value("possession_tickers", "BIL")
        assert val == ["BIL"]

    def test_single_tickerconfig_field_returns_str(self):
        """Single TickerConfig fields return str at coerce time."""
        val = _coerce_value("risk_free_ticker", "CASH")
        assert val == "CASH"
        assert isinstance(val, str)

    def test_benchmark_ticker_returns_str(self):
        val = _coerce_value("benchmark_ticker", "SPY")
        assert val == "SPY"
        assert isinstance(val, str)

    def test_numeric_fields_unaffected(self):
        assert _coerce_value("lbp_lengths", "3,6,12") == [3, 6, 12]
        assert _coerce_value("num_assets", "2") == 2
        assert _coerce_value("start_balance", "10000") == 10000.0
```

Add `TestParseTickerToken` (import `_parse_ticker_token` from `tassall.presentation.cli`):

```python
class TestParseTickerToken:

    def test_bare_ticker_uses_default_source(self):
        tc = _parse_ticker_token("VBMFX", default_source="PV")
        assert tc.ticker == "VBMFX"
        assert tc.source == "PV"

    def test_bare_ticker_yf_default(self):
        tc = _parse_ticker_token("SPY", default_source="YF")
        assert tc.ticker == "SPY"
        assert tc.source == "YF"

    def test_pipe_prefix_overrides_default(self):
        tc = _parse_ticker_token("YF|SPY", default_source="PV")
        assert tc.ticker == "SPY"
        assert tc.source == "YF"

    def test_empty_ticker_raises(self):
        with pytest.raises(ValueError, match="empty"):
            _parse_ticker_token("|", default_source="YF")
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Section header fix — all three models must load
python -c "
from tassall.model_store.model_store import ModelStore
for name in ['ASSET-PV', 'ASSET-YF', 'ASSET-LZP']:
    m = ModelStore().load(name)
    print(m.name, m.source)
"
# Expected:
# ASSET-PV PV
# ASSET-YF YF
# ASSET-LZP LZP

# 3. --set ticker override using PV-sourced model
tassall ASSET-PV --set offensive_tickers=VBMFX
# Expected: runs without error, ticker resolved as PV source, CAGR plausible

# 4. Existing numeric --set unaffected
tassall TDM --set lbp_lengths=6
# Expected: same behaviour as before
```

---

## Hard Constraints

- **`ModelStore._parse_ticker()` is unchanged**
- **`list[int]` branch in `_coerce_value()` is unchanged**
- **`SOURCE|TICKER` prefix is not documented as a CLI feature** — do not add it
  to `--help` text or user-facing docstrings
- **No `valid_from` / `valid_to` date bounds in CLI ticker tokens** — INI only
- **`_parse_ticker_token()` lives in `cli.py`** unless a circular import forces
  it to `utils.py` — resolve at implementation time

## Files to Modify

- `configs/reference/ASSET-PV.ini` — section header only
- `configs/reference/ASSET-YF.ini` — section header only
- `configs/reference/ASSET-LZP.ini` — section header only
- `src/tassall/presentation/cli.py` — add `_parse_ticker_token()`, update
  `_coerce_value()`
- `src/tassall/orchestrator.py` — update `_apply_overrides()` to resolve
  ticker strings after model load
- `tests/test_cli_sweep.py` — add `TestCoerceValueTickerFields` and
  `TestParseTickerToken`

## Files to Leave Alone

- `src/tassall/model_store/model_store.py`
- All other test files
- `configs/test/` — unaffected
