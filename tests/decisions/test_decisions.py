"""
test_decisions.py — Decision layer unit tests.

Mirrors the structure of tests/signals/test_signals.py.

Tests are organized into classes by logical concern:
  TestPassThrough       — core pass-through behavior (BEST_ASSET, no overrides)
  TestNaNPassthrough    — warmup rows and all-NaN periods propagate correctly
  TestFinalAssets       — final_assets mirrors Signal based on possession
  TestDecisionsSchema   — decisions DataFrame has correct columns and types
  TestEdgeCases         — num_assets > 1, single-row, all-offensive, all-defensive
  TestDefensiveBranches — unknown possession value, missing dates, copy safety
  TestReasonsReexport   — decisions.reasons convenience module stays wired

All tests build synthetic SignalData directly — no SignalLayer or IndicatorLayer
calls (unit test boundary). Models are built locally via _make_model (real
Model dataclass, minimal fields).
"""

from __future__ import annotations

from collections.abc import Callable
from statistics import median
from time import perf_counter

import numpy as np
import pandas as pd
import pytest

from tassall.contracts import (
    DecisionData,
    DecisionReason,
    LbpConfig,
    Model,
    SignalData,
    TaaConfig,
    TickerConfig,
)
from tassall.decisions.decisions import (
    DecisionLayer,
    _build_final_assets,
)

# ===========================================================================
# Shared test helpers
# ===========================================================================


def _make_monthly_index(n: int, start: str = "2020-01-31") -> pd.DatetimeIndex:
    """Return a month-end DatetimeIndex of length n starting at start."""
    return pd.date_range(start=start, periods=n, freq="ME")


def _make_signal_data(
    possession: list,  # "offensive" | "defensive" | None (NaN)
    offensive_assets: list,  # list of ticker strings or None per period
    defensive_assets: list,  # list of ticker strings or None per period
    num_assets: int = 1,
    num_defensive_assets: int | None = None,
) -> SignalData:
    """
    Build a synthetic SignalData from plain lists.

    Each element in offensive_assets / defensive_assets is either a ticker
    string (for num_assets=1) or a list of ticker strings (for num_assets>1),
    or None to represent NaN.
    """
    n = len(possession)
    index = _make_monthly_index(n)

    # Possession DataFrame
    poss_series = pd.Series(
        [np.nan if v is None else v for v in possession],
        index=index,
        name="next_possession",
        dtype=object,
    )
    poss_df = pd.DataFrame({"next_possession": poss_series})

    def _build_asset_df(assets: list, num_assets: int) -> pd.DataFrame:
        cols = [f"next_asset_{i + 1}" for i in range(num_assets)]
        rows = []
        for entry in assets:
            if entry is None:
                rows.append([None] * num_assets)
            elif isinstance(entry, list):
                padded = entry[:num_assets] + [None] * (num_assets - len(entry))
                rows.append(padded)
            else:
                # scalar — single asset, num_assets=1
                rows.append([entry] + [None] * (num_assets - 1))
        return pd.DataFrame(rows, columns=cols, index=index, dtype=object)

    defensive_width = (
        num_assets if num_defensive_assets is None else num_defensive_assets
    )
    off_df = _build_asset_df(offensive_assets, num_assets)
    def_df = _build_asset_df(defensive_assets, defensive_width)

    return SignalData(
        by_universe={
            "possession": poss_df,
            "offensive": off_df,
            "defensive": def_df,
        },
        trading_frequency="ME",
    )


def _make_model(
    num_assets: int = 1,
    num_defensive_assets: int | None = None,
) -> Model:
    """Minimal Model for decision layer tests."""
    return Model(
        name="TEST",
        description="test model",
        strategy="XDM",
        offensive_tickers=[
            TickerConfig(ticker="SPY", source="YF"),
            TickerConfig(ticker="EFA", source="YF"),
        ],
        defensive_tickers=[
            TickerConfig(ticker="AGG", source="YF"),
        ],
        indicators=["LBP"],
        taa_config=TaaConfig(
            default_lbp=LbpConfig(lengths=[12], units=["M"], weights=[100])
        ),
        num_assets=num_assets,
        num_defensive_assets=(
            num_assets if num_defensive_assets is None else num_defensive_assets
        ),
    )


