# TICKER_SWEEP_FEATURE.md

**Type:** Feature
**File:** `src/tassall/presentation/cli.py`
**Prerequisite:** `2026-04-29-fix-set-ticker-coercion.md` must be applied and passing
before this feature is built. `_parse_ticker_token()` must exist in `cli.py`
and `_apply_overrides()` must resolve ticker strings using `model.source`.

---

## Goal

Enable `--sweep` on ticker list fields so a comparison across multiple assets
can be run from a single INI file without creating one file per asset.

Target usage:

```powershell
tassall ASSET-PV --sweep "offensive_tickers=VFINX VGTSX VBMFX"
```

Produces three runs — one each for VFINX, VGTSX, VBMFX — each using
`source=PV` inherited from `ASSET-PV.ini`.

---

## Why the Current Sweep Design Doesn't Work for Tickers

The existing `_parse_sweep_arg` / `_parse_glob` / `_expand_sweeps` pipeline is
built entirely around **numeric** sweeps of `list[int]` fields. It uses glob
syntax (`[1-12]`, `{1,3,6}`) where:

1. Values are always integers
2. `{a,b,c}` brace syntax is **expanded by PowerShell before the CLI sees it**

Ticker sweeps need a different approach:
- Values are strings, not integers
- Each sweep value produces a **single-element** `list[TickerConfig]` override
- The argument must be **quoted** to prevent PowerShell brace expansion
- Space-separated tokens inside the quoted argument is the correct syntax

---

## Design: Ticker Sweep Syntax

```powershell
tassall ASSET-PV --sweep "offensive_tickers=VFINX VGTSX VBMFX"
```

- Entire argument is **quoted** — user's responsibility, documented in `--help`
- Values are **space-separated** bare ticker tokens
- Each token becomes one sweep variant (one `RunSpec`)
- Each variant override is `list[str]` at CLI parse time, resolved to
  `list[TickerConfig]` in `_apply_overrides()` using `model.source`
- One token = one asset per variant; multi-asset per variant is deferred

| Variant label | `offensive_tickers` raw value | Resolved (model.source=PV) |
|---|---|---|
| `offensive_tickers=VFINX` | `["VFINX"]` | `[TickerConfig("VFINX","PV")]` |
| `offensive_tickers=VGTSX` | `["VGTSX"]` | `[TickerConfig("VGTSX","PV")]` |
| `offensive_tickers=VBMFX` | `["VBMFX"]` | `[TickerConfig("VBMFX","PV")]` |

---

## Design: Detecting Ticker vs Numeric Sweep

`_parse_sweep_arg` currently always calls `_parse_glob()`. Add field type
detection before the glob path:

```python
def _parse_sweep_arg(arg: str) -> tuple[str, list[Any]]:
    eq    = arg.index("=")
    param = arg[:eq].strip().replace("-", "_")
    raw   = arg[eq + 1:].strip()

    if _is_ticker_list_field(param):
        # Space-separated ticker tokens — one RunSpec value per token
        tokens = [t.strip() for t in raw.split() if t.strip()]
        return param, tokens   # list[str]

    # Existing numeric glob path (unchanged)
    token_matches = re.findall(r"\[[^\]]+\]|\{[^}]+\}", raw)
    if not token_matches:
        raise ValueError(...)
    groups = [_parse_glob(t) for t in token_matches]
    return param, groups      # list[list[int]]
```

Add `_is_ticker_list_field(param: str) -> bool` to `cli.py`:

```python
_TICKER_LIST_FIELD_NAMES = frozenset({
    "offensive_tickers", "defensive_tickers", "possession_tickers"
})

def _is_ticker_list_field(param: str) -> bool:
    return param in _TICKER_LIST_FIELD_NAMES
```

### Return type change

`_parse_sweep_arg` return type changes from `tuple[str, list[list[int]]]` to
`tuple[str, list[Any]]`. Update the annotation and docstring.

---

## Design: `_expand_sweeps` with Ticker Values

Currently `_expand_sweeps` always wraps each combo value in a list. For ticker
sweeps, each raw token string must be wrapped in a single-element list (matching
the `list[TickerConfig]` field type after resolution):

```python
for param, value_list in zip(param_names, cross_combo):
    if isinstance(value_list, str):
        # Ticker sweep value — single raw token string
        # Wrap in list[str] so _apply_overrides() resolves correctly
        overrides[param] = [value_list]
        label = f"{param}={value_list}"
    else:
        # Numeric sweep — existing behaviour (list[int])
        overrides[param] = value_list
        label = (f"{param}={value_list[0]}" if len(value_list) == 1
                 else f"{param}={value_list}")
    variant_parts.append(label)
```

### Cross-product with numeric sweeps

Ticker sweeps participate in cross-product expansion automatically via
`itertools.product`. Example:

```powershell
tassall TDM --sweep "offensive_tickers=SPY EFA" --sweep "lbp_lengths=[6-12:6]"
```

Produces 4 variants: `SPY×[6]`, `SPY×[12]`, `EFA×[6]`, `EFA×[12]`.

