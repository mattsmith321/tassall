# Kickoff: Model Config Unification
## Typed Strategy Configs + `tickers` field + Config Folder Structure

---

## Objective

Replace the flat `Model` dataclass (35+ fields, many meaningless per strategy type)
with a clean shared core plus typed strategy-specific sub-configs. Introduce a
`tickers` field for ASSET and PORTFOLIO strategies (replacing the misleading
`offensive_tickers`). Reorganise the config folder structure. All existing behaviour
is preserved — this is a structural refactor, not a behaviour change.

---

## Background

`Model` currently carries fields for every strategy type regardless of which
strategy is active. A PORTFOLIO model carries `lbp_lengths`, `possession_mode`, etc.
as dead weight. An ASSET model carries `portfolio_weights`, `rebalance_frequency`,
etc. that mean nothing to it. This gets worse with each new indicator. The refactor
introduces `TaaConfig` and `PortfolioConfig` as typed sub-objects on `Model`,
so each strategy type only carries what it needs.

---

## Strategy Type Taxonomy

| Strategy key | Ticker field | Indicators | Possession | Portfolio weights |
|---|---|---|---|---|
| `ASSET` | `tickers` | none | none | none |
| `PORTFOLIO` | `tickers` | none | none | required |
| `XDM` | `offensive` + `defensive` (+ optional `possession`) | LBP | ABSOLUTE | none |
| `BAA` | `offensive` + `defensive` + `possession` | LBP per-universe | BREADTH | none |

`XDM` and `BAA` both use `TaaConfig`. `ASSET` and `PORTFOLIO` both use `tickers`.

---

## Part 1: Config Folder Structure

### New layout

```
configs/
  defaults.ini           — shared [DEFAULT] section
  backfills.ini          — project-level backfill registry
  reference/
    asset/
      asset.ini
    portfolio/
      bh-three-funds.ini
      bh-four-funds.ini
      golden-butterfly.ini
      hb-permanent.ini
      rd-all-weather.ini
      sb-couch-potato.ini
    xdm/
      tdm.ini
      tdm-cash.ini
      tdm-cash-gld.ini
      tdm-lzp-1794.ini
      tdm-lzp-1872.ini
      adm.ini
      adm-cash.ini
    baa/
      baa-agg.ini
      baa-bal.ini
  private/               — gitignored, mirrors reference/ structure as needed
  test/                  — test fixtures
```

### Naming convention

All config files: **lowercase with hyphens**, filename matches section name exactly.

```
baa-agg.ini  →  [baa-agg]
tdm.ini      →  [tdm]
```

The existing test files (`BAA-TEST.ini`, `TDM-TEST.ini`, etc.) must be renamed to
lowercase (`baa-test.ini`, `tdm-test.ini`, etc.) and their section headers updated
to match. The `fixtures.py` `load_test_model()` calls use the name string as-is —
update those call sites to lowercase names after renaming.

### `ModelStore._find_ini()` change

Replace the current two-directory flat search with recursive search:

```python
def _find_ini(self, model_name: str, config_dir: Path | None) -> Path:
    filename = f"{model_name.lower()}.ini"

    if config_dir is not None:
        # Explicit dir: search recursively
        matches = list(config_dir.rglob(filename))
        if not matches:
            raise ModelError(
                f"Model '{model_name}': '{filename}' not found under '{config_dir}'"
            )
        return matches[0]

    for candidate_dir in (Path("configs/reference"), Path("configs/private")):
        matches = list(candidate_dir.rglob(filename))
        if matches:
            return matches[0]

    raise ModelError(
        f"Model '{model_name}': '{filename}' not found in "
        f"configs/reference/ or configs/private/"
    )
```

`rglob` handles arbitrary subdirectory depth. The `_read_ini()` section lookup
is case-sensitive (`if model_name not in config`) — this is correct and unchanged.
The filename is always lowercased; the section name must match `model_name` exactly
as passed to `load()`.

---

## Part 2: New Dataclasses in `contracts.py`

### `LbpConfig`

```python
@dataclass
class LbpConfig:
    """
    Configuration for one LBP (Lookback Period) indicator computation.

    lengths, units, weights must have the same length.
    weights must sum to 100.
    """
    lengths:   list[int]
    units:     list[str]    # "M" or "D" per entry
    weights:   list[int]    # must sum to 100
    weighting: str = "PERF" # "PERF" or "RANK"
```

### `TaaConfig`

