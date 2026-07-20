# POSSESSION_BREADTH_MODIFICATION.md

**Type:** Modification
**Files:** `src/tassall/contracts.py`, `src/tassall/signals/signals.py`,
`src/tassall/model_store/model_store.py`
**Prerequisite:** `2026-04-30-mod-per-universe-lbp.md` must be applied first.

---

## Context

Read `AGENTS.md` before touching any files.

Currently Gate 1 (possession) always uses `ABSOLUTE` mode: any possession asset
with `score > rf_score` → offensive. This is correct for XDM/TDM/ADM.

BAA uses `BREADTH` mode: count how many possession (canary) assets have
**positive 13612W momentum** (score > 0, not compared against risk-free).
The breadth count drives a threshold: if 0 of N canaries are positive → fully
defensive; if 1+ are positive → offensive (for BAA's specific variant).

This modification adds `possession_mode` to `Model` and extends
`_compute_possession_signal()` to support both modes.

---

## Design Decisions

### `possession_mode` field on `Model`

Two values:
- `"ABSOLUTE"` — current XDM behavior: any asset_score > rf_score → offensive
- `"BREADTH"` — BAA behavior: count assets with score > 0; compare against threshold

Default: `"ABSOLUTE"` — all existing models unchanged.

### `possession_breadth_threshold` field on `Model`

Integer: minimum number of possession assets that must have positive momentum
to trigger offensive stance.

Default: `1` — "at least 1 of N must be positive" (BAA-Balanced behavior).
VAA uses `N` (all must be positive).
DAA uses a fractional rule — explicitly deferred; integer threshold covers
BAA and VAA for now.

### BREADTH mode: comparison against zero, not risk-free

In BREADTH mode, each possession asset's score is compared against **0**,
not against the risk-free score. A score > 0 means the asset has positive
momentum. This is the correct interpretation per the BAA/VAA papers and
distinguishes BREADTH from ABSOLUTE.

The risk-free ticker is still present in the possession universe indicators
(from the existing `_resolve_ticker_scope` logic) but is **not used** in
BREADTH mode comparison. The risk-free column is simply ignored.

### `possession_breadth_threshold` validation

Must be >= 1. Must be <= len(possession_tickers) if possession_tickers is
non-empty. Validated in `ModelStore._hydrate()`.

---

## What to Build

### 1. `src/tassall/contracts.py` — add two fields to `Model`

After `num_assets`:

```python
# Possession mode — controls Gate 1 behavior
possession_mode:               str = "ABSOLUTE"  # "ABSOLUTE" | "BREADTH"
possession_breadth_threshold:  int = 1           # min positive canaries for offensive
```

No other changes to `contracts.py`.

### 2. `src/tassall/model_store/model_store.py` — parse new fields

In `_hydrate()`, after `num_assets`:

```python
possession_mode = raw.get("possession_mode", "ABSOLUTE").strip().upper()
if possession_mode not in ("ABSOLUTE", "BREADTH"):
    raise ModelError(
        f"Model '{model_name}': 'possession_mode' must be 'ABSOLUTE' or "
        f"'BREADTH', got {possession_mode!r}"
    )

possession_breadth_threshold = int(
    raw.get("possession_breadth_threshold", 1)
)
if possession_breadth_threshold < 1:
    raise ModelError(
        f"Model '{model_name}': 'possession_breadth_threshold' must be "
        f">= 1, got {possession_breadth_threshold}"
    )
```

Add both fields to the `Model(...)` constructor call.

### 3. `src/tassall/signals/signals.py` — extend `_compute_possession_signal()`

Add a BREADTH branch to `_compute_possession_signal()`:

```python
def _compute_possession_signal(
    indicators: IndicatorData, model: Model
) -> pd.DataFrame:
    possession_universe_df = indicators.by_universe[_UNIVERSE_POSSESSION]
    scores = _extract_scores(possession_universe_df)

    rf_ticker = model.risk_free_ticker.ticker

    if model.possession_tickers:
        asset_tickers = [tc.ticker for tc in model.possession_tickers]
    else:
        asset_tickers = [tc.ticker for tc in model.offensive_tickers]

    if model.possession_mode == "BREADTH":
        # BREADTH mode: compare each canary score against 0 (not risk-free)
        # Count assets with positive momentum; compare against threshold
        missing = [t for t in asset_tickers if t not in scores.columns]
        if missing:
            raise ValueError(
                f"Possession signal (BREADTH): tickers missing from "
                f"IndicatorData: {missing}"
            )
        asset_scores = scores[asset_tickers]
        result_series = _possession_breadth_comparison(
            asset_scores,
            threshold=model.possession_breadth_threshold,
            index=scores.index,
            start_date=model.start_date,
        )
    else:
        # ABSOLUTE mode — existing behavior
        missing = [t for t in asset_tickers + [rf_ticker]
                   if t not in scores.columns]
        if missing:
            raise ValueError(
                f"Possession signal: expected tickers missing from "
                f"IndicatorData: {missing}"
            )
        asset_scores = scores[asset_tickers]
        rf_scores    = scores[[rf_ticker]]
        result_series = _possession_comparison(
            asset_scores, rf_scores, model.lbp_weighting,
            scores.index, model.start_date
        )

    return pd.DataFrame({"next_possession": result_series}, index=scores.index)
```

Add `_possession_breadth_comparison()` as a new module-level function:

```python
def _possession_breadth_comparison(
    asset_scores: pd.DataFrame,
    threshold: int,
    index: pd.Index,
    start_date: date = date.min,
) -> pd.Series:
    """
    BREADTH mode possession comparison.

    Counts how many possession assets have score > 0 (positive momentum).
    If the count >= threshold → "offensive", else → "defensive".

    NaN scores do not count as positive (they are excluded from the count).
    All-NaN row → "defensive" (same conservative behavior as ABSOLUTE mode).

    Parameters
    ----------
    asset_scores : pd.DataFrame
        date × possession_asset scores (flat, no risk-free column).
    threshold : int
        Minimum number of assets with positive score to trigger offensive.
    index : pd.Index
        Full index (for alignment).
    start_date : date
        Model start date — all-NaN rows before are warmup (DEBUG),
        on/after are data gaps (WARNING).
    """
    def _row_to_possession(row: pd.Series, row_date) -> str | float:
        valid = row.dropna()
        if valid.empty:
            # All-NaN handling — same pattern as _possession_comparison
            if pd.Timestamp(row_date).date() >= start_date:
                logger.warning(
                    "Possession (BREADTH): all-NaN row at %s — "
                    "defaulting to defensive",
                    row_date,
                )
            else:
                logger.debug(
                    "Possession (BREADTH): warmup NaN row at %s", row_date
                )
            return float("nan")

        n_positive = (valid > 0).sum()
        return (
            _POSSESSION_OFFENSIVE if n_positive >= threshold
            else _POSSESSION_DEFENSIVE
        )

    result = pd.Series(
        [_row_to_possession(row, dt) for dt, row in asset_scores.iterrows()],
        index=index,
        dtype=object,
    )
    return result
```

### 4. `src/tassall/contracts.py` — add `PossessionMode` string constants

Add near the top of the file with other string constants:

```python
POSSESSION_MODE_ABSOLUTE = "ABSOLUTE"
POSSESSION_MODE_BREADTH  = "BREADTH"
```

These are used as documentation/reference in the Signal layer — not required
for runtime, but make grep-ability better.

---

## Tests to Add — `tests/signals/test_signals.py`

Add `TestPossessionBreadthMode`:

```python
class TestPossessionBreadthMode:
    """Tests for BREADTH possession mode (BAA/VAA-style canary logic)."""

    def _make_breadth_model(
        self,
        possession_tickers: list[str],
        threshold: int = 1,
    ) -> Model:
        return _make_model(
            possession_tickers=possession_tickers,
            offensive_tickers=["SPY", "EFA", "IEF", "GLD"],
            defensive_tickers=["BIL"],
            rf_ticker="CASH",
            lbp_weighting="PERF",
            num_assets=1,
            possession_mode="BREADTH",
            possession_breadth_threshold=threshold,
        )

    def test_single_canary_positive_goes_offensive(self):
        """1 canary with score > 0, threshold=1 → offensive."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [-0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "offensive"

    def test_both_canaries_negative_goes_defensive(self):
        """Both canaries score <= 0, threshold=1 → defensive."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [-0.03], "BND": [-0.01], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "defensive"

    def test_threshold_2_requires_both_canaries_positive(self):
        """VAA-style: threshold=2 (all), only 1 positive → defensive."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [-0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "defensive"

    def test_threshold_2_both_positive_goes_offensive(self):
        """VAA-style: threshold=2, both positive → offensive."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.05], "BND": [0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "offensive"

    def test_zero_score_does_not_count_as_positive(self):
        """Score exactly 0 is not > 0 → does not count toward threshold."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.0], "BND": [0.0], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "defensive"

    def test_nan_canary_not_counted_as_positive(self):
        """NaN canary score excluded from count."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"VWO": [float("nan")], "BND": [0.02], "CASH": [0.01]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=2)
        # Only 1 valid positive (BND), threshold=2 → defensive
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "defensive"

    def test_rf_ticker_not_used_in_breadth_comparison(self):
        """BREADTH mode: possession compared against 0, not rf score."""
        dates = _ME_DATES[:1]
        # rf score is very high (0.99) — irrelevant in BREADTH mode
        indicators = _make_indicator_data(
            possession_scores={"VWO": [0.01], "CASH": [0.99]},
            offensive_scores={"SPY": [0.10]},
            defensive_scores={"BIL": [0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        # VWO score (0.01) > 0 → offensive, regardless of CASH score
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "offensive"

    def test_absolute_mode_unchanged(self):
        """ABSOLUTE mode still uses rf comparison after this modification."""
        dates = _ME_DATES[:1]
        indicators = _make_indicator_data(
            possession_scores={"SPY": [0.05], "CASHX": [0.02]},
            offensive_scores={"SPY": [0.05]},
            defensive_scores={"AGG": [0.01]},
            dates=dates,
        )
        model = _make_model(
            possession_tickers=[],
            offensive_tickers=["SPY"],
            rf_ticker="CASHX",
            lbp_weighting="PERF",
            possession_mode="ABSOLUTE",
        )
        result = SignalLayer().compute(indicators, model)
        assert result.by_universe["possession"].loc[dates[0], "next_possession"] \
               == "offensive"

    def test_multi_period_breadth_alternates(self):
        """Multi-period: breadth check per row independently."""
        dates = _ME_DATES[:3]
        indicators = _make_indicator_data(
            possession_scores={
                "VWO": [0.05, -0.03, 0.02],
                "BND": [-0.01, -0.02, 0.03],
                "CASH": [0.01, 0.01, 0.01],
            },
            offensive_scores={"SPY": [0.10, 0.05, 0.08]},
            defensive_scores={"BIL": [0.01, 0.01, 0.01]},
            dates=dates,
        )
        model = self._make_breadth_model(["VWO", "BND"], threshold=1)
        result = SignalLayer().compute(indicators, model)
        poss = result.by_universe["possession"]["next_possession"]
        assert poss.iloc[0] == "offensive"   # VWO positive
        assert poss.iloc[1] == "defensive"   # both negative
        assert poss.iloc[2] == "offensive"   # both positive
```

Also add to `TestModelStore` (or `TestErrorCases` in `test_model_store.py`):

```python
def test_invalid_possession_mode_raises(self, tmp_path):
    ini = tmp_path / "bad.ini"
    ini.write_text(
        "[BAD]\n"
        "description: Bad possession mode\n"
        "strategy: BAA\n"
        "offensive_tickers: SPY EFA\n"
        "defensive_tickers: IEF\n"
        "possession_tickers: VWO BND\n"
        "possession_mode: CANARY\n"   # invalid
        "lbp_lengths: 12\n"
        "lbp_units: M\n"
        "lbp_weights: 100\n"
    )
    with pytest.raises(ModelError, match="possession_mode"):
        make_model_store().load("BAD", tmp_path)

def test_possession_breadth_threshold_zero_raises(self, tmp_path):
    ini = tmp_path / "bad.ini"
    ini.write_text(
        "[BAD]\n"
        "description: Bad threshold\n"
        "strategy: BAA\n"
        "offensive_tickers: SPY EFA\n"
        "defensive_tickers: IEF\n"
        "possession_tickers: VWO BND\n"
        "possession_mode: BREADTH\n"
        "possession_breadth_threshold: 0\n"
        "lbp_lengths: 12\n"
        "lbp_units: M\n"
        "lbp_weights: 100\n"
    )
    with pytest.raises(ModelError, match="possession_breadth_threshold"):
        make_model_store().load("BAD", tmp_path)
```

---

## Verification

```powershell
# 1. Full test suite — must be green
python -m pytest tests/ -v

# 2. TDM run unchanged — ABSOLUTE mode, no regressions
tassall TDM
# Expected: identical CAGR/metrics to pre-modification run

# 3. New breadth tests pass
python -m pytest tests/signals/test_signals.py::TestPossessionBreadthMode -v
```

---

## Hard Constraints

- **`ABSOLUTE` mode behavior is completely unchanged** — all existing
  XDM/TDM/ADM behavior preserved; new fields default to `ABSOLUTE`/`1`
- **BREADTH compares against 0, not risk-free** — do not introduce
  rf comparison in BREADTH mode under any circumstances
- **NaN scores do not count as positive** in BREADTH mode — same
  conservative NaN handling as ABSOLUTE mode
- **`_possession_comparison()` is unchanged** — ABSOLUTE mode still
  uses the existing function; do not refactor it
- **`possession_mode` field is a plain string** not an enum — consistent
  with existing `lbp_weighting` string convention

## Files to Modify

- `src/tassall/contracts.py` — add `possession_mode`, `possession_breadth_threshold`,
  `POSSESSION_MODE_ABSOLUTE`, `POSSESSION_MODE_BREADTH` constants
- `src/tassall/model_store/model_store.py` — parse and validate new fields
- `src/tassall/signals/signals.py` — add BREADTH branch to
  `_compute_possession_signal()`, add `_possession_breadth_comparison()`
- `tests/signals/test_signals.py` — add `TestPossessionBreadthMode`
- `tests/test_model_store.py` — add two error case tests

## Files to Leave Alone

- `src/tassall/indicators/` — untouched
- All other test files
- All configs

## Post-Completion: Update `AGENTS.md`

Add to Signal Layer rules:
```
- **Gate 1 possession_mode:**
  - `ABSOLUTE` (default): any `asset_score > rf_score` → offensive (XDM/TDM/ADM)
  - `BREADTH`: count assets with `score > 0`; if count >= `possession_breadth_threshold`
    → offensive; rf score is NOT used in BREADTH mode comparison (BAA/VAA)
- `possession_breadth_threshold`: minimum positive canaries for offensive; default 1
```