---

## What to Build

### 1. `src/tassall/presentation/cli.py`

- Add `_TICKER_LIST_FIELD_NAMES` constant
- Add `_is_ticker_list_field()` helper
- Modify `_parse_sweep_arg()` — add ticker branch before glob path
- Modify `_expand_sweeps()` — add `isinstance(value_list, str)` branch
- Update type annotations and docstrings for both functions

### 2. `tests/test_cli_sweep.py`

Add `TestTickerSweep`:

```python
from tassall.contracts import TickerConfig

class TestTickerSweep:

    def test_three_tickers_produce_three_specs(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=VFINX VGTSX VBMFX"])
        assert len(specs) == 3

    def test_each_spec_has_single_element_raw_list(self):
        """Each override is list[str] with one element at expansion time."""
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=VFINX VGTSX"])
        for spec in specs:
            assert "offensive_tickers" in spec.overrides
            val = spec.overrides["offensive_tickers"]
            assert isinstance(val, list)
            assert len(val) == 1
            assert isinstance(val[0], str)

    def test_ticker_values_correct(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=SPY EFA"])
        raw_tickers = [s.overrides["offensive_tickers"][0] for s in specs]
        assert raw_tickers == ["SPY", "EFA"]

    def test_variant_label_contains_ticker(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=SPY EFA"])
        assert "SPY" in specs[0].variant
        assert "EFA" in specs[1].variant

    def test_cross_product_ticker_and_numeric(self):
        """2 tickers × 2 lbp values = 4 specs."""
        specs = _expand_sweeps(
            "TDM",
            ["offensive_tickers=SPY EFA", "lbp_lengths=[6-12:6]"]
        )
        assert len(specs) == 4
        raw_tickers = [s.overrides["offensive_tickers"][0] for s in specs]
        lbps        = [s.overrides["lbp_lengths"] for s in specs]
        assert "SPY" in raw_tickers
        assert "EFA" in raw_tickers
        assert [6]  in lbps
        assert [12] in lbps

    def test_single_ticker_produces_one_spec(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=VFINX"])
        assert len(specs) == 1
        assert specs[0].overrides["offensive_tickers"] == ["VFINX"]

    def test_model_name_preserved(self):
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=SPY EFA"])
        assert all(s.model_name == "ASSET-PV" for s in specs)

    def test_base_overrides_present_in_all_specs(self):
        base  = {"start_balance": 50000.0}
        specs = _expand_sweeps("ASSET-PV", ["offensive_tickers=SPY EFA"],
                               base_overrides=base)
        for spec in specs:
            assert spec.overrides["start_balance"] == 50000.0

    def test_existing_numeric_sweep_unaffected(self):
        """Numeric sweeps still work correctly after ticker support added."""
        specs = _expand_sweeps("TDM", ["lbp_lengths=[1-3]"])
        assert len(specs) == 3
        lbps = [s.overrides["lbp_lengths"] for s in specs]
        assert [1] in lbps and [2] in lbps and [3] in lbps
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. Single ticker sweep
tassall ASSET-PV --sweep "offensive_tickers=VFINX VGTSX VBMFX"
# Expected: 3 runs in summary block, each with plausible CAGR, source=PV

# 3. Ticker sweep with --set override
tassall ASSET-PV --sweep "offensive_tickers=VFINX VGTSX" --set start_date=2010-01-01
# Expected: 2 runs, both using start_date=2010-01-01

# 4. Cross-product ticker × numeric
tassall TDM --sweep "offensive_tickers=SPY EFA" --sweep "lbp_lengths=[6-12:6]"
# Expected: 4 runs in summary block

# 5. Existing numeric sweep unaffected
tassall TDM --sweep "lbp_lengths=[6-12:6]"
# Expected: same behaviour as before
```

---

## Hard Constraints

- **Existing numeric sweep behaviour is unchanged** — all existing
  `TestParseGlob` / `TestExpandSweeps` tests must pass unmodified
- **`_parse_glob()` is unchanged** — do not generalise it to handle strings
- **Multi-asset per variant is deferred** — one space-separated token = one
  asset; do not implement combined syntax (e.g. `"SPY+EFA"` for two assets
  in one variant)
- **PowerShell quoting is user responsibility** — document `--sweep "..."` in
  the `--help` text for `--sweep`; do not attempt shell-expansion detection
- **`_apply_overrides()` handles resolution** — `_expand_sweeps()` produces
  `list[str]` overrides; `_apply_overrides()` (already updated by the bugfix)
  converts them to `list[TickerConfig]` using `model.source`

## Files to Modify

- `src/tassall/presentation/cli.py` — add `_TICKER_LIST_FIELD_NAMES`,
  `_is_ticker_list_field()`, modify `_parse_sweep_arg()` and `_expand_sweeps()`
- `tests/test_cli_sweep.py` — add `TestTickerSweep`

## Files to Leave Alone

- `src/tassall/orchestrator.py` — already updated by the bugfix
- Everything else