```python
@dataclass
class TaaConfig:
    """
    Strategy-specific config for TAA strategies (XDM, BAA).

    per-universe LBP configs: universe override takes precedence over default_lbp.
    Any universe whose field is None falls back to default_lbp.
    At least default_lbp must be non-None for any indicator computation to work.
    """
    possession_mode:              str = "ABSOLUTE"  # "ABSOLUTE" | "BREADTH"
    possession_breadth_threshold: int = 1

    # LBP configs — per-universe overrides + model-level default
    default_lbp:    LbpConfig | None = None
    possession_lbp: LbpConfig | None = None  # None → use default_lbp
    offensive_lbp:  LbpConfig | None = None  # None → use default_lbp
    defensive_lbp:  LbpConfig | None = None  # None → use default_lbp

    def lbp(self, universe: Universe) -> LbpConfig:
        """
        Return the resolved LbpConfig for the given universe.
        Per-universe config takes precedence over default_lbp.
        Raises ValueError if neither is set.
        """
        u = universe.value
        override = getattr(self, f"{u}_lbp")
        resolved = override or self.default_lbp
        if resolved is None:
            raise ValueError(
                f"TaaConfig: no LBP config for universe '{u}' and no default_lbp set"
            )
        return resolved
```

### `PortfolioConfig`

```python
@dataclass
class PortfolioConfig:
    """
    Strategy-specific config for PORTFOLIO strategy.
    weights must sum to 100 and len(weights) must equal len(model.tickers).
    """
    weights:             list[int]
    rebalance_frequency: str = "YE"
```

### `Model` — updated

Remove all `lbp_*` flat fields and the `lbp()` method. Add `tickers`,
`taa_config`, `portfolio_config`. Keep everything else unchanged.

```python
@dataclass
class Model:
    # Identity — all strategies
    name:        str
    description: str
    strategy:    str
    link:        str | None = None

    # Tickers — ASSET and PORTFOLIO use tickers; TAA uses the three universe lists
    tickers:            list[TickerConfig] = field(default_factory=list)
    offensive_tickers:  list[TickerConfig] = field(default_factory=list)
    defensive_tickers:  list[TickerConfig] = field(default_factory=list)
    possession_tickers: list[TickerConfig] = field(default_factory=list)

    # Execution — all strategies
    trading_frequency:  str   = "ME"
    num_assets:         int   = 1
    warmup_periods:     int   = 0     # derived, not set from INI directly
    start_date:         date  = field(default_factory=lambda: date(1998, 1, 1))
    end_date:           date  = field(default_factory=lambda: date(2026, 4, 30))
    start_balance:      float = 10_000.0
    source:             str   = "YF"
    output_path:        str   = "outputs/"
    timestamp_format:   str   = "%Y%m%d_%H%M%S"

    # Risk-free and benchmark — all strategies
    risk_free_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="DTB3", source="FRED")
    )
    benchmark_ticker: TickerConfig = field(
        default_factory=lambda: TickerConfig(ticker="VFINX", source="YF")
    )

    # Indicator list — TAA strategies only; empty for ASSET/PORTFOLIO
    indicators: list[str] = field(default_factory=list)

    # Strategy-specific sub-configs — exactly one is non-None for TAA/PORTFOLIO;
    # both are None for ASSET
    taa_config:       TaaConfig       | None = None
    portfolio_config: PortfolioConfig | None = None

    def indicator_config(self, universe: Universe, indicator: str):
        """
        Return the typed indicator config for the given universe and indicator name.
        Returns None if taa_config is not set or indicator is not LBP.
        Raises ValueError if taa_config exists but the universe has no config for
        the indicator (e.g. LBP requested but no LbpConfig set).
        """
        if self.taa_config is None:
            return None
        if indicator == "LBP":
            return self.taa_config.lbp(universe)
        return None
```

**Fields removed from Model:**
- `lbp_lengths`, `lbp_units`, `lbp_weights`, `lbp_weighting`
- `possession_lbp_lengths`, `possession_lbp_units`, `possession_lbp_weights`, `possession_lbp_weighting`
- `offensive_lbp_lengths`, `offensive_lbp_units`, `offensive_lbp_weights`, `offensive_lbp_weighting`
- `defensive_lbp_lengths`, `defensive_lbp_units`, `defensive_lbp_weights`, `defensive_lbp_weighting`
- `portfolio_weights`, `rebalance_frequency`
- `asset_drawdown_threshold` (already deferred — remove cleanly)
- `def lbp(self, universe)` method