def _legacy_build_final_assets(
    signals: SignalData,
    possession_series: pd.Series,
    model: Model,
) -> pd.DataFrame:
    """Pre-vectorization decision loop retained only as a benchmark oracle."""
    n = model.num_assets
    slot_cols = [f"next_asset_{i + 1}" for i in range(n)]
    output_cols = [f"final_asset_{i + 1}" for i in range(n)]
    off_df = signals.by_universe["offensive"]
    def_df = signals.by_universe["defensive"]

    rows: list[list[object]] = []
    for row_date, possession in possession_series.items():
        if pd.isna(possession):
            rows.append([None] * n)
        elif possession == "offensive":
            rows.append(
                off_df.loc[row_date, slot_cols].tolist()
                if row_date in off_df.index
                else [None] * n
            )
        elif possession == "defensive":
            rows.append(
                def_df.loc[row_date, slot_cols].tolist()
                if row_date in def_df.index
                else [None] * n
            )
        else:
            rows.append([None] * n)

    return pd.DataFrame(
        rows, columns=output_cols, index=possession_series.index, dtype=object
    )


def _median_call_seconds(
    callback: Callable[[], object], repetitions: int = 50
) -> float:
    timings: list[float] = []
    for _ in range(repetitions):
        started = perf_counter()
        callback()
        timings.append(perf_counter() - started)
    return median(timings)


# ===========================================================================
# TestPassThrough
# ===========================================================================


