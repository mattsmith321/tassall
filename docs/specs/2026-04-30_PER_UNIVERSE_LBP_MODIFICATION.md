# PER_UNIVERSE_LBP_MODIFICATION.md

**Type:** Modification
**File:** `src/tassall/indicators/lbp.py`
**Goal:** Make `compute_lbp()` actually use per-universe LBP parameters by calling
`model.lbp(universe)` instead of reading model-level defaults directly.

---

## Context

Read `AGENTS.md` before touching any files.

`model.lbp(universe)` already exists in `contracts.py` and correctly resolves
per-universe overrides falling back to model-level defaults. `ModelStore` already
parses and validates all six per-universe fields (`possession_lbp_lengths`, etc.).

The bug: `compute_lbp()` in `lbp.py` reads `model.lbp_lengths`, `model.lbp_units`,
`model.lbp_weights`, `model.lbp_weighting` directly — bypassing `model.lbp(universe)`
entirely. Per-universe overrides are parsed and stored but silently ignored at compute
time. Every universe always uses model-level defaults.

This is a prerequisite for BAA, which requires different LBP parameters for its
possession universe (13612W) and offensive universe (12-month single period).

---

## The Fix

### `src/tassall/indicators/lbp.py` — `compute_lbp()` signature and body

Current signature (approximate):
```python
def compute_lbp(
    prices: pd.DataFrame,
    model: Model,
    universe: Universe,
    source_frequency: str,
) -> pd.DataFrame:
    lengths   = model.lbp_lengths
    units     = model.lbp_units
    weights   = model.lbp_weights
    weighting = model.lbp_weighting
    ...
```

Replace the four direct field reads with a single `model.lbp(universe)` call:

```python
def compute_lbp(
    prices: pd.DataFrame,
    model: Model,
    universe: Universe,
    source_frequency: str,
) -> pd.DataFrame:
    lengths, units, weights, weighting = model.lbp(universe)
    ...
```

That's the complete change to `compute_lbp()`. Everything downstream uses
`lengths`, `units`, `weights`, `weighting` as local variables — no further
changes needed inside the function body.

### Warmup periods

`model.warmup_periods` is derived from `max(model.lbp_lengths)` at model load
time (in `ModelStore`). For BAA, where the possession universe uses a 12-month
component and the offensive universe also uses 12 months, the warmup is still
correctly 12. However if a future model has a per-universe LBP with a longer
lookback than the model-level default, `warmup_periods` may be under-computed.

**This edge case is deferred.** For BAA and all current strategies, the longest
lookback period across all universes is always the model-level `max(lbp_lengths)`.
Document this as a known limitation in the code comment.

---

## Tests to Add — `tests/indicators/test_lbp.py`

Add a new `TestPerUniverseLBPOverrides` class:

```python
class TestPerUniverseLBPOverrides:
    """Verify that per-universe LBP parameters are used when specified."""

    def _make_model_with_overrides(self) -> Model:
        """Model where possession uses 1+3+6+12M 13612W and offensive uses 12M only."""
        def tcs(tickers):
            return [TickerConfig(ticker=t, source="YF") for t in tickers]
        return Model(
            name="test-overrides",
            description="",
            strategy="BAA",
            offensive_tickers=tcs(["SPY", "EFA", "IEF", "GLD", "QQQ"]),
            defensive_tickers=tcs(["IEF", "BIL"]),
            possession_tickers=tcs(["VWO", "BND"]),
            risk_free_ticker=TickerConfig(ticker="CASH", source="YF"),
            benchmark_ticker=TickerConfig(ticker="SPY", source="YF"),
            trading_frequency="ME",
            indicators=["LBP"],
            # Model-level defaults (used by defensive, fallback for others)
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
            lbp_weighting="PERF",
            # Possession override: 13612W
            possession_lbp_lengths=[1, 3, 6, 12],
            possession_lbp_units=["M", "M", "M", "M"],
            possession_lbp_weights=[63, 21, 11, 5],
            possession_lbp_weighting="PERF",
            # Offensive override: 12M only (same as default — explicit for clarity)
            offensive_lbp_lengths=[12],
            offensive_lbp_units=["M"],
            offensive_lbp_weights=[100],
            offensive_lbp_weighting="PERF",
            # Defensive: inherits model-level default (no override)
        )

    def test_possession_uses_override_parameters(self):
        """Possession universe uses 13612W, not model-level 12M default."""
        tickers = ["VWO", "BND", "SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result = compute_lbp(prices, model, Universe.POSSESSION, source_frequency="ME")

        # With 13612W, the score is a weighted blend — it will differ from
        # the simple 12M return. Verify score is computed (non-NaN after warmup)
        # and that it differs from a pure 12M computation.
        pure_12m = prices[["VWO", "BND", "CASH"]].pct_change(12).resample("ME").last()
        valid_idx = result.dropna().index

        # The 13612W score includes 1M, 3M, 6M, 12M components —
        # it must differ from pure 12M (given non-flat prices)
        assert not np.allclose(
            result.loc[valid_idx].values,
            pure_12m.reindex(valid_idx).values,
            rtol=1e-6,
        ), "Possession scores should use 13612W, not pure 12M"

    def test_offensive_uses_override_parameters(self):
        """Offensive universe uses its own override when specified."""
        tickers = ["SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result = compute_lbp(prices, model, Universe.OFFENSIVE, source_frequency="ME")

        # Offensive uses 12M only — should match pure 12M pct_change
        offensive_tickers = ["SPY", "EFA", "IEF", "GLD", "QQQ"]
        pure_12m = prices[offensive_tickers].pct_change(12).resample("ME").last()
        valid_idx = result.dropna().index
        common_idx = valid_idx.intersection(pure_12m.dropna().index)

        assert np.allclose(
            result.loc[common_idx].values,
            pure_12m.loc[common_idx].values,
            rtol=1e-5,
        ), "Offensive scores should use 12M (override matches default here)"

    def test_defensive_inherits_model_default(self):
        """Defensive universe inherits model-level default when no override set."""
        tickers = ["IEF", "BIL", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        model = self._make_model_with_overrides()

        result_defensive = compute_lbp(
            prices, model, Universe.DEFENSIVE, source_frequency="ME"
        )
        # Defensive has no override — must use model-level 12M default
        pure_12m = prices[["IEF", "BIL"]].pct_change(12).resample("ME").last()
        valid_idx = result_defensive.dropna().index
        common_idx = valid_idx.intersection(pure_12m.dropna().index)

        assert np.allclose(
            result_defensive.loc[common_idx].values,
            pure_12m.loc[common_idx].values,
            rtol=1e-5,
        )

    def test_no_override_falls_back_to_model_default(self):
        """When no per-universe overrides are set, all universes use model default."""
        tickers = ["SPY", "EFA", "IEF", "CASH"]
        prices = make_monthly_prices(tickers, n_months=36)
        # Standard model — no overrides
        model = make_model(
            offensive=["SPY", "EFA"],
            defensive=["IEF"],
            risk_free="CASH",
            lbp_lengths=[12],
            lbp_units=["M"],
            lbp_weights=[100],
        )
        for universe in Universe:
            lengths, units, weights, weighting = model.lbp(universe)
            assert lengths  == [12]
            assert units    == ["M"]
            assert weights  == [100]
            assert weighting == "PERF"

    def test_end_to_end_indicator_layer_uses_overrides(self):
        """IndicatorLayer.compute() respects per-universe overrides end-to-end."""
        tickers = ["VWO", "BND", "SPY", "EFA", "IEF", "GLD", "QQQ", "BIL", "CASH"]
        prices_df = make_monthly_prices(tickers, n_months=36)
        prices = make_monthly_price_data(tickers, n_months=36)

        model = self._make_model_with_overrides()
        layer = IndicatorLayer()
        indicators = layer.compute(prices, model)

        # Possession scores exist and are non-trivially different from 12M return
        poss_df = indicators.by_universe[Universe.POSSESSION.value]
        poss_scores = poss_df.xs("lbp_score", axis=1, level=1)
        pure_12m = prices_df[["VWO", "BND", "CASH"]].pct_change(12).resample("ME").last()
        valid = poss_scores.dropna()
        assert not valid.empty
        assert not np.allclose(
            valid.values,
            pure_12m.reindex(valid.index).values,
            rtol=1e-6,
        )
```

---

## Verification

```powershell
# 1. Full test suite — must be green before and after
python -m pytest tests/ -v

# 2. Confirm existing TDM run is unchanged (no per-universe overrides → same behavior)
tassall TDM
# Expected: identical CAGR/metrics to pre-modification run

# 3. Confirm new tests pass
python -m pytest tests/indicators/test_lbp.py::TestPerUniverseLBPOverrides -v
```

---

## Hard Constraints

- **One logical change only** — replace four direct field reads with
  `model.lbp(universe)` in `compute_lbp()`; nothing else changes
- **`model.lbp()` is unchanged** — it already works correctly
- **`ModelStore` is unchanged** — it already parses per-universe fields correctly
- **`IndicatorLayer.compute()` is unchanged** — it already passes `universe`
  to `compute_lbp()`; the fix lives entirely inside `compute_lbp()`
- **Existing XDM tests must pass unchanged** — no per-universe overrides in
  TDM/ADM configs means `model.lbp(universe)` returns model-level defaults,
  identical behavior to before

## Files to Modify

- `src/tassall/indicators/lbp.py` — replace direct field reads with
  `model.lbp(universe)` call in `compute_lbp()`
- `tests/indicators/test_lbp.py` — add `TestPerUniverseLBPOverrides`

## Files to Leave Alone

- `src/tassall/contracts.py`
- `src/tassall/model_store/model_store.py`
- `src/tassall/indicators/indicators.py`
- All other files

## Post-Completion: Update `AGENTS.md`

Add to Key Architectural Decisions:
```
- Per-universe LBP overrides are active — `compute_lbp()` calls `model.lbp(universe)`
  which resolves universe-specific lengths/units/weights/weighting falling back to
  model-level defaults. All six per-universe fields are parsed by ModelStore.
  `warmup_periods` is derived from model-level `max(lbp_lengths)` only — if a
  per-universe override has a longer lookback than model-level, warmup may be
  under-computed (known limitation, deferred).
```