---

## Part 3: `model_store.py` — `_hydrate()` refactor

`_hydrate()` currently parses all fields for all strategies in one block.
Replace it with a strategy-branching structure:

```python
def _hydrate(self, model_name: str, raw: configparser.SectionProxy) -> Model:
    try:
        description = self._require(raw, "description", model_name)
        strategy    = self._require(raw, "strategy", model_name).upper()
        source      = raw.get("source", "YF").strip().upper()

        # Parse the shared core fields (all strategies)
        core = self._parse_core(model_name, raw, source)

        # Parse strategy-specific sub-config
        if strategy in ("XDM", "BAA"):
            taa_config = self._parse_taa_config(model_name, raw)
            portfolio_config = None
            warmup_periods = self._derive_warmup(taa_config)
        elif strategy == "PORTFOLIO":
            taa_config = None
            portfolio_config = self._parse_portfolio_config(model_name, raw, core["tickers"])
            warmup_periods = 0
        elif strategy == "ASSET":
            taa_config = None
            portfolio_config = None
            warmup_periods = 0
        else:
            raise ModelError(
                f"Model '{model_name}': unknown strategy '{strategy}'. "
                f"Supported: ASSET, PORTFOLIO, XDM, BAA"
            )

        return Model(
            name=model_name,
            description=description,
            strategy=strategy,
            link=raw.get("link") or None,
            warmup_periods=warmup_periods,
            taa_config=taa_config,
            portfolio_config=portfolio_config,
            indicators=self._parse_str_list(raw, "indicators"),
            **core,
        )
    except ModelError:
        raise
    except Exception as exc:
        raise ModelError(
            f"Model '{model_name}': unexpected error during hydration — {exc}"
        ) from exc
```

### `_parse_core()` — shared fields

Returns a dict of fields common to all strategies:

```python
def _parse_core(self, model_name, raw, source) -> dict:
    return dict(
        source=source,
        tickers=self._parse_ticker_list(raw, "tickers", source),
        offensive_tickers=self._parse_ticker_list(raw, "offensive_tickers", source),
        defensive_tickers=self._parse_ticker_list(raw, "defensive_tickers", source),
        possession_tickers=self._parse_ticker_list(raw, "possession_tickers", source),
        trading_frequency=raw.get("trading_frequency", "ME").strip(),
        num_assets=int(raw.get("num_assets", 1)),
        start_date=self._parse_date(raw, "start_date", model_name),
        end_date=self._parse_date(raw, "end_date", model_name),
        start_balance=float(raw.get("start_balance", 10000.0)),
        risk_free_ticker=self._parse_ticker(
            raw.get("risk_free_ticker", "FRED|DTB3").strip(), source
        ),
        benchmark_ticker=self._parse_ticker(
            raw.get("benchmark_ticker", "YF|SPY").strip(), source
        ),
        output_path=raw.get("output_path", "outputs/").strip(),
        timestamp_format=raw.get("timestamp_format", "%Y%m%d_%H%M%S").strip(),
    )
```

### `_parse_lbp_config()` — new helper

```python
def _parse_lbp_config(
    self,
    raw: configparser.SectionProxy,
    model_name: str,
    prefix: str,          # "" for default, "possession_" / "offensive_" / "defensive_"
) -> LbpConfig | None:
    """
    Parse LBP config fields for a given prefix.
    Returns None if no lengths are found (field absent or empty).
    """
    lengths   = self._parse_int_list_optional(raw, f"{prefix}lbp_lengths", model_name)
    units     = self._parse_str_list_optional(raw, f"{prefix}lbp_units")
    weights   = self._parse_int_list_optional(raw, f"{prefix}lbp_weights", model_name)
    weighting = raw.get(f"{prefix}lbp_weighting") or None

    if lengths is None:
        return None

    # units defaults to all "M" if not specified
    units = units or ["M"] * len(lengths)
    # weights defaults to equal weight if not specified
    if weights is None:
        equal = 100 // len(lengths)
        weights = [equal] * len(lengths)
        weights[-1] += 100 - sum(weights)  # remainder to last

    self._validate_lbp(lengths, units, weights, model_name,
                        f"{'default' if not prefix else prefix.rstrip('_')} LBP")
    return LbpConfig(
        lengths=lengths,
        units=units,
        weights=weights,
        weighting=(weighting or "PERF").strip().upper(),
    )
```

### `_parse_taa_config()` — new helper