class TestPassThrough:
    """Core pass-through: all non-NaN periods → BEST_ASSET, no overrides."""

    def test_all_offensive_best_asset(self):
        signals = _make_signal_data(
            possession=["offensive", "offensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        model = _make_model()
        layer = DecisionLayer()
        result = layer.compute(signals, model)

        assert isinstance(result, DecisionData)
        assert result.trading_frequency == "ME"

        dr = result.decisions
        assert (dr["final_reason"] == DecisionReason.BEST_ASSET.value).all()
        assert dr["overridden"].eq(False).all()
        assert dr["override_cause"].isna().all()

    def test_all_defensive_best_asset(self):
        signals = _make_signal_data(
            possession=["defensive", "defensive"],
            offensive_assets=["SPY", "SPY"],
            defensive_assets=["AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        dr = result.decisions
        assert (dr["final_reason"] == DecisionReason.BEST_ASSET.value).all()
        assert dr["overridden"].eq(False).all()

    def test_signal_reason_equals_final_reason(self):
        """signal_reason and final_reason are identical in pass-through mode."""
        signals = _make_signal_data(
            possession=["offensive", "defensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        dr = result.decisions
        assert (dr["signal_reason"] == dr["final_reason"]).all()

    def test_final_possession_mirrors_signal(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        expected = pd.Series(
            ["offensive", "defensive", "offensive"],
            index=result.final_possession.index,
            dtype=object,
        )
        pd.testing.assert_series_equal(
            result.final_possession.reset_index(drop=True),
            expected.reset_index(drop=True),
            check_names=False,
        )

    def test_mixed_possession_sequence(self):
        """Spot-check a longer alternating sequence."""
        seq = ["offensive", "defensive"] * 6  # 12 periods
        signals = _make_signal_data(
            possession=seq,
            offensive_assets=["SPY"] * 12,
            defensive_assets=["AGG"] * 12,
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert len(result.decisions) == 12
        assert (
            result.decisions["final_reason"] == DecisionReason.BEST_ASSET.value
        ).all()


# ===========================================================================
# TestNaNPassthrough
# ===========================================================================


class TestNaNPassthrough:
    """Warmup / all-NaN rows propagate as NaN, not as BEST_ASSET."""

    def test_warmup_rows_are_nan(self):
        """Leading NaN periods (warmup) produce NaN reason columns."""
        signals = _make_signal_data(
            possession=[None, None, "offensive"],
            offensive_assets=[None, None, "SPY"],
            defensive_assets=[None, None, "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        dr = result.decisions
        assert pd.isna(dr["signal_reason"].iloc[0])
        assert pd.isna(dr["final_reason"].iloc[0])
        assert pd.isna(dr["signal_reason"].iloc[1])
        # Third row is real
        assert dr["final_reason"].iloc[2] == DecisionReason.BEST_ASSET.value

    def test_warmup_final_possession_nan(self):
        signals = _make_signal_data(
            possession=[None, None, "defensive"],
            offensive_assets=[None, None, "SPY"],
            defensive_assets=[None, None, "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert pd.isna(result.final_possession.iloc[0])
        assert pd.isna(result.final_possession.iloc[1])
        assert result.final_possession.iloc[2] == "defensive"

    def test_warmup_final_assets_nan(self):
        signals = _make_signal_data(
            possession=[None, "offensive"],
            offensive_assets=[None, "SPY"],
            defensive_assets=[None, "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] is None or pd.isna(
            result.final_assets["final_asset_1"].iloc[0]
        )
        assert result.final_assets["final_asset_1"].iloc[1] == "SPY"

    def test_all_nan_produces_all_nan(self):
        signals = _make_signal_data(
            possession=[None, None, None],
            offensive_assets=[None, None, None],
            defensive_assets=[None, None, None],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert result.decisions["final_reason"].isna().all()
        assert result.final_possession.isna().all()

    def test_nan_in_middle_does_not_affect_surrounding_rows(self):
        signals = _make_signal_data(
            possession=["offensive", None, "defensive"],
            offensive_assets=["SPY", None, "SPY"],
            defensive_assets=["AGG", None, "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        dr = result.decisions
        assert dr["final_reason"].iloc[0] == DecisionReason.BEST_ASSET.value
        assert pd.isna(dr["final_reason"].iloc[1])
        assert dr["final_reason"].iloc[2] == DecisionReason.BEST_ASSET.value


# ===========================================================================
# TestFinalAssets
# ===========================================================================


class TestFinalAssets:
    """final_assets mirrors offensive or defensive signals per possession."""

    def test_offensive_possession_uses_offensive_assets(self):
        signals = _make_signal_data(
            possession=["offensive", "offensive"],
            offensive_assets=["SPY", "EFA"],
            defensive_assets=["AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] == "SPY"
        assert result.final_assets["final_asset_1"].iloc[1] == "EFA"

    def test_defensive_possession_uses_defensive_assets(self):
        signals = _make_signal_data(
            possession=["defensive", "defensive"],
            offensive_assets=["SPY", "SPY"],
            defensive_assets=["AGG", "TLT"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] == "AGG"
        assert result.final_assets["final_asset_1"].iloc[1] == "TLT"

    def test_mixed_possession_routes_correctly(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "TLT", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        fa = result.final_assets["final_asset_1"]
        assert fa.iloc[0] == "SPY"  # offensive
        assert fa.iloc[1] == "TLT"  # defensive
        assert fa.iloc[2] == "EFA"  # offensive

    def test_nan_possession_produces_nan_final_asset(self):
        signals = _make_signal_data(
            possession=[None, "offensive"],
            offensive_assets=[None, "SPY"],
            defensive_assets=[None, "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        val = result.final_assets["final_asset_1"].iloc[0]
        assert val is None

    def test_missing_possession_sentinels_produce_none_without_raising(self):
        signals = _make_signal_data(
            possession=["offensive", "offensive", "offensive"],
            offensive_assets=["SPY", "SPY", "SPY"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        index = signals.by_universe["possession"].index
        possession_series = pd.Series([np.nan, None, pd.NA], index=index, dtype=object)

        result = _build_final_assets(signals, possession_series, _make_model())

        assert all(cell is None for cell in result.to_numpy().ravel())

    def test_present_source_nan_is_not_coerced_to_none(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=[["SPY", "EFA"]],
            defensive_assets=[["AGG", "TLT"]],
            num_assets=2,
        )
        index = signals.by_universe["possession"].index
        signals.by_universe["offensive"].loc[index[0], "next_asset_2"] = np.nan

        result = _build_final_assets(
            signals,
            signals.by_universe["possession"]["next_possession"],
            _make_model(num_assets=2),
        )

        cell = result.loc[index[0], "final_asset_2"]
        assert pd.isna(cell) and cell is not None

    def test_final_assets_columns_are_object_dtype(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )

        result = DecisionLayer().compute(signals, _make_model())

        assert all(dtype == np.dtype("object") for dtype in result.final_assets.dtypes)

    def test_final_assets_index_matches_possession_index(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        pd.testing.assert_index_equal(
            result.final_assets.index,
            result.final_possession.index,
        )

    def test_offensive_wider_than_defensive_uses_leading_slots(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive"],
            offensive_assets=[["SPY", "EFA"], ["SPY", "EFA"]],
            defensive_assets=[["AGG"], ["AGG"]],
            num_assets=2,
            num_defensive_assets=1,
        )
        model = _make_model(num_assets=2, num_defensive_assets=1)

        result = DecisionLayer().compute(signals, model)

        assert list(result.final_assets.columns) == [
            "final_asset_1",
            "final_asset_2",
        ]
        assert result.final_assets.iloc[0].tolist() == ["SPY", "EFA"]
        assert result.final_assets.iloc[1].tolist() == ["AGG", None]

    def test_defensive_wider_than_offensive_uses_leading_slots(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive"],
            offensive_assets=[["SPY"], ["SPY"]],
            defensive_assets=[
                ["AGG", "TLT", "BIL"],
                ["AGG", "TLT", "BIL"],
            ],
            num_assets=1,
            num_defensive_assets=3,
        )
        model = _make_model(num_assets=1, num_defensive_assets=3)

        result = DecisionLayer().compute(signals, model)

        assert list(result.final_assets.columns) == [
            "final_asset_1",
            "final_asset_2",
            "final_asset_3",
        ]
        assert result.final_assets.iloc[0].tolist() == ["SPY", None, None]
        assert result.final_assets.iloc[1].tolist() == ["AGG", "TLT", "BIL"]
        assert list(result.universe_assets["offensive"].columns) == ["next_asset_1"]
        assert list(result.universe_assets["defensive"].columns) == [
            "next_asset_1",
            "next_asset_2",
            "next_asset_3",
        ]


# ===========================================================================
# TestDecisionsSchema
# ===========================================================================


class TestDecisionsSchema:
    """decisions DataFrame has the correct columns, types, and index."""

    def test_required_columns_present(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        expected_cols = {
            "signal_reason",
            "final_reason",
            "overridden",
            "override_cause",
        }
        assert expected_cols.issubset(set(result.decisions.columns))

    def test_decisions_index_matches_signal_index(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive", "offensive"],
            offensive_assets=["SPY", "SPY", "EFA"],
            defensive_assets=["AGG", "AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        poss_index = signals.by_universe["possession"].index
        pd.testing.assert_index_equal(result.decisions.index, poss_index)

    def test_overridden_false_for_all_passthrough(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive"],
            offensive_assets=["SPY", "SPY"],
            defensive_assets=["AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        non_nan = result.decisions.dropna(subset=["overridden"])
        assert non_nan["overridden"].eq(False).all()

    def test_override_cause_none_for_all_passthrough(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive"],
            offensive_assets=["SPY", "SPY"],
            defensive_assets=["AGG", "AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        non_nan = result.decisions.dropna(subset=["signal_reason"])
        assert non_nan["override_cause"].isna().all()

    def test_reason_values_are_strings(self):
        """Stored as string values of the enum, not enum instances."""
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        val = result.decisions["final_reason"].iloc[0]
        assert isinstance(val, str)
        assert val == DecisionReason.BEST_ASSET.value


# ===========================================================================
# TestEdgeCases
# ===========================================================================


class TestEdgeCases:
    """num_assets > 1, single-row inputs, empty-slot handling."""

    def test_num_assets_2_offensive(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=[["SPY", "EFA"]],
            defensive_assets=[["AGG", "TLT"]],
            num_assets=2,
        )
        model = _make_model(num_assets=2)
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] == "SPY"
        assert result.final_assets["final_asset_2"].iloc[0] == "EFA"

    def test_num_assets_2_defensive(self):
        signals = _make_signal_data(
            possession=["defensive"],
            offensive_assets=[["SPY", "EFA"]],
            defensive_assets=[["AGG", "TLT"]],
            num_assets=2,
        )
        model = _make_model(num_assets=2)
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] == "AGG"
        assert result.final_assets["final_asset_2"].iloc[0] == "TLT"

    def test_num_assets_2_carries_both_universe_frames(self):
        signals = _make_signal_data(
            possession=["offensive", "defensive"],
            offensive_assets=[["SPY", "EFA"], ["QQQ", "IWM"]],
            defensive_assets=[["AGG", "TLT"], ["BIL", "IEF"]],
            num_assets=2,
        )

        result = DecisionLayer().compute(signals, _make_model(num_assets=2))

        assert set(result.universe_assets) == {"offensive", "defensive"}
        for universe in ("offensive", "defensive"):
            pd.testing.assert_frame_equal(
                result.universe_assets[universe], signals.by_universe[universe]
            )
            assert list(result.universe_assets[universe].columns) == [
                "next_asset_1",
                "next_asset_2",
            ]

        result.universe_assets["offensive"].iloc[0, 0] = "mutated"
        assert signals.by_universe["offensive"].iloc[0, 0] == "SPY"

    def test_num_assets_2_unfilled_slot_is_nan(self):
        """If Signal only filled slot 1 (slot 2 NaN), final_assets preserves that."""
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=[["SPY", None]],  # only one asset available
            defensive_assets=[["AGG", None]],
            num_assets=2,
        )
        model = _make_model(num_assets=2)
        result = DecisionLayer().compute(signals, model)

        assert result.final_assets["final_asset_1"].iloc[0] == "SPY"
        slot2 = result.final_assets["final_asset_2"].iloc[0]
        assert slot2 is None

    def test_single_row(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert len(result.decisions) == 1
        assert len(result.final_assets) == 1
        assert len(result.final_possession) == 1
        assert (
            result.decisions["final_reason"].iloc[0] == DecisionReason.BEST_ASSET.value
        )

    def test_output_row_count_matches_input(self):
        n = 24
        signals = _make_signal_data(
            possession=["offensive"] * n,
            offensive_assets=["SPY"] * n,
            defensive_assets=["AGG"] * n,
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert len(result.decisions) == n
        assert len(result.final_assets) == n
        assert len(result.final_possession) == n

    def test_trading_frequency_carried_forward(self):
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        assert result.trading_frequency == "ME"


# ===========================================================================
# TestDefensiveBranches
# ===========================================================================


class TestDefensiveBranches:
    """The defensive code paths: unexpected values, missing dates, copies."""

    def test_unknown_possession_value_warns_and_yields_none(self, caplog):
        """A possession value that is neither offensive/defensive/NaN hits
        the else branch: WARNING logged, all slots None."""
        import logging

        signals = _make_signal_data(
            possession=["sideways", "offensive"],
            offensive_assets=["SPY", "SPY"],
            defensive_assets=["AGG", "AGG"],
        )
        model = _make_model()
        with caplog.at_level(logging.WARNING, logger="tassall.decisions"):
            result = DecisionLayer().compute(signals, model)

        bad = result.final_assets["final_asset_1"].iloc[0]
        assert bad is None
        assert result.final_assets["final_asset_1"].iloc[1] == "SPY"
        assert "Unexpected possession value" in caplog.text
        assert "sideways" in caplog.text

    def test_possession_date_missing_from_asset_frames_yields_none(self):
        """A possession date absent from the offensive frame falls back to
        all-None slots instead of raising (the `date in df.index` guard)."""
        # 1-row signal frames, but a 2-row possession series
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        poss_index = _make_monthly_index(2)
        possession_series = pd.Series(
            ["offensive", "offensive"], index=poss_index, dtype=object
        )
        model = _make_model()
        result = _build_final_assets(signals, possession_series, model)

        assert result["final_asset_1"].iloc[0] == "SPY"
        missing = result["final_asset_1"].iloc[1]
        assert missing is None

    def test_final_possession_is_independent_copy(self):
        """Mutating DecisionData.final_possession must not write back into
        SignalData (guards the .copy() in _extract_possession)."""
        signals = _make_signal_data(
            possession=["offensive"],
            offensive_assets=["SPY"],
            defensive_assets=["AGG"],
        )
        model = _make_model()
        result = DecisionLayer().compute(signals, model)

        result.final_possession.iloc[0] = "mutated"
        original = signals.by_universe["possession"]["next_possession"].iloc[0]
        assert original == "offensive"


# ===========================================================================
# Focused performance acceptance
# ===========================================================================


class TestBuildFinalAssetsPerformance:
    def test_vectorized_median_is_faster_than_legacy_loop(self):
        row_count = 700
        possession = [
            "offensive" if row % 2 == 0 else "defensive" for row in range(row_count)
        ]
        signals = _make_signal_data(
            possession=possession,
            offensive_assets=[["SPY", "EFA"]] * row_count,
            defensive_assets=[["AGG", "TLT"]] * row_count,
            num_assets=2,
        )
        possession_series = signals.by_universe["possession"]["next_possession"]
        model = _make_model(num_assets=2)

        _legacy_build_final_assets(signals, possession_series, model)
        _build_final_assets(signals, possession_series, model)

        legacy_median = _median_call_seconds(
            lambda: _legacy_build_final_assets(signals, possession_series, model)
        )
        vectorized_median = _median_call_seconds(
            lambda: _build_final_assets(signals, possession_series, model)
        )

        assert vectorized_median < legacy_median


# ===========================================================================
# TestReasonsReexport
# ===========================================================================


class TestReasonsReexport:
    """tassall.decisions.reasons is a documented convenience re-export with
    no internal consumers yet — keep it wired for the future feature path."""

    def test_reexport_is_the_contracts_enum(self):
        from tassall import contracts
        from tassall.decisions import reasons

        assert reasons.DecisionReason is contracts.DecisionReason

    def test_reexport_in_all(self):
        from tassall.decisions import reasons

        assert "DecisionReason" in reasons.__all__


@pytest.mark.parametrize(
    ("ranks", "fails", "n", "held", "out", "kept"),
    [
        ("ABC", "", 1, "A", "", ""),
        ("ABCD", "AB", 1, "C", "A B", ""),
        ("ABC", "ABC", 1, "A", "", "A"),
        ("ABC", "A", 2, "BC", "A", ""),
        ("ABCD", "ABD", 2, "CA", "B", "A"),
        ("AB", "A", 2, "BA", "", "A"),
        ("AB", "A", 3, "BA", "", "A"),
    ],
)
def test_screen_selections_and_audit(ranks, fails, n, held, out, kept, caplog):
    signals = _make_signal_data(
        ["offensive", "defensive"], [list(ranks[:n])] * 2, ["DEF"] * 2, n
    )
    index = signals.by_universe["offensive"].index
    signals.offensive_ranking = pd.DataFrame([list(ranks)] * 2, index=index)
    signals.offensive_period_returns = pd.DataFrame(
        {c: [-0.1 if c in fails else 0.1] * 2 for c in ranks}, index=index
    )
    model = _make_model(n)
    plain = DecisionLayer().compute(signals, model)
    assert plain.offensive_screen is None
    model.period_loss_threshold = 10
    with caplog.at_level("INFO", logger="tassall.decisions"):
        result = DecisionLayer().compute(signals, model)
    for row in result.universe_assets["offensive"].itertuples(index=False, name=None):
        assert [c for c in row if pd.notna(c)] == list(held)
    screen = result.offensive_screen
    assert screen["screened_out"].tolist() == [out, out]
    assert screen["failed_held"].tolist() == [kept, kept]
    assert result.final_assets.iloc[0].dropna().tolist() == list(held)
    assert result.final_assets.iloc[1].dropna().tolist() == ["DEF"]
    pd.testing.assert_series_equal(result.final_possession, plain.final_possession)
    assert (set(held) != set(ranks[:n])) == bool(out)
    assert len(held) == min(n, len(ranks))
    assert result.decisions.iloc[0].tolist() == [
        "best_asset",
        "substitution" if out else "best_asset",
        bool(out),
        "period_loss_screen" if out else None,
    ]
    assert result.decisions.iloc[1].tolist() == [
        "best_asset",
        "best_asset",
        False,
        None,
    ]
    assert sum("Decision substitution:" in r.message for r in caplog.records) == int(
        bool(out)
    )


def test_screen_missing_returns_padding_and_membership_fallback():
    model = _make_model(3)
    model.period_loss_threshold = 10
    model.offensive_tickers[0].membership = ((model.start_date, None),)
    signals = _make_signal_data(
        ["offensive"] * 3, [["A", "B"], None, None], ["DEF"] * 3, 3
    )
    off = signals.by_universe["offensive"].iloc[:2]
    signals.by_universe["offensive"] = off
    signals.offensive_ranking = off.copy()
    signals.offensive_period_returns = pd.DataFrame(
        {"A": [np.nan, np.nan]}, index=off.index
    )
    result = DecisionLayer().compute(signals, model)
    assert result.final_assets.iloc[0].dropna().tolist() == ["A", "B"]
    assert result.final_possession.tolist() == ["offensive", "defensive", "defensive"]
    assert result.decisions.final_reason.tolist() == ["best_asset", "punt", "punt"]
    screen = result.offensive_screen
    assert screen["screened_out"].tolist() == ["", "", ""]
    assert screen["failed_held"].tolist() == ["", "", ""]
    assert screen.index.equals(result.final_possession.index)
    assert screen.iloc[-1, :6].tolist() == [None] * 6
