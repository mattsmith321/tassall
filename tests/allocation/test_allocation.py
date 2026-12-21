"""
test_allocation.py — Allocation layer test suite.

Mirrors the structure of tests/decisions/test_decisions.py.

## Test classes

  TestShift              — shift(1) is applied correctly to all three outputs
  TestWeightDistribution — weight math: equal split, single asset, num_assets > 1
  TestNaNPassthrough     — warmup NaN rows propagate correctly
  TestMultiAsset         — num_assets=2 behaviour (equal split, partial fill)
  TestAuditTrail         — signal_period and possession audit fields
  TestEdgeCases          — unknown ticker, all-NaN index, single-row input

## Conventions (from DECISIONS.md)

  - Build minimal synthetic DecisionData in helpers — do not call DecisionLayer.
  - np.allclose() for float comparisons, never pytest.approx on Series.
  - Label-based NaN injection, not position-based.
  - One class per logical group.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tassall.allocation.allocation import (
    AllocationLayer,
    _build_signal_period,
    _build_ticker_columns,
    _build_weights,
    _shift_chosen_assets,
    _shift_possession,
    _shift_universe_assets,
)
from tassall.contracts import AllocationSeries, DecisionData, Model, TickerConfig

# ===========================================================================
# Shared test fixtures and helpers
# ===========================================================================


def _make_monthly_index(n: int, start: str = "2020-01-31") -> pd.DatetimeIndex:
    """Return a month-end DatetimeIndex of length n starting at start."""
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_model(
    offensive: list[str] | None = None,
    defensive: list[str] | None = None,
    risk_free: str = "CASH",
    num_assets: int = 1,
    num_defensive_assets: int = 1,
) -> Model:
    """
    Build a minimal Model for allocation tests.

    Defaults: offensive=["SPY"], defensive=["AGG"], risk_free="CASH".
    """
    off = offensive or ["SPY"]
    dfn = defensive or ["AGG"]
    return Model(
        name="test",
        description="test model",
        strategy="XDM",
        offensive_tickers=[TickerConfig(ticker=t, source="YF") for t in off],
        defensive_tickers=[TickerConfig(ticker=t, source="YF") for t in dfn],
        risk_free_ticker=TickerConfig(ticker=risk_free, source="PV"),
        num_assets=num_assets,
        num_defensive_assets=num_defensive_assets,
        trading_frequency="ME",
    )


def _make_decisions(
    n: int = 6,
    offensive_assets: list[str | None] | None = None,
    defensive_assets: list[str | None] | None = None,
    possession_values: list[str | None] | None = None,
    warmup: int = 1,
    start: str = "2020-01-31",
    num_assets: int = 1,
) -> DecisionData:
    """
    Build a minimal synthetic DecisionData for unit tests.

    Parameters
    ----------
    n               : total number of rows (warmup + signal rows)
    offensive_assets: per-row asset for slot 1 when offensive (len must be n)
    defensive_assets: per-row asset for slot 1 when defensive (len must be n)
    possession_values: per-row possession string ("offensive"|"defensive"|None)
    warmup          : number of leading NaN rows
    start           : first index date string
    num_assets      : number of asset slots (1 for most tests)
    """
    index = _make_monthly_index(n, start)

    # Default possession: warmup rows NaN, then alternating offensive/defensive
    if possession_values is None:
        poss_list: list[str | None] = [None] * warmup
        for i in range(n - warmup):
            poss_list.append("offensive" if i % 2 == 0 else "defensive")
    else:
        poss_list = possession_values

    possession = pd.Series(
        poss_list, index=index, dtype=object, name="final_possession"
    )

    off_values = (
        offensive_assets
        if offensive_assets is not None
        else [None] * warmup + ["SPY"] * (n - warmup)
    )
    def_values = (
        defensive_assets
        if defensive_assets is not None
        else [None] * warmup + ["AGG"] * (n - warmup)
    )

    # Build final_assets DataFrame (object dtype, mirrors Decision layer output)
    rows: list[list] = []
    for i, poss in enumerate(poss_list):
        if poss is None:
            rows.append([None] * num_assets)
        elif poss == "offensive":
            asset = off_values[i]
            rows.append([asset] + [None] * (num_assets - 1))
        else:
            asset = def_values[i]
            rows.append([asset] + [None] * (num_assets - 1))

    cols = [f"final_asset_{i + 1}" for i in range(num_assets)]
    final_assets = pd.DataFrame(rows, index=index, columns=cols, dtype=object)
    universe_cols = [f"next_asset_{i + 1}" for i in range(num_assets)]
    universe_assets = {
        "offensive": pd.DataFrame(
            [[asset] + [None] * (num_assets - 1) for asset in off_values],
            index=index,
            columns=universe_cols,
            dtype=object,
        ),
        "defensive": pd.DataFrame(
            [[asset] + [None] * (num_assets - 1) for asset in def_values],
            index=index,
            columns=universe_cols,
            dtype=object,
        ),
    }

    # decisions audit DataFrame — minimal; Allocation layer ignores it
    decisions_df = pd.DataFrame(
        {
            "signal_reason": ["best_asset"] * n,
            "final_reason": ["best_asset"] * n,
            "overridden": [False] * n,
            "override_cause": [None] * n,
        },
        index=index,
        dtype=object,
    )

    return DecisionData(
        decisions=decisions_df,
        final_assets=final_assets,
        universe_assets=universe_assets,
        final_possession=possession,
        trading_frequency="ME",
    )


# ===========================================================================
# TestShift
# ===========================================================================


class TestShift:
    """shift(1) is applied correctly to chosen_assets, possession, signal_period."""

    def test_chosen_assets_shifted_by_one_period(self):
        """chosen_assets[t] must equal final_assets[t-1]."""
        decisions = _make_decisions(n=4, warmup=1)
        result = _shift_chosen_assets(decisions.final_assets)

        # Row 0 (first row after shift) must be NaN
        assert result.iloc[0].isna().all()

        # Rows 1..N must equal original rows 0..N-1
        original = decisions.final_assets
        for i in range(1, len(result)):
            for col in result.columns:
                orig_val = original.iloc[i - 1][col]
                shifted_val = result.iloc[i][col]
                if orig_val is None or (
                    isinstance(orig_val, float) and np.isnan(orig_val)
                ):
                    assert pd.isna(shifted_val), (
                        f"Row {i} col {col}: expected NaN, got {shifted_val}"
                    )
                else:
                    assert shifted_val == orig_val, (
                        f"Row {i} col {col}: expected {orig_val}, got {shifted_val}"
                    )

    def test_possession_shifted_by_one_period(self):
        """possession[t] must equal final_possession[t-1]."""
        decisions = _make_decisions(n=4, warmup=1)
        result = _shift_possession(decisions.final_possession)

        # First row is NaN after shift
        assert pd.isna(result.iloc[0])

        # Remaining rows align with the prior period
        original = decisions.final_possession
        for i in range(1, len(result)):
            orig_val = original.iloc[i - 1]
            shifted_val = result.iloc[i]
            if pd.isna(orig_val):
                assert pd.isna(shifted_val)
            else:
                assert shifted_val == orig_val

    def test_universe_assets_shift_every_slot_by_one_period(self):
        """Both num_assets=2 universe frames shift without dropping a slot."""
        decisions = _make_decisions(n=4, warmup=0, num_assets=2)
        index = decisions.final_assets.index
        decisions.universe_assets = {
            "offensive": pd.DataFrame(
                {
                    "next_asset_1": ["SPY", "QQQ", "SPY", "QQQ"],
                    "next_asset_2": ["EFA", "IWM", "EFA", "IWM"],
                },
                index=index,
            ),
            "defensive": pd.DataFrame(
                {
                    "next_asset_1": ["AGG", "BIL", "AGG", "BIL"],
                    "next_asset_2": ["IEF", "TLT", "IEF", "TLT"],
                },
                index=index,
            ),
        }

        shifted = _shift_universe_assets(decisions.universe_assets)

        assert set(shifted) == {"offensive", "defensive"}
        for universe, original in decisions.universe_assets.items():
            pd.testing.assert_frame_equal(shifted[universe], original.shift(1))
            assert list(shifted[universe].columns) == [
                "next_asset_1",
                "next_asset_2",
            ]
            assert shifted[universe].iloc[0].isna().all()

    def test_signal_period_is_shifted_index(self):
        """signal_period[t] must equal the index date of decisions[t-1]."""
        decisions = _make_decisions(n=5, warmup=1)
        result = _build_signal_period(decisions.final_assets)

        index = decisions.final_assets.index

        # First value is NaT
        assert pd.isna(result.iloc[0])

        # Rows 1..N must equal the prior index date
        for i in range(1, len(result)):
            assert result.iloc[i] == index[i - 1]

    def test_shift_preserves_index(self):
        """Shifted outputs must retain the original index, not a new one."""
        decisions = _make_decisions(n=4, warmup=1)
        original_index = decisions.final_assets.index

        shifted_assets = _shift_chosen_assets(decisions.final_assets)
        shifted_poss = _shift_possession(decisions.final_possession)
        sig_period = _build_signal_period(decisions.final_assets)

        pd.testing.assert_index_equal(shifted_assets.index, original_index)
        pd.testing.assert_index_equal(shifted_poss.index, original_index)
        pd.testing.assert_index_equal(sig_period.index, original_index)

    def test_full_compute_shift_alignment(self):
        """
        End-to-end: weights[t] is driven by final_assets[t-1].
        The first non-NaN weight row must correspond to the first non-NaN
        decision row shifted forward by one period.

        With warmup=1:
          final_assets: row 0 = NaN (warmup), row 1 = first live decision
          after shift(1): row 0 = NaN (shift), row 1 = NaN (was warmup),
                          row 2 = first live weight  ← assert here
        """
        warmup = 1
        decisions = _make_decisions(n=5, warmup=warmup)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        # Rows 0..warmup must be NaN (shift artifact + propagated warmup rows)
        for i in range(warmup + 1):
            assert result.weights.iloc[i].isna().all(), (
                f"Row {i} expected all-NaN, got {result.weights.iloc[i].tolist()}"
            )

        # Row warmup+1 is the first live weight row — driven by final_assets[warmup]
        first_live_asset = decisions.final_assets.iloc[warmup]["final_asset_1"]
        assert result.weights.iloc[warmup + 1][first_live_asset] == pytest.approx(1.0)


# ===========================================================================
# TestWeightDistribution
# ===========================================================================


class TestWeightDistribution:
    """Weight math: equal split, single asset, row sums."""

    def test_single_asset_gets_full_weight(self):
        """num_assets=1, one ticker filled → weight = 1.0."""
        warmup = 1
        decisions = _make_decisions(
            n=4,
            warmup=warmup,
            possession_values=[None, "offensive", "offensive", "offensive"],
        )
        model = _make_model()
        result = _build_weights(
            _shift_chosen_assets(decisions.final_assets),
            _build_ticker_columns(model),
        )

        # After shift(1) with warmup=1: rows 0 and 1 are NaN.
        # First live weight row is at iloc[warmup+1] = iloc[2].
        first_live = warmup + 1
        assert result.iloc[first_live]["SPY"] == pytest.approx(1.0)
        assert np.isclose(result.iloc[first_live].sum(), 1.0)

    def test_non_warmup_rows_sum_to_one(self):
        """Every non-NaN row must sum to exactly 1.0."""
        decisions = _make_decisions(n=8, warmup=2)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        for i, (_, row) in enumerate(result.weights.iterrows()):
            if row.isna().all():
                continue  # warmup row — skip
            row_sum = row.sum()
            assert np.isclose(row_sum, 1.0), f"Row {i} sums to {row_sum}, expected 1.0"

    def test_zero_weight_for_untouched_tickers(self):
        """Tickers in the column set but not held in a period get weight 0.0."""
        warmup = 1
        decisions = _make_decisions(
            n=4,
            warmup=warmup,
            possession_values=[None, "offensive", "offensive", "offensive"],
        )
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        result = _build_weights(
            _shift_chosen_assets(decisions.final_assets),
            _build_ticker_columns(model),
        )

        # First live weight row: SPY held, AGG and CASH not held → 0.0
        first_live = warmup + 1
        assert result.iloc[first_live]["AGG"] == pytest.approx(0.0)
        assert result.iloc[first_live]["CASH"] == pytest.approx(0.0)

    def test_defensive_ticker_gets_weight_when_defensive(self):
        """Defensive periods: defensive ticker receives 1.0, offensive ticker 0.0."""
        warmup = 1
        decisions = _make_decisions(
            n=4,
            warmup=warmup,
            possession_values=[None, "defensive", "defensive", "defensive"],
        )
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        # First live weight row: AGG = 1.0, SPY = 0.0
        first_live = warmup + 1
        assert result.weights.iloc[first_live]["AGG"] == pytest.approx(1.0)
        assert result.weights.iloc[first_live]["SPY"] == pytest.approx(0.0)

    def test_weights_dtype_is_float64(self):
        """weights DataFrame must be float64 — not object, not mixed."""
        decisions = _make_decisions(n=4, warmup=1)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        for col in result.weights.columns:
            assert result.weights[col].dtype == np.float64, (
                f"Column {col} has dtype {result.weights[col].dtype}, expected float64"
            )


# ===========================================================================
# TestNaNPassthrough
# ===========================================================================


class TestNaNPassthrough:
    """Warmup NaN rows propagate correctly — no truncation in this layer."""

    def test_warmup_rows_are_nan_in_weights(self):
        """All warmup rows must appear as NaN rows in weights."""
        warmup = 3
        decisions = _make_decisions(n=6, warmup=warmup)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        # After shift(1), warmup rows become rows 0..warmup (one extra NaN from shift)
        nan_rows = result.weights[result.weights.isna().all(axis=1)]
        assert len(nan_rows) == warmup + 1, (
            f"Expected {warmup + 1} NaN rows (warmup={warmup} + shift), "
            f"got {len(nan_rows)}"
        )

    def test_warmup_rows_are_nan_in_chosen_assets(self):
        """Warmup rows in chosen_assets must be all-NaN."""
        warmup = 2
        decisions = _make_decisions(n=5, warmup=warmup)
        result = _shift_chosen_assets(decisions.final_assets)

        # Original warmup rows (0..warmup-1) shift to rows 1..warmup.
        # Row 0 is always NaN after shift.
        for i in range(warmup + 1):
            assert result.iloc[i].isna().all(), (
                f"Row {i} of chosen_assets expected all-NaN, got {result.iloc[i].tolist()}"
            )

    def test_output_row_count_equals_input_row_count(self):
        """No rows are added or dropped by the Allocation layer."""
        n = 10
        decisions = _make_decisions(n=n, warmup=2)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert len(result.weights) == n
        assert len(result.possession) == n
        assert len(result.chosen_assets) == n
        assert len(result.signal_period) == n

    def test_no_truncation_of_warmup_rows(self):
        """The Allocation layer must NOT truncate — index must match input exactly."""
        decisions = _make_decisions(n=8, warmup=3)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        pd.testing.assert_index_equal(
            result.weights.index, decisions.final_assets.index
        )

    def test_possession_nan_in_warmup_rows(self):
        """Possession Series must be NaN for warmup rows after shift."""
        warmup = 2
        decisions = _make_decisions(n=6, warmup=warmup)
        layer = AllocationLayer()
        model = _make_model()
        result = layer.compute(decisions, model)

        for i in range(warmup + 1):
            assert pd.isna(result.possession.iloc[i]), (
                f"Row {i} possession expected NaN, got {result.possession.iloc[i]}"
            )


# ===========================================================================
# TestMultiAsset
# ===========================================================================


class TestMultiAsset:
    """num_assets=2 behaviour: equal split, partial fill."""

    def _make_two_asset_decisions(
        self,
        n: int = 5,
        warmup: int = 1,
        slot1: list[str | None] | None = None,
        slot2: list[str | None] | None = None,
        possession_values: list[str | None] | None = None,
    ) -> DecisionData:
        """Build DecisionData with two asset slots."""
        index = _make_monthly_index(n)

        if possession_values is None:
            poss_list: list[str | None] = [None] * warmup + ["offensive"] * (n - warmup)
        else:
            poss_list = possession_values

        possession = pd.Series(poss_list, index=index, dtype=object)

        s1 = slot1 or ([None] * warmup + ["SPY"] * (n - warmup))
        s2 = slot2 or ([None] * warmup + ["QQQ"] * (n - warmup))

        final_assets = pd.DataFrame(
            {"final_asset_1": s1, "final_asset_2": s2},
            index=index,
            dtype=object,
        )

        decisions_df = pd.DataFrame(
            {
                "signal_reason": ["best_asset"] * n,
                "final_reason": ["best_asset"] * n,
                "overridden": [False] * n,
                "override_cause": [None] * n,
            },
            index=index,
            dtype=object,
        )

        return DecisionData(
            decisions=decisions_df,
            final_assets=final_assets,
            universe_assets={
                "offensive": final_assets.rename(
                    columns={
                        "final_asset_1": "next_asset_1",
                        "final_asset_2": "next_asset_2",
                    }
                ).copy(),
                "defensive": final_assets.rename(
                    columns={
                        "final_asset_1": "next_asset_1",
                        "final_asset_2": "next_asset_2",
                    }
                ).copy(),
            },
            final_possession=possession,
            trading_frequency="ME",
        )

    def test_two_full_slots_equal_weight(self):
        """Both slots filled → each ticker gets 0.5."""
        warmup = 1
        decisions = self._make_two_asset_decisions(n=5, warmup=warmup)
        model = _make_model(offensive=["SPY", "QQQ"], num_assets=2)
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        # After shift(1) with warmup=1: first live weight is at iloc[warmup+1]
        first_live = warmup + 1
        assert result.weights.iloc[first_live]["SPY"] == pytest.approx(0.5)
        assert result.weights.iloc[first_live]["QQQ"] == pytest.approx(0.5)
        assert np.isclose(result.weights.iloc[first_live].sum(), 1.0)

    def test_one_slot_filled_gets_full_weight(self):
        """Only slot 1 filled (slot 2 = None) → slot 1 ticker gets 1.0."""
        warmup = 1
        decisions = self._make_two_asset_decisions(
            n=5,
            warmup=warmup,
            slot1=[None, "SPY", "SPY", "SPY", "SPY"],
            slot2=[None, None, None, None, None],
        )
        model = _make_model(offensive=["SPY", "QQQ"], num_assets=2)
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        first_live = warmup + 1
        assert result.weights.iloc[first_live]["SPY"] == pytest.approx(1.0)
        assert result.weights.iloc[first_live]["QQQ"] == pytest.approx(0.0)
        assert np.isclose(result.weights.iloc[first_live].sum(), 1.0)

    def test_two_different_tickers_across_periods(self):
        """Slot assignments can differ per period — weights follow them correctly."""
        warmup = 1
        decisions = self._make_two_asset_decisions(
            n=6,
            warmup=warmup,
            slot1=[None, "SPY", "SPY", "QQQ", "QQQ", "QQQ"],
            slot2=[None, "QQQ", None, "SPY", None, None],
        )
        model = _make_model(offensive=["SPY", "QQQ"], num_assets=2)
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        # After shift(1) with warmup=1:
        #   rows 0,1 → NaN
        #   row 2 ← shifted row 1 (SPY + QQQ both filled) → 0.5 each
        #   row 3 ← shifted row 2 (SPY only)              → SPY = 1.0
        first_live = warmup + 1
        assert result.weights.iloc[first_live]["SPY"] == pytest.approx(0.5)
        assert result.weights.iloc[first_live]["QQQ"] == pytest.approx(0.5)

        assert result.weights.iloc[first_live + 1]["SPY"] == pytest.approx(1.0)
        assert result.weights.iloc[first_live + 1]["QQQ"] == pytest.approx(0.0)

    def test_chosen_assets_has_correct_column_names(self):
        """chosen_assets columns must be final_asset_1..N (no rename)."""
        decisions = self._make_two_asset_decisions(n=4, warmup=1)
        model = _make_model(num_assets=2)
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert list(result.chosen_assets.columns) == ["final_asset_1", "final_asset_2"]

    def test_three_defensive_slots_receive_equal_weights(self):
        decisions = _make_decisions(
            n=3,
            warmup=0,
            num_assets=3,
            possession_values=["defensive"] * 3,
            defensive_assets=["AGG"] * 3,
        )
        decisions.final_assets.loc[:, :] = ["AGG", "TLT", "BIL"]
        model = _make_model(
            defensive=["AGG", "TLT", "BIL"],
            num_assets=1,
            num_defensive_assets=3,
        )

        result = AllocationLayer().compute(decisions, model)

        assert np.allclose(
            result.weights.iloc[1][["AGG", "TLT", "BIL"]],
            [1 / 3, 1 / 3, 1 / 3],
        )


# ===========================================================================
# TestAuditTrail
# ===========================================================================


class TestAuditTrail:
    """signal_period and possession audit fields."""

    def test_signal_period_name(self):
        """signal_period Series must be named 'signal_period'."""
        decisions = _make_decisions(n=4, warmup=1)
        result = _build_signal_period(decisions.final_assets)
        assert result.name == "signal_period"

    def test_signal_period_first_value_is_nat(self):
        """First value of signal_period must be NaT."""
        decisions = _make_decisions(n=4, warmup=1)
        result = _build_signal_period(decisions.final_assets)
        assert pd.isna(result.iloc[0])

    def test_signal_period_values_are_prior_index_dates(self):
        """signal_period[t] == index[t-1] for all t > 0."""
        decisions = _make_decisions(n=6, warmup=1)
        result = _build_signal_period(decisions.final_assets)
        index = decisions.final_assets.index

        for i in range(1, len(result)):
            assert result.iloc[i] == index[i - 1], (
                f"signal_period[{i}] = {result.iloc[i]}, expected {index[i - 1]}"
            )

    def test_possession_matches_prior_period_final_possession(self):
        """AllocationSeries.possession[t] must equal final_possession[t-1]."""
        decisions = _make_decisions(n=6, warmup=1)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        fp = decisions.final_possession
        for i in range(1, len(result.possession)):
            orig = fp.iloc[i - 1]
            alloc = result.possession.iloc[i]
            if pd.isna(orig):
                assert pd.isna(alloc)
            else:
                assert alloc == orig

    def test_possession_offensive_and_defensive_values(self):
        """Possession values in the output must be 'offensive' or 'defensive' (or NaN)."""
        decisions = _make_decisions(n=8, warmup=2)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        valid_values = {"offensive", "defensive", "cash"}
        for val in result.possession:
            if pd.isna(val):
                continue
            assert val in valid_values, f"Unexpected possession value: {val!r}"


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    """Unknown ticker in weights, single-row input, all-NaN input."""

    def test_ticker_column_set_deduplication(self):
        """If the same ticker appears in both offensive and defensive, it appears once."""
        model = _make_model(offensive=["SPY", "AGG"], defensive=["AGG", "TLT"])
        cols = _build_ticker_columns(model)

        # AGG appears in both — should be deduplicated
        assert cols.count("AGG") == 1
        # All four unique tickers must be present
        assert set(cols) == {"SPY", "AGG", "TLT", "CASH"}

    def test_ticker_column_set_order(self):
        """Column order: offensive first (config order), then defensive, then risk_free."""
        model = _make_model(offensive=["SPY", "QQQ"], defensive=["AGG", "TLT"])
        cols = _build_ticker_columns(model)
        assert cols == ["SPY", "QQQ", "AGG", "TLT", "CASH"]

    def test_risk_free_ticker_in_column_set(self):
        """Risk-free ticker must always appear in the weights column set."""
        model = _make_model(risk_free="CASH")
        cols = _build_ticker_columns(model)
        assert "CASH" in cols

    def test_single_row_input(self):
        """Single-row DecisionData (edge case: n=1). Shift produces 1 NaN row."""
        decisions = _make_decisions(n=1, warmup=1)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert len(result.weights) == 1
        assert result.weights.iloc[0].isna().all()

    def test_all_warmup_input(self):
        """All rows are warmup NaN — all outputs must be NaN."""
        decisions = _make_decisions(n=4, warmup=4)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert result.weights.isna().all().all()
        assert result.possession.isna().all()
        assert result.chosen_assets.isna().all().all()
        # signal_period: row 0 is NaT, rest are prior index dates (all warmup dates)
        assert pd.isna(result.signal_period.iloc[0])

    def test_unknown_ticker_logs_warning(self, caplog):
        """
        If a ticker in chosen_assets is not in the column set, a warning is logged
        and the row does NOT crash. The row will not sum to 1.0 — that is intentional
        (it surfaces the upstream data issue rather than silently discarding weight).
        """
        import logging

        decisions = _make_decisions(
            n=3,
            warmup=1,
            possession_values=[None, "offensive", "offensive"],
        )
        # Inject an unknown ticker directly into final_assets
        decisions.final_assets.iloc[1, 0] = "UNKNOWN_TICKER"

        model = _make_model(offensive=["SPY"], defensive=["AGG"])

        with caplog.at_level(logging.WARNING, logger="tassall.allocation"):
            _build_weights(
                _shift_chosen_assets(decisions.final_assets),
                _build_ticker_columns(model),
            )

        assert any("UNKNOWN_TICKER" in record.message for record in caplog.records), (
            "Expected a warning about UNKNOWN_TICKER in chosen_assets"
        )

    def test_allocation_series_contract_fields(self):
        """Tactical allocations carry their decision fields and no portfolio schedule."""
        decisions = _make_decisions(n=4, warmup=1)
        model = _make_model()
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert isinstance(result, AllocationSeries)
        assert isinstance(result.weights, pd.DataFrame)
        assert isinstance(result.possession, pd.Series)
        assert isinstance(result.chosen_assets, pd.DataFrame)
        assert isinstance(result.signal_period, pd.Series)
        assert result.rebalance_due is None and result.closing_weights is None

    def test_weights_columns_fixed_regardless_of_period(self):
        """
        The weights column set must be identical for all rows — fixed at construction,
        not variable per period.
        """
        decisions = _make_decisions(n=6, warmup=1)
        model = _make_model(offensive=["SPY"], defensive=["AGG"])
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        expected_cols = _build_ticker_columns(model)
        assert list(result.weights.columns) == expected_cols

    def test_cash_column_present_even_when_never_held(self):
        """CASH column must appear in weights even when no cash period occurs."""
        decisions = _make_decisions(
            n=5,
            warmup=1,
            possession_values=[
                None,
                "offensive",
                "offensive",
                "defensive",
                "offensive",
            ],
        )
        model = _make_model(risk_free="CASH")
        layer = AllocationLayer()
        result = layer.compute(decisions, model)

        assert "CASH" in result.weights.columns

    def test_benchmark_ticker_excluded_from_columns(self):
        """The benchmark is never held — it must not appear in the weights
        column set (unless it independently belongs to a universe)."""
        model = Model(
            name="test",
            description="test model",
            strategy="XDM",
            offensive_tickers=[TickerConfig(ticker="SPY", source="YF")],
            defensive_tickers=[TickerConfig(ticker="AGG", source="YF")],
            risk_free_ticker=TickerConfig(ticker="CASH", source="PV"),
            benchmark_ticker=TickerConfig(ticker="BENCH", source="YF"),
            num_assets=1,
            trading_frequency="ME",
        )
        cols = _build_ticker_columns(model)
        assert "BENCH" not in cols
        assert cols == ["SPY", "AGG", "CASH"]

    def test_cash_possession_value_shifts_through(self):
        """Forward-compat: a 'cash' possession (future TIMEOUT override)
        shifts through this layer unchanged — no translation."""
        decisions = _make_decisions(
            n=4,
            warmup=1,
            possession_values=[None, "cash", "offensive", "offensive"],
        )
        model = _make_model()
        result = AllocationLayer().compute(decisions, model)

        # possession[t] = final_possession[t-1]
        assert result.possession.iloc[2] == "cash"

    def test_live_row_with_no_picks_yields_nan_weights(self):
        """A live period where possession is set but every asset slot is
        empty (Signal produced no picks) gets a NaN weights row — same
        treatment as warmup, NOT a zero row. Simulation's NaN policy owns
        what happens next."""
        decisions = _make_decisions(
            n=4,
            warmup=1,
            possession_values=[None, "offensive", "offensive", "offensive"],
        )
        decisions.final_assets.iloc[1, 0] = None  # live row, no pick

        model = _make_model()
        result = AllocationLayer().compute(decisions, model)

        # Shifted: row 2 carries the no-pick decision from row 1
        assert result.weights.iloc[2].isna().all()
        assert result.possession.iloc[2] == "offensive"  # possession still live


# ===========================================================================
# TestDuplicateSlots
# ===========================================================================


class TestDuplicateSlots:
    """A ticker occupying multiple slots accumulates weight (k slots → k/n) —
    the sums-to-1.0 invariant must not depend on upstream slot uniqueness."""

    def _weights_for(self, slots: list, ticker_columns: list[str]) -> pd.Series:
        index = _make_monthly_index(1)
        cols = [f"final_asset_{i + 1}" for i in range(len(slots))]
        chosen = pd.DataFrame([slots], index=index, columns=cols, dtype=object)
        # No shift here — _build_weights operates on already-shifted frames
        return _build_weights(chosen, ticker_columns).iloc[0]

    def test_same_ticker_in_both_slots_gets_full_weight(self):
        row = self._weights_for(["SPY", "SPY"], ["SPY", "QQQ", "CASH"])
        assert row["SPY"] == pytest.approx(1.0)
        assert np.isclose(row.sum(), 1.0)

    def test_ticker_in_two_of_three_slots_gets_two_thirds(self):
        row = self._weights_for(["SPY", "SPY", "QQQ"], ["SPY", "QQQ", "CASH"])
        assert row["SPY"] == pytest.approx(2.0 / 3.0)
        assert row["QQQ"] == pytest.approx(1.0 / 3.0)
        assert np.isclose(row.sum(), 1.0)