```python
def _parse_taa_config(self, model_name: str, raw) -> TaaConfig:
    possession_mode = raw.get("possession_mode", "ABSOLUTE").strip().upper()
    if possession_mode not in ("ABSOLUTE", "BREADTH"):
        raise ModelError(
            f"Model '{model_name}': 'possession_mode' must be ABSOLUTE or BREADTH"
        )
    threshold = int(raw.get("possession_breadth_threshold", 1))

    default_lbp    = self._parse_lbp_config(raw, model_name, prefix="")
    possession_lbp = self._parse_lbp_config(raw, model_name, prefix="possession_")
    offensive_lbp  = self._parse_lbp_config(raw, model_name, prefix="offensive_")
    defensive_lbp  = self._parse_lbp_config(raw, model_name, prefix="defensive_")

    if default_lbp is None and any(
        x is not None for x in (possession_lbp, offensive_lbp, defensive_lbp)
    ):
        # Per-universe overrides exist but no default — only valid if ALL three
        # universes have explicit configs. Check this.
        missing = [
            u for u, cfg in [
                ("possession", possession_lbp),
                ("offensive",  offensive_lbp),
                ("defensive",  defensive_lbp),
            ] if cfg is None
        ]
        if missing:
            raise ModelError(
                f"Model '{model_name}': per-universe LBP overrides present but "
                f"no default lbp_lengths and missing overrides for: {missing}. "
                f"Either set default lbp_lengths or provide all three universe overrides."
            )

    return TaaConfig(
        possession_mode=possession_mode,
        possession_breadth_threshold=threshold,
        default_lbp=default_lbp,
        possession_lbp=possession_lbp,
        offensive_lbp=offensive_lbp,
        defensive_lbp=defensive_lbp,
    )
```

### `_parse_portfolio_config()` — new helper

```python
def _parse_portfolio_config(
    self,
    model_name: str,
    raw,
    tickers: list[TickerConfig],
) -> PortfolioConfig:
    weights = self._parse_int_list(raw, "portfolio_weights", model_name)
    rebalance_frequency = raw.get("rebalance_frequency", "YE").strip()

    if not weights:
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' is required for PORTFOLIO strategy"
        )
    if len(weights) != len(tickers):
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' has {len(weights)} values "
            f"but 'tickers' has {len(tickers)} — counts must match"
        )
    if sum(weights) != 100:
        raise ModelError(
            f"Model '{model_name}': 'portfolio_weights' must sum to 100, "
            f"got {sum(weights)}"
        )
    return PortfolioConfig(weights=weights, rebalance_frequency=rebalance_frequency)
```

### `_derive_warmup()` — new helper

```python
def _derive_warmup(self, taa_config: TaaConfig) -> int:
    """Derive warmup_periods from max LBP length across all universe configs."""
    all_configs = [
        taa_config.default_lbp,
        taa_config.possession_lbp,
        taa_config.offensive_lbp,
        taa_config.defensive_lbp,
    ]
    all_lengths = [
        length
        for cfg in all_configs
        if cfg is not None
        for length in cfg.lengths
    ]
    return max(all_lengths) if all_lengths else 0
```

---

## Part 4: `lbp.py` — signature change

`compute_lbp()` currently calls `model.lbp(universe)` to get `(lengths, units, weights, weighting)`.
Replace with `LbpConfig` parameter:

```python
def compute_lbp(
    prices: pd.DataFrame,
    config: LbpConfig,           # replaces model: Model + universe: Universe
    universe: Universe,          # kept for ticker scope resolution
    model: Model,                # kept for ticker scope resolution only
    source_frequency: str,
    trading_frequency: str,
) -> pd.DataFrame:
    lengths   = config.lengths
    units     = config.units
    weights   = config.weights
    weighting = config.weighting
    # ... rest unchanged ...
```

`_resolve_ticker_scope()` still needs `model` and `universe` — keep both parameters.
The `model.lbp(universe)` call on line 100 is replaced by direct access to `config`.

---

## Part 5: `indicators.py` — use `model.indicator_config()`

```python
if "LBP" in model.indicators:
    config = model.indicator_config(universe, "LBP")   # returns LbpConfig
    lbp_scores = compute_lbp(
        prices=prices.prices,
        config=config,
        universe=universe,
        model=model,
        source_frequency=source_frequency,
        trading_frequency=model.trading_frequency,
    )
```

---

## Part 6: `signals.py` — replace `model.lbp_weighting`

Two call sites currently read `model.lbp_weighting`:

**Line 177** — possession signal uses `model.lbp_weighting` for `_possession_comparison()`.
Replace with `model.taa_config.lbp(Universe.POSSESSION).weighting`:

```python
weighting = model.taa_config.lbp(Universe.POSSESSION).weighting
result_series = _possession_comparison(
    asset_scores, rf_scores, weighting, scores.index, model.start_date
)
```

**Line 311** — offensive/defensive ranking uses `model.lbp_weighting`.
Replace with the resolved config for the universe being ranked:

```python
config = model.indicator_config(universe, "LBP")
weighting = config.weighting
```

---

## Part 7: `buy_and_hold.py` — use `model.tickers` and `model.portfolio_config`

Two classes in `buy_and_hold.py` need updating:

**`AssetStrategy`** (line 62):
```python
# Before:
ticker = model.offensive_tickers[0].ticker

# After:
ticker = model.tickers[0].ticker
```

**`PortfolioStrategy`** (lines 113-114, 206, 211):
```python
# Before:
tickers      = [tc.ticker for tc in model.offensive_tickers]
weights_frac = [w / 100.0 for w in model.portfolio_weights]
...
model.rebalance_frequency

# After:
tickers      = [tc.ticker for tc in model.tickers]
weights_frac = [w / 100.0 for w in model.portfolio_config.weights]
...
model.portfolio_config.rebalance_frequency
```

---

## Part 8: INI config file changes

### ASSET and PORTFOLIO configs

Rename `offensive_tickers` → `tickers` in all ASSET and PORTFOLIO INI files:

```ini
; Before
offensive_tickers: VTI VEU BND

; After
tickers: VTI VEU BND
```

Files to update:
- `asset.ini`
- `bh-three-funds.ini`, `bh-four-funds.ini`
- `golden-butterfly.ini`
- `hb-permanent.ini`
- `rd-all-weather.ini`
- `sb-couch-potato.ini`
- All ASSET-*.ini test fixtures (`asset-yf.ini`, `asset-pv.ini`, `asset-lzp.ini`, `vfinx-test.ini`)
- `portfolio-test.ini`, `portfolio-yf.ini`, `portfolio-pv.ini`

### `defaults.ini`

Remove `lbp_weighting: PERF` — this is now strategy-specific and lives in `TaaConfig`.
Remove `rebalance_frequency: YE` — this moves into `PortfolioConfig`.
Keep everything else.

---

## Part 9: Test file updates

### `test_lbp.py` — `make_model()` helper

Replace the `Model(lbp_lengths=..., lbp_weights=..., ...)` construction with the
new structure:

```python
def make_model(
    offensive=None,
    defensive=None,
    possession=None,
    risk_free="CASH",
    lbp_lengths=None,
    lbp_units=None,
    lbp_weights=None,
    lbp_weighting="PERF",
    trading_frequency="ME",
) -> Model:
    def tcs(tickers):
        return [TickerConfig(ticker=t, source="YF") for t in tickers]

    lengths   = lbp_lengths or [12]
    units     = lbp_units   or ["M"]
    weights   = lbp_weights or [100]

    lbp_cfg = LbpConfig(lengths=lengths, units=units,
                        weights=weights, weighting=lbp_weighting)
    taa = TaaConfig(default_lbp=lbp_cfg)

    return Model(
        name="test",
        description="",
        strategy="XDM",
        offensive_tickers=tcs(offensive or ["SPY", "EFA"]),
        defensive_tickers=tcs(defensive or ["IEF"]),
        possession_tickers=tcs(possession or []),
        risk_free_ticker=TickerConfig(ticker=risk_free, source="YF"),
        benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
        trading_frequency=trading_frequency,
        indicators=["LBP"],
        taa_config=taa,
        warmup_periods=max(lengths),
    )
```

### `test_signals.py` — `_make_model()` helper

Replace `lbp_weighting` flat field with `taa_config`:

```python
def _make_model(
    possession_tickers=None,
    offensive_tickers=None,
    defensive_tickers=None,
    rf_ticker="CASHX",
    lbp_weighting="PERF",
    num_assets=1,
    possession_mode="ABSOLUTE",
    possession_breadth_threshold=1,
):
    from types import SimpleNamespace
    from tassall.contracts import LbpConfig, TaaConfig

    def _tc(ticker):
        return SimpleNamespace(ticker=ticker)

    resolved_possession = possession_tickers if possession_tickers is not None else ["SPY"]

    lbp_cfg = LbpConfig(lengths=[12], units=["M"], weights=[100], weighting=lbp_weighting)
    taa = TaaConfig(
        possession_mode=possession_mode,
        possession_breadth_threshold=possession_breadth_threshold,
        default_lbp=lbp_cfg,
    )

    return SimpleNamespace(
        possession_tickers=[_tc(t) for t in resolved_possession],
        offensive_tickers=[_tc(t) for t in (offensive_tickers or ["SPY"])],
        defensive_tickers=[_tc(t) for t in (defensive_tickers or ["AGG"])],
        risk_free_ticker=_tc(rf_ticker),
        taa_config=taa,
        num_assets=num_assets,
        start_date=date(1900, 1, 1),
        indicators=["LBP"],
    )
```

### `test_indicators.py`

Update the `Model()` construction at line 95 to use `TaaConfig` and `LbpConfig`.

### `test_model_store.py`

All tests load models via `make_model_store().load(name, dir)` — these tests
do not construct `Model` directly so most will pass unchanged once the INI files
and `_hydrate()` are updated. The test INI files must be renamed to lowercase and
section headers updated. Verify:
- `TDM-TEST.ini` → `tdm-test.ini`, section `[tdm-test]`
- `VFINX-TEST.ini` → `vfinx-test.ini`, section `[vfinx-test]`
- `PORTFOLIO-TEST.ini` → `portfolio-test.ini`, section `[portfolio-test]`
- `BAA-TEST.ini` → `baa-test.ini`, section `[baa-test]`

Update `fixtures.py` `load_test_model()` call sites to lowercase names.

---

## What Does NOT Change

- `allocation.py` — reads `model.offensive_tickers`, `model.defensive_tickers` (TAA only, unchanged)
- `simulation.py` — reads all three ticker lists (TAA only, unchanged)
- `analytics.py` — no direct `Model` field access beyond what's already in `BacktestResult`
- `excel.py` — no direct `Model` field access
- `orchestrator.py` — reads `model.strategy`, `model.indicators`, `model.warmup_periods` (all unchanged)
- `splice.py`, `fetcher.py`, `market_data.py` — no `Model` access

---

## Definition of Done

- [ ] `LbpConfig`, `TaaConfig`, `PortfolioConfig` added to `contracts.py`
- [ ] `Model` flat `lbp_*` and portfolio fields removed; `tickers`, `taa_config`, `portfolio_config` added
- [ ] `Model.indicator_config()` helper added
- [ ] `ModelStore._hydrate()` refactored with strategy branching
- [ ] `ModelStore._parse_lbp_config()`, `_parse_taa_config()`, `_parse_portfolio_config()`, `_derive_warmup()` added
- [ ] `ModelStore._find_ini()` updated to use `rglob`
- [ ] `compute_lbp()` takes `LbpConfig` instead of `model.lbp(universe)`
- [ ] `IndicatorLayer` uses `model.indicator_config()`
- [ ] `signals.py` `model.lbp_weighting` references replaced
- [ ] `buy_and_hold.py` uses `model.tickers` and `model.portfolio_config`
- [ ] All ASSET/PORTFOLIO INI files: `offensive_tickers` → `tickers`
- [ ] Config files moved to `configs/reference/<strategy>/` subdirectories
- [ ] All test INI files renamed to lowercase with matching section headers
- [ ] `fixtures.py` updated to lowercase model names
- [ ] `test_lbp.py`, `test_signals.py`, `test_indicators.py` helpers updated
- [ ] Full test suite passes (`python -m pytest`)

---

## Suggested Commit Message

```
refactor: typed strategy configs + tickers field + config folder structure

- Add LbpConfig, TaaConfig, PortfolioConfig dataclasses to contracts.py
- Remove 16 flat lbp_* fields from Model; add taa_config, portfolio_config, tickers
- ModelStore._hydrate() branches by strategy type; new _parse_* helpers
- ModelStore._find_ini() uses rglob for subdirectory support
- compute_lbp() takes LbpConfig directly instead of model.lbp(universe)
- IndicatorLayer and signals.py use model.indicator_config()
- buy_and_hold.py uses model.tickers and model.portfolio_config
- ASSET/PORTFOLIO INIs: offensive_tickers → tickers
- Config files reorganised into configs/reference/<strategy>/ subdirs
- All config filenames and section headers normalised to lowercase-hyphen
- No behaviour changes — structural refactor only
```
